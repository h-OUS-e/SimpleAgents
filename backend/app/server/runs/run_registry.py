"""Hold the runs in progress and the recently finished runs of the server."""

import asyncio
from typing import Any
from uuid import UUID

from app.config import FINISHED_RUN_RETENTION_SECONDS, MAX_RUNS_IN_PROGRESS
from app.database.file_library import FileLibrary
from app.database.run_history import RunHistory
from app.graphs.graph_definition import GraphDefinition
from app.server.runs.run import Run


class RunRegistry:
	"""Hold every run that is in progress or was finished recently."""

	def __init__(self, run_history: RunHistory, file_library: FileLibrary) -> None:
		self._run_history = run_history
		self._file_library = file_library
		self._runs: dict[UUID, Run] = {}

	# Return the run with this id, or None when it never existed or was dropped
	def get_run(self, run_id: UUID) -> Run | None:
		return self._runs.get(run_id)

	# Create a run, start it, and drop it a fixed time after it finishes
	def start_run(
		self,
		run_id: UUID,
		graph_definition: GraphDefinition,
		thread_id: UUID,
		graph_input: dict[str, Any],
		owner_id: UUID,
	) -> Run:
		# Refuse a run_id that an existing run already has
		if run_id in self._runs:
			raise ValueError(f"run_id '{run_id}' is already in use")

		# Refuse a run that would exceed the number of runs allowed in progress
		in_progress_run_count = sum(not run.is_finished for run in self._runs.values())
		if in_progress_run_count >= MAX_RUNS_IN_PROGRESS:
			raise ValueError(f"the server already has {MAX_RUNS_IN_PROGRESS} runs in progress")

		# Start the run and schedule it to be dropped once it has finished
		run = Run(
			run_id,
			graph_definition,
			thread_id,
			graph_input,
			owner_id,
			self._run_history,
			self._file_library,
		)
		run.on_finished(lambda: self._drop_run_later(run_id))
		self._runs[run_id] = run
		run.start()
		return run

	# Cancel every run still in progress and wait for each to save how it ended
	async def cancel_all_runs(self) -> None:
		runs = tuple(self._runs.values())
		for run in runs:
			run.cancel()
		for run in runs:
			await run.wait_until_finished()

	# Schedule the kept run events of a finished run to be dropped
	def _drop_run_later(self, run_id: UUID) -> None:
		asyncio.get_running_loop().call_later(
			FINISHED_RUN_RETENTION_SECONDS, self._runs.pop, run_id, None
		)
