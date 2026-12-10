"""Declare the connection route and the HTTP routes for sign-in, users, threads and runs."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, WebSocket, status

from app.database.run_history import RunHistoryError, SavedRun, SavedThread
from app.server.connection import Connection
from app.server.routes.route_dependencies import OpenServerDependencies, OwnerId, StartedRunRegistry
from app.server.runs.run_registry import OwnerRunsRefusedError
from app.server.server_dependencies import ServerDependencies
from app.server.sign_in.sign_in_settings import SignInSettings

router = APIRouter()


# ------------------------------------------------------------------
# Connection
# ------------------------------------------------------------------


# Serve one connection per browser tab until the frontend closes it
@router.websocket("/connection")
async def serve_connection(websocket: WebSocket) -> None:
	server_dependencies: ServerDependencies = websocket.app.state.server_dependencies
	connection = Connection(
		websocket,
		websocket.app.state.run_registry,
		server_dependencies.graph_definitions,
		server_dependencies.graph_adapters,
		server_dependencies.authenticator,
	)
	await connection.serve()


# ------------------------------------------------------------------
# Sign-in
# ------------------------------------------------------------------


# Tell the frontend whether to sign the user in, and where, before it knows any user
@router.get("/sign-in")
async def read_sign_in_settings(server_dependencies: OpenServerDependencies) -> SignInSettings:
	return server_dependencies.sign_in_settings


# Delete the user of the request with everything the backend keeps for them
@router.delete("/users/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
	server_dependencies: OpenServerDependencies,
	run_registry: StartedRunRegistry,
	owner_id: OwnerId,
) -> None:
	authenticator = server_dependencies.authenticator

	# Cancel the runs of the user and start none until the deletion ends, since runs write rows
	try:
		async with run_registry.refuse_owner_runs(owner_id):
			try:
				# Create the local user again at once, since a backend without sign-in needs it
				await server_dependencies.user_deleter.delete_user(
					owner_id, is_user_created_again=not authenticator.is_sign_in_required
				)
			finally:
				# Forget the user even after a failure, since its users row may already be gone
				authenticator.forget_user(owner_id)
	except OwnerRunsRefusedError as owner_runs_refused_error:
		raise HTTPException(
			status.HTTP_409_CONFLICT, "the user is already being deleted"
		) from owner_runs_refused_error


# ------------------------------------------------------------------
# Saved threads and runs
# ------------------------------------------------------------------


# List the threads of the owner, the one used last first, optionally of one graph only
@router.get("/threads")
async def list_threads(
	server_dependencies: OpenServerDependencies, owner_id: OwnerId, graph_name: str | None = None
) -> list[SavedThread]:
	return await server_dependencies.run_history.list_threads(owner_id, graph_name)


# List the runs of one thread of the owner, the newest first
@router.get("/threads/{thread_id}/runs")
async def list_runs(
	thread_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> list[SavedRun]:
	runs = await server_dependencies.run_history.list_runs(owner_id, thread_id)
	if runs is None:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no thread with thread_id '{thread_id}'")
	return runs


# Delete one thread of the owner, together with its runs and its checkpoints
@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(
	thread_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> None:
	# Delete the thread and its runs first, which checks that the owner may delete it
	try:
		was_deleted = await server_dependencies.run_history.delete_thread(owner_id, thread_id)
	except RunHistoryError as run_history_error:
		raise HTTPException(status.HTTP_409_CONFLICT, str(run_history_error)) from run_history_error
	if not was_deleted:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no thread with thread_id '{thread_id}'")

	await server_dependencies.checkpointer.adelete_thread(str(thread_id))
