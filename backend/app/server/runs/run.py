"""Run a graph in the background, save the run, and keep its run events for replay."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Durability

from app.database.run_history import FinishedRunStatus
from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.server.adapters.graph_event_adapter import GraphEventAdapter
from app.server.adapters.graphs.graph_adapter import GraphAdapter, RunRefusedError
from app.server.events import (
	RunErrorData,
	RunEvent,
	RunEventData,
	RunFinishData,
	RunStartData,
	build_run_event,
)
from app.server.runs.partial_output import PartialOutput
from app.server.server_dependencies import ServerDependencies
from app.settings import CheckpointPolicy

logger = logging.getLogger(__name__)

RunEventReceiver = Callable[[RunEvent], None]

# Names when LangGraph saves checkpoints under each policy, None for after every step as today
_DURABILITY_BY_CHECKPOINT_POLICY: dict[CheckpointPolicy, Durability | None] = {
	"off": None,
	"delete": "exit",
	"keep_latest": "exit",
	"keep_all": None,
}

# Names the prune strategy each checkpoint policy applies when a run ends, if any
_PRUNE_STRATEGY_BY_CHECKPOINT_POLICY: dict[CheckpointPolicy, str | None] = {
	"off": None,
	"delete": "delete",
	"keep_latest": "keep_latest",
	"keep_all": None,
}


class Run:
	"""Execute a graph once, independently of any connection.

	A run keeps every run event it produces, numbered from 1. A connection that
	subscribes first receives the kept run events it has not seen, then each new one.
	The run history holds when the run started and how it ended. The graph adapter of the
	graph does the work around the run that needs stored data.
	"""

	def __init__(
		self,
		run_id: UUID,
		graph_definition: GraphDefinition,
		graph_adapter: GraphAdapter,
		thread_id: UUID,
		graph_input: dict[str, Any],
		owner_id: UUID,
		server_dependencies: ServerDependencies,
	) -> None:
		self.run_id = run_id
		self.graph_name = graph_definition.graph_name
		self.owner_id = owner_id
		self.is_finished = False
		self._graph_definition = graph_definition
		self._graph_adapter = graph_adapter
		self._thread_id = thread_id
		self._graph_input = graph_input
		self._server_dependencies = server_dependencies
		self._run_history = server_dependencies.run_history
		self._is_saved = False

		# Hold what every task has streamed, which the graph adapter receives once the run ends
		self._partial_output = PartialOutput()
		self._is_graph_output_adapted = False

		# Mark a run that is saving how it ended without completing, which a cancel must not stop
		self._is_ending = False
		self._is_checkpoint_policy_applied = False

		# Hold every steer text sent to the run, which its run context shares once it is built
		self._steer_texts: list[str] = []

		# Hold the moment of every hold of the run, which its run context shares once it is built
		self._hold_moments: list[float] = []

		self._run_events: list[RunEvent] = []
		self._run_event_receivers: set[RunEventReceiver] = set()
		self._execution: asyncio.Task[None] | None = None
		self._graph_input_adapted_callbacks: list[Callable[[], None]] = []
		self._finished_callbacks: list[Callable[[], None]] = []

	# ------------------------------------------------------------------
	# Control
	# ------------------------------------------------------------------

	# Begin executing the graph in the background
	def start(self) -> None:
		self._execution = asyncio.create_task(self._execute(), name=f"run-{self.run_id}")

	# Stop the graph where it is, ending the run with a cancelled status
	def cancel(self) -> None:
		if self._execution is not None and not self.is_finished and not self._is_ending:
			self._execution.cancel()

	# Wait until the run has saved how it ended and emitted its last run event
	async def wait_until_finished(self) -> None:
		if self._execution is not None:
			await asyncio.wait({self._execution})

	# Add a steer text that each agent reads before its next model call
	def steer(self, steer_text: str) -> None:
		self._steer_texts.append(steer_text)

	# Record a hold at this moment, which keeps a node that waits for the user typing waiting
	def hold(self) -> None:
		self._hold_moments.append(time.monotonic())

	# Call this function once the run has adapted its graph input, which saved what it was given
	def on_graph_input_adapted(self, graph_input_adapted_callback: Callable[[], None]) -> None:
		self._graph_input_adapted_callbacks.append(graph_input_adapted_callback)

	# Call this function once the run has finished
	def on_finished(self, finished_callback: Callable[[], None]) -> None:
		self._finished_callbacks.append(finished_callback)

	# ------------------------------------------------------------------
	# Subscriptions
	# ------------------------------------------------------------------

	# Replay kept run events after the given sequence, then deliver each new one
	def subscribe(self, run_event_receiver: RunEventReceiver, after_sequence: int = 0) -> None:
		for run_event in self._run_events[max(after_sequence, 0) :]:
			run_event_receiver(run_event)
		self._run_event_receivers.add(run_event_receiver)

	# Stop delivering run events to this receiver
	def unsubscribe(self, run_event_receiver: RunEventReceiver) -> None:
		self._run_event_receivers.discard(run_event_receiver)

	# ------------------------------------------------------------------
	# Execution
	# ------------------------------------------------------------------

	# Number the event data, keep it, and deliver it to every subscribed receiver
	def _emit(self, run_event_data: RunEventData) -> None:
		run_event = build_run_event(self.run_id, len(self._run_events) + 1, run_event_data)
		self._run_events.append(run_event)
		for run_event_receiver in tuple(self._run_event_receivers):
			run_event_receiver(run_event)

	# Save the run, adapt it, execute the graph, and emit a run event for everything it does
	async def _execute(self) -> None:
		graph_name = self.graph_name

		try:
			# Save the run before reporting its start, which also refuses the thread of another user
			await self._run_history.save_run_start(
				self.owner_id, self.run_id, self._thread_id, graph_name, self._graph_input
			)
			self._is_saved = True
			self._emit(RunStartData(graph_name=graph_name, thread_id=self._thread_id))

			# Adapt the graph input the run was given and build the run context with its ports
			graph_input = await self._graph_adapter.adapt_graph_input(
				self._graph_input,
				owner_id=self.owner_id,
				thread_id=self._thread_id,
				run_id=self.run_id,
				server_dependencies=self._server_dependencies,
			)
			run_context = self._graph_adapter.build_run_context(
				graph_input,
				owner_id=self.owner_id,
				thread_id=self._thread_id,
				run_id=self.run_id,
				server_dependencies=self._server_dependencies,
			)

			# Share the steer texts and the holds of the run, including those sent before now
			run_context = replace(
				run_context, steer_texts=self._steer_texts, hold_moments=self._hold_moments
			)

			# Report that the graph input is adapted, which a refused or failed run never reaches
			for graph_input_adapted_callback in self._graph_input_adapted_callbacks:
				graph_input_adapted_callback()

			# Execute the graph, then let the graph adapter save what the app keeps from it
			graph_output = await self._execute_graph(graph_input, run_context)
			await self._apply_checkpoint_policy()
			graph_output = await self._adapt_graph_output("completed", graph_output)

			# Save how the run ended before reporting it, so the frontend can read the saved run
			await self._run_history.save_run_finish(
				self.owner_id, self.run_id, "completed", graph_output=graph_output
			)
			self._emit(RunFinishData(run_status="completed", graph_output=graph_output))
		except asyncio.CancelledError:
			graph_output = await self._save_unfinished_run("cancelled")
			self._emit(RunFinishData(run_status="cancelled", graph_output=graph_output))
		except RunRefusedError as run_refused_error:
			# Report the refusal as its graph adapter worded it, since the person should read it
			error_message = str(run_refused_error)
			await self._save_unfinished_run("failed", error_message)
			self._emit(RunErrorData(error_message=error_message))
		except Exception as error:
			logger.exception("run %s failed", self.run_id)
			error_message = f"{type(error).__name__}: {error}"
			await self._save_unfinished_run("failed", error_message)
			self._emit(RunErrorData(error_message=error_message))
		finally:
			self.is_finished = True
			for finished_callback in self._finished_callbacks:
				finished_callback()

	# Stream the graph events of the run on its thread and return the graph output
	async def _execute_graph(
		self, graph_input: dict[str, Any], run_context: RunContext
	) -> dict[str, Any]:
		graph_definition = self._graph_definition
		graph_event_adapter = GraphEventAdapter()

		# Save checkpoints as rarely as the checkpoint policy allows
		durability = _DURABILITY_BY_CHECKPOINT_POLICY[graph_definition.checkpoint_policy]
		durability_options = {} if durability is None else {"durability": durability}

		graph_event_stream = await graph_definition.graph.astream_events(
			graph_input,
			{"configurable": {"thread_id": str(self._thread_id)}},
			version="v3",
			context=run_context,
			**durability_options,
		)

		# Adapt each graph event as it arrives, stopping the graph if this task is cancelled
		async with graph_event_stream:
			async for graph_event in graph_event_stream:
				for run_event_data in graph_event_adapter.adapt(graph_event):
					self._partial_output.apply(run_event_data)
					self._emit(run_event_data)
			final_state = await graph_event_stream.output()

		return graph_definition.build_graph_output(final_state or {})

	# Prune the checkpoints of the thread as the checkpoint policy says, once, logging a failure
	async def _apply_checkpoint_policy(self) -> None:
		if self._is_checkpoint_policy_applied:
			return

		checkpoint_policy = self._graph_definition.checkpoint_policy
		prune_strategy = _PRUNE_STRATEGY_BY_CHECKPOINT_POLICY[checkpoint_policy]
		checkpointer = self._graph_definition.graph.checkpointer
		if prune_strategy is not None and isinstance(checkpointer, BaseCheckpointSaver):
			try:
				await checkpointer.aprune([str(self._thread_id)], strategy=prune_strategy)
			except Exception:
				logger.exception(
					"checkpoints of run %s could not be pruned as %s",
					self.run_id,
					checkpoint_policy,
				)

		# Mark the policy applied only now, so a cancel during the prune lets the run prune again
		self._is_checkpoint_policy_applied = True

	# Let the graph adapter save what the app keeps from the run, once, and return the graph output
	async def _adapt_graph_output(
		self, run_status: FinishedRunStatus, graph_output: dict[str, Any] | None
	) -> dict[str, Any] | None:
		self._is_graph_output_adapted = True
		return await self._graph_adapter.adapt_graph_output(
			run_status,
			graph_output,
			partial_output=self._partial_output,
			owner_id=self.owner_id,
			thread_id=self._thread_id,
			run_id=self.run_id,
			server_dependencies=self._server_dependencies,
		)

	async def _save_unfinished_run(
		self, run_status: FinishedRunStatus, error_message: str | None = None
	) -> dict[str, Any] | None:
		"""Adapt and save a run that did not complete, logging any failure, since it has ended.

		Args:
			run_status: How the run ended, either cancelled or failed.
			error_message: Why a failed run failed.

		Returns:
			The graph output the graph adapter returned from the partial output, or None when
			the run was never saved, the graph adapter already ran, or the graph adapter failed.
		"""
		self._is_ending = True
		if not self._is_saved:
			return None

		# Apply the checkpoint policy, which holds however the run ended
		await self._apply_checkpoint_policy()

		# Let the graph adapter save what the run produced, unless it already ran for this run
		graph_output = None
		if not self._is_graph_output_adapted:
			try:
				graph_output = await self._adapt_graph_output(run_status, None)
			except Exception:
				logger.exception(
					"graph output of run %s could not be adapted as %s", self.run_id, run_status
				)

		# Save how the run ended with what the graph adapter returned
		try:
			await self._run_history.save_run_finish(
				self.owner_id,
				self.run_id,
				run_status,
				graph_output=graph_output,
				error_message=error_message,
			)
		except Exception:
			logger.exception("run %s could not be saved as %s", self.run_id, run_status)
		return graph_output
