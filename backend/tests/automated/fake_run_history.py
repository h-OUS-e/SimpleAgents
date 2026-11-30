"""Provide a run history that keeps everything in memory, so tests of the api need no Postgres."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.database.run_history import FinishedRunStatus, RunHistoryError, SavedRun, SavedThread


@dataclass
class _FakeThread:
	owner_id: UUID
	thread_id: UUID
	graph_name: str
	created_at: datetime
	updated_at: datetime
	# Counts up with every run on any thread, which orders threads used within the same instant
	use_number: int


class FakeRunHistory:
	"""Keep threads and runs in memory under the rules the Postgres run history enforces."""

	def __init__(self) -> None:
		self._threads: dict[UUID, _FakeThread] = {}
		self._runs: dict[UUID, SavedRun] = {}
		self._run_owner_ids: dict[UUID, UUID] = {}
		self._use_count = 0

	# ------------------------------------------------------------------
	# Runs in progress
	# ------------------------------------------------------------------

	async def save_run_start(
		self,
		owner_id: UUID,
		run_id: UUID,
		thread_id: UUID,
		graph_name: str,
		graph_input: dict[str, Any],
	) -> None:
		now = datetime.now(UTC)

		# Create the thread on its first run, and refuse one of another user or another graph
		thread = self._threads.get(thread_id)
		if thread is None:
			thread = _FakeThread(owner_id, thread_id, graph_name, now, now, use_number=0)
		if thread.owner_id != owner_id:
			raise RunHistoryError(f"thread_id '{thread_id}' is already in use")
		if thread.graph_name != graph_name:
			raise RunHistoryError(
				f"thread '{thread_id}' belongs to the graph '{thread.graph_name}', "
				f"not to '{graph_name}'"
			)
		if run_id in self._runs:
			raise RunHistoryError(f"run_id '{run_id}' is already in use")

		# Save the run and move its thread to the top of the list of threads
		self._use_count += 1
		thread.updated_at = now
		thread.use_number = self._use_count
		self._threads[thread_id] = thread
		self._run_owner_ids[run_id] = owner_id
		self._runs[run_id] = SavedRun(
			run_id=run_id,
			thread_id=thread_id,
			run_status="in_progress",
			graph_input=graph_input,
			graph_output=None,
			error_message=None,
			created_at=now,
			updated_at=now,
		)

	async def save_run_finish(
		self,
		owner_id: UUID,
		run_id: UUID,
		run_status: FinishedRunStatus,
		graph_output: dict[str, Any] | None = None,
		error_message: str | None = None,
	) -> None:
		if self._run_owner_ids.get(run_id) != owner_id:
			return

		self._runs[run_id] = self._runs[run_id].model_copy(
			update={
				"run_status": run_status,
				"graph_output": graph_output,
				"error_message": error_message,
				"updated_at": datetime.now(UTC),
			}
		)

	async def fail_runs_in_progress(self) -> None:
		for run_id, run in self._runs.items():
			if run.run_status == "in_progress":
				self._runs[run_id] = run.model_copy(update={"run_status": "failed"})

	# ------------------------------------------------------------------
	# Saved threads and runs
	# ------------------------------------------------------------------

	async def list_threads(
		self, owner_id: UUID, graph_name: str | None = None
	) -> list[SavedThread]:
		threads = [
			thread
			for thread in self._threads.values()
			if thread.owner_id == owner_id and graph_name in (None, thread.graph_name)
		]
		threads.sort(key=lambda thread: thread.use_number, reverse=True)

		return [
			SavedThread(
				thread_id=thread.thread_id,
				graph_name=thread.graph_name,
				created_at=thread.created_at,
				updated_at=thread.updated_at,
				latest_run=next(iter(self._list_runs(thread.thread_id)), None),
			)
			for thread in threads
		]

	async def list_runs(self, owner_id: UUID, thread_id: UUID) -> list[SavedRun] | None:
		if not self._owns_thread(owner_id, thread_id):
			return None
		return self._list_runs(thread_id)

	async def delete_thread(self, owner_id: UUID, thread_id: UUID) -> bool:
		if not self._owns_thread(owner_id, thread_id):
			return False

		runs = self._list_runs(thread_id)
		if any(run.run_status == "in_progress" for run in runs):
			raise RunHistoryError(f"a run of thread '{thread_id}' is still in progress")

		del self._threads[thread_id]
		for run in runs:
			del self._runs[run.run_id]
			del self._run_owner_ids[run.run_id]
		return True

	# ------------------------------------------------------------------
	# Helpers
	# ------------------------------------------------------------------

	def _owns_thread(self, owner_id: UUID, thread_id: UUID) -> bool:
		thread = self._threads.get(thread_id)
		return thread is not None and thread.owner_id == owner_id

	# Return the runs of a thread, the newest first
	def _list_runs(self, thread_id: UUID) -> list[SavedRun]:
		return [run for run in reversed(self._runs.values()) if run.thread_id == thread_id]
