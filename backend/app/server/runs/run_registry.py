"""Hold the runs in progress and the recently finished runs of the server."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from app.graphs.graph_definition import GraphDefinition
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.runs.run import Run
from app.server.server_dependencies import ServerDependencies
from app.settings import RunSettings


class OwnerRunsRefusedError(ValueError):
	"""Report an owner whose runs the run registry refuses until the work on that owner ends."""


class RunRegistry:
	"""Hold every run that is in progress or was finished recently."""

	def __init__(self, server_dependencies: ServerDependencies, run_settings: RunSettings) -> None:
		self._server_dependencies = server_dependencies
		self._run_settings = run_settings
		self._runs: dict[UUID, Run] = {}
		self._run_graph_input_adapted_callbacks: list[Callable[[Run], None]] = []
		self._run_finished_callbacks: list[Callable[[Run], None]] = []

		# Holds every owner whose runs are refused, such as one whose user is being deleted
		self._refused_owner_ids: set[UUID] = set()

	# Return the run with this id, or None when it never existed or was dropped
	def get_run(self, run_id: UUID) -> Run | None:
		return self._runs.get(run_id)

	# Call this function with every run once it has adapted its graph input
	def on_run_graph_input_adapted(
		self, run_graph_input_adapted_callback: Callable[[Run], None]
	) -> None:
		self._run_graph_input_adapted_callbacks.append(run_graph_input_adapted_callback)

	# Call this function with every run once it has finished, however it ended
	def on_run_finished(self, run_finished_callback: Callable[[Run], None]) -> None:
		self._run_finished_callbacks.append(run_finished_callback)

	# Create a run, start it, and drop it a fixed time after it finishes
	def start_run(
		self,
		run_id: UUID,
		graph_definition: GraphDefinition,
		graph_adapter: GraphAdapter,
		thread_id: UUID,
		graph_input: dict[str, Any],
		owner_id: UUID,
	) -> Run:
		# Refuse a run_id that an existing run already has
		if run_id in self._runs:
			raise ValueError(f"run_id '{run_id}' is already in use")

		# Refuse a run of an owner whose runs are refused for now
		if owner_id in self._refused_owner_ids:
			raise OwnerRunsRefusedError(
				f"runs of user '{owner_id}' are refused until the work on that user ends"
			)

		# Refuse a run that would exceed the number of runs allowed in progress
		max_runs_in_progress = self._run_settings.max_runs_in_progress
		in_progress_run_count = sum(not run.is_finished for run in self._runs.values())
		if in_progress_run_count >= max_runs_in_progress:
			raise ValueError(f"the server already has {max_runs_in_progress} runs in progress")

		# Start the run, report its moments, and schedule it to be dropped once it has finished
		run = Run(
			run_id,
			graph_definition,
			graph_adapter,
			thread_id,
			graph_input,
			owner_id,
			self._server_dependencies,
		)
		run.on_graph_input_adapted(lambda: self._report_run_graph_input_adapted(run))
		run.on_finished(lambda: self._finish_run(run))
		self._runs[run_id] = run
		run.start()
		return run

	@asynccontextmanager
	async def refuse_owner_runs(self, owner_id: UUID) -> AsyncGenerator[None]:
		"""Cancel every run of an owner, and refuse new runs of that owner until the block ends.

		Args:
			owner_id: The owner whose runs are cancelled and refused.

		Yields:
			Nothing, once every cancelled run has saved how it ended.

		Raises:
			OwnerRunsRefusedError: The runs of the owner are already refused by another block.
		"""
		if owner_id in self._refused_owner_ids:
			raise OwnerRunsRefusedError(f"runs of user '{owner_id}' are already refused")
		self._refused_owner_ids.add(owner_id)

		try:
			# Cancel the runs of the owner in progress and wait for each to save how it ended
			owner_runs = [
				run
				for run in self._runs.values()
				if run.owner_id == owner_id and not run.is_finished
			]
			for run in owner_runs:
				run.cancel()
			for run in owner_runs:
				await run.wait_until_finished()

			yield
		finally:
			self._refused_owner_ids.discard(owner_id)

	# Cancel every run still in progress and wait for each to save how it ended
	async def cancel_all_runs(self) -> None:
		runs = tuple(self._runs.values())
		for run in runs:
			run.cancel()
		for run in runs:
			await run.wait_until_finished()

	# Report a run that has adapted its graph input
	def _report_run_graph_input_adapted(self, run: Run) -> None:
		for run_graph_input_adapted_callback in tuple(self._run_graph_input_adapted_callbacks):
			run_graph_input_adapted_callback(run)

	# Schedule the kept run events of a finished run to be dropped, and report the run
	def _finish_run(self, run: Run) -> None:
		asyncio.get_running_loop().call_later(
			self._run_settings.finished_run_retention_seconds, self._runs.pop, run.run_id, None
		)
		for run_finished_callback in tuple(self._run_finished_callbacks):
			run_finished_callback(run)
