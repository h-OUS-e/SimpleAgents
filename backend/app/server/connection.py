"""Serve one connection: read its client events and send it server events."""

import asyncio
import weakref
from collections.abc import Mapping
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.graphs.graph_definition import GraphDefinition
from app.server.adapters.client_event_adapter import ClientEventError, validate_graph_input
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.events import (
	ClientEvent,
	ConnectionAuthenticateEvent,
	ConnectionErrorData,
	ConnectionErrorEvent,
	EventModel,
	RunCancelEvent,
	RunCreateEvent,
	RunHoldEvent,
	RunReplayEvent,
	RunSteerEvent,
	client_event_validator,
)
from app.server.runs.run import Run
from app.server.runs.run_registry import RunRegistry
from app.server.sign_in.authenticator import AuthenticatedUser, AuthenticationError, Authenticator


class Connection:
	"""Carry the client events and server events of one browser tab.

	A connection can follow many runs at once. Closing it stops the delivery of
	their run events but leaves the runs themselves in progress.

	A browser cannot send an access token when it opens a WebSocket, so when sign-in is
	required the connection acts on no client event until a `connection-authenticate`
	client event has named its user.
	"""

	def __init__(
		self,
		websocket: WebSocket,
		run_registry: RunRegistry,
		graph_definitions: Mapping[str, GraphDefinition],
		graph_adapters: Mapping[str, GraphAdapter],
		authenticator: Authenticator,
	) -> None:
		self._websocket = websocket
		self._run_registry = run_registry
		self._graph_definitions = graph_definitions
		self._graph_adapters = graph_adapters
		self._authenticator = authenticator
		self._authenticated_user: AuthenticatedUser | None = None
		self._unsent_server_events: asyncio.Queue[str] = asyncio.Queue()

		# Reference followed runs weakly, so only the run registry decides how long a run is kept
		self._followed_runs: weakref.WeakSet[Run] = weakref.WeakSet()

	# Serve the connection until the frontend closes it
	async def serve(self) -> None:
		await self._websocket.accept()
		sending = asyncio.create_task(self._send_server_events())

		# Name the user at once when no sign-in is required, since no client event will
		if not self._authenticator.is_sign_in_required:
			self._authenticated_user = await self._authenticator.authenticate(None)

		try:
			# Act on one client event at a time, so an event waits for the sign-in sent before it
			async for client_event_text in self._websocket.iter_text():
				await self._handle_client_event_text(client_event_text)
		except WebSocketDisconnect:
			pass
		finally:
			# Stop following runs, which keep going without this connection
			for run in self._followed_runs:
				run.unsubscribe(self._queue_server_event)
			sending.cancel()

	# ------------------------------------------------------------------
	# Sending
	# ------------------------------------------------------------------

	# Queue a server event, keeping the order in which events were produced
	def _queue_server_event(self, server_event: EventModel) -> None:
		self._unsent_server_events.put_nowait(server_event.model_dump_json())

	# Queue a connection error for a client event the server could not act on
	def _queue_connection_error(self, error_message: str, run_id: UUID | None = None) -> None:
		self._queue_server_event(
			ConnectionErrorEvent(
				run_id=run_id, data=ConnectionErrorData(error_message=error_message)
			)
		)

	# Send queued server events one at a time for as long as the connection is open
	async def _send_server_events(self) -> None:
		while True:
			server_event_text = await self._unsent_server_events.get()
			await self._websocket.send_text(server_event_text)

	# ------------------------------------------------------------------
	# Client events
	# ------------------------------------------------------------------

	# Validate the text of a client event and act on it
	async def _handle_client_event_text(self, client_event_text: str) -> None:
		try:
			client_event = client_event_validator.validate_json(client_event_text)
		except ValidationError as validation_error:
			self._queue_connection_error(f"invalid client event: {validation_error}")
			return

		try:
			await self._handle_client_event(client_event)
		except ClientEventError as client_event_error:
			self._queue_connection_error(
				str(client_event_error), getattr(client_event, "run_id", None)
			)

	# Act on one validated client event
	async def _handle_client_event(self, client_event: ClientEvent) -> None:
		if isinstance(client_event, ConnectionAuthenticateEvent):
			await self._authenticate(client_event.data.access_token)
			return

		owner_id = self._read_owner_id()
		if isinstance(client_event, RunCreateEvent):
			self._create_run(client_event, owner_id)
			return

		# Treat the run of another user as unknown, so a run id reveals nothing about it
		run = self._run_registry.get_run(client_event.run_id)
		if run is None or run.owner_id != owner_id:
			raise ClientEventError(f"no run with run_id '{client_event.run_id}'")

		if isinstance(client_event, RunCancelEvent):
			run.cancel()
		elif isinstance(client_event, RunSteerEvent):
			run.steer(client_event.data.steer_text)
		elif isinstance(client_event, RunHoldEvent):
			run.hold()
		elif isinstance(client_event, RunReplayEvent):
			self._follow_run(run, client_event.data.after_sequence)

	# ------------------------------------------------------------------
	# Sign-in
	# ------------------------------------------------------------------

	# Name the user of the connection from an access token, or renew the token of that user
	async def _authenticate(self, access_token: str) -> None:
		try:
			authenticated_user = await self._authenticator.authenticate(access_token)
		except AuthenticationError as authentication_error:
			raise ClientEventError(str(authentication_error)) from authentication_error

		# Refuse the token of another user, since the runs this connection follows have an owner
		connection_user = self._authenticated_user
		if connection_user is not None and connection_user.user_id != authenticated_user.user_id:
			raise ClientEventError("a connection cannot change the user it acts for")

		self._authenticated_user = authenticated_user

	# Return the user the connection acts for, refusing a connection that has named none
	def _read_owner_id(self) -> UUID:
		if self._authenticated_user is None:
			raise ClientEventError(
				"send a connection-authenticate client event before any other client event"
			)
		if self._authenticated_user.has_expired():
			raise ClientEventError(
				"the access token of this connection has expired, so authenticate it again"
			)
		return self._authenticated_user.user_id

	# ------------------------------------------------------------------
	# Runs
	# ------------------------------------------------------------------

	# Start the run a `run-create` client event asks for and follow it from its first event
	def _create_run(self, run_create_event: RunCreateEvent, owner_id: UUID) -> None:
		graph_name = run_create_event.data.graph_name
		graph_definition = self._graph_definitions.get(graph_name)
		if graph_definition is None:
			raise ClientEventError(f"no graph named '{graph_name}'")

		graph_input = validate_graph_input(run_create_event, graph_definition)
		try:
			run = self._run_registry.start_run(
				run_create_event.run_id,
				graph_definition,
				self._graph_adapters[graph_name],
				run_create_event.data.thread_id,
				graph_input,
				owner_id,
			)
		except ValueError as run_error:
			raise ClientEventError(str(run_error)) from run_error

		self._follow_run(run, after_sequence=0)

	# Receive the run events of a run on this connection, starting after the given sequence
	def _follow_run(self, run: Run, after_sequence: int) -> None:
		run.unsubscribe(self._queue_server_event)
		run.subscribe(self._queue_server_event, after_sequence)
		self._followed_runs.add(run)
