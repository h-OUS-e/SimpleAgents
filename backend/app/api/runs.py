"""Run graphs in the background and keep their run events so a connection can replay them."""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from app.adapters.graph_event_adapter import GraphEventAdapter
from app.config import FINISHED_RUN_RETENTION_SECONDS, MAX_RUNS_IN_PROGRESS
from app.events import (
	RunErrorData,
	RunEvent,
	RunEventData,
	RunFinishData,
	RunStartData,
	build_run_event,
)
from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext

logger = logging.getLogger(__name__)

RunEventReceiver = Callable[[RunEvent], None]


class Run:
	"""Execute a graph once, independently of any connection.

	A run keeps every run event it produces, numbered from 1. A connection that
	subscribes first receives the kept run events it has not seen, then each new one.
	"""

	def __init__(
		self,
		run_id: str,
		graph_definition: GraphDefinition,
		thread_id: str,
		graph_input: dict[str, Any],
	) -> None:
		self.run_id = run_id
		self.is_finished = False
		self._graph_definition = graph_definition
		self._thread_id = thread_id
		self._graph_input = graph_input
		self._run_context = RunContext()
		self._run_events: list[RunEvent] = []
		self._run_event_receivers: set[RunEventReceiver] = set()
		self._execution: asyncio.Task[None] | None = None
		self._finished_callbacks: list[Callable[[], None]] = []

	# ------------------------------------------------------------------
	# Control
	# ------------------------------------------------------------------

	# Begin executing the graph in the background
	def start(self) -> None:
		self._execution = asyncio.create_task(self._execute(), name=f"run-{self.run_id}")

	# Stop the graph where it is, ending the run with a cancelled status
	def cancel(self) -> None:
		if self._execution is not None and not self.is_finished:
			self._execution.cancel()

	# Add a steer text that each agent reads before its next model call
	def steer(self, steer_text: str) -> None:
		self._run_context.steer_texts.append(steer_text)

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

	# Execute the graph and emit a run event for everything it does
	async def _execute(self) -> None:
		graph_definition = self._graph_definition
		graph_event_adapter = GraphEventAdapter()
		self._emit(RunStartData(graph_name=graph_definition.graph_name, thread_id=self._thread_id))

		try:
			# Stream the graph events of the run on its thread
			graph_event_stream = await graph_definition.graph.astream_events(
				self._graph_input,
				{"configurable": {"thread_id": self._thread_id}},
				version="v3",
				context=self._run_context,
			)

			# Adapt each graph event as it arrives, stopping the graph if this task is cancelled
			async with graph_event_stream:
				async for graph_event in graph_event_stream:
					for run_event_data in graph_event_adapter.adapt(graph_event):
						self._emit(run_event_data)
				final_state = await graph_event_stream.output()

			graph_output = graph_definition.build_graph_output(final_state or {})
			self._emit(RunFinishData(run_status="completed", graph_output=graph_output))
		except asyncio.CancelledError:
			self._emit(RunFinishData(run_status="cancelled", graph_output=None))
		except Exception as error:
			logger.exception("run %s failed", self.run_id)
			self._emit(RunErrorData(error_message=f"{type(error).__name__}: {error}"))
		finally:
			self.is_finished = True
			for finished_callback in self._finished_callbacks:
				finished_callback()


class RunRegistry:
	"""Hold every run that is in progress or was finished recently."""

	def __init__(self) -> None:
		self._runs: dict[str, Run] = {}

	# Return the run with this id, or None when it never existed or was dropped
	def get_run(self, run_id: str) -> Run | None:
		return self._runs.get(run_id)

	# Create a run, start it, and drop it a fixed time after it finishes
	def start_run(
		self,
		run_id: str,
		graph_definition: GraphDefinition,
		thread_id: str,
		graph_input: dict[str, Any],
	) -> Run:
		# Refuse a run_id that an existing run already has
		if run_id in self._runs:
			raise ValueError(f"run_id '{run_id}' is already in use")

		# Refuse a run that would exceed the number of runs allowed in progress
		in_progress_run_count = sum(not run.is_finished for run in self._runs.values())
		if in_progress_run_count >= MAX_RUNS_IN_PROGRESS:
			raise ValueError(f"the server already has {MAX_RUNS_IN_PROGRESS} runs in progress")

		# Start the run and schedule it to be dropped once it has finished
		run = Run(run_id, graph_definition, thread_id, graph_input)
		run.on_finished(lambda: self._drop_run_later(run_id))
		self._runs[run_id] = run
		run.start()
		return run

	# Cancel every run that is still in progress, for when the server stops
	def cancel_all_runs(self) -> None:
		for run in self._runs.values():
			run.cancel()

	# Schedule the kept run events of a finished run to be dropped
	def _drop_run_later(self, run_id: str) -> None:
		asyncio.get_running_loop().call_later(
			FINISHED_RUN_RETENTION_SECONDS, self._runs.pop, run_id, None
		)
