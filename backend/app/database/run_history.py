"""Define what is saved about threads and runs, and the interface the api layer saves through."""

from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel

RunStatus = Literal["in_progress", "completed", "cancelled", "failed"]
FinishedRunStatus = Literal["completed", "cancelled", "failed"]


class SavedRun(BaseModel):
	run_id: UUID
	thread_id: UUID
	run_status: RunStatus
	graph_input: dict[str, Any]
	graph_output: dict[str, Any] | None
	error_message: str | None
	created_at: datetime
	updated_at: datetime


class SavedThread(BaseModel):
	thread_id: UUID
	graph_name: str
	created_at: datetime
	updated_at: datetime
	# Holds the run that started last on the thread, which tells a list what the thread is about
	latest_run: SavedRun | None


class RunHistoryError(ValueError):
	"""Report a thread or a run that the run history refuses to save."""


class RunHistory(Protocol):
	"""Save threads and runs for their owner, and return what was saved."""

	async def save_run_start(
		self,
		owner_id: UUID,
		run_id: UUID,
		thread_id: UUID,
		graph_name: str,
		graph_input: dict[str, Any],
	) -> None:
		"""Save a run that is starting, creating its thread on the first run.

		Args:
			owner_id: The user who started the run.
			run_id: The id the frontend gave the run.
			thread_id: The id the frontend gave the thread the run continues.
			graph_name: The graph the run executes.
			graph_input: The validated input of the run.

		Raises:
			RunHistoryError: The thread belongs to another user or another graph, or the
				run id is already in use.
		"""
		...

	# Save how a run ended, with its graph output or the error that ended it
	async def save_run_finish(
		self,
		owner_id: UUID,
		run_id: UUID,
		run_status: FinishedRunStatus,
		graph_output: dict[str, Any] | None = None,
		error_message: str | None = None,
	) -> None: ...

	# Mark every run still in progress as failed, since no run outlives the backend
	async def fail_runs_in_progress(self) -> None: ...

	# Return the threads of an owner, the one used last first, optionally of one graph only
	async def list_threads(
		self, owner_id: UUID, graph_name: str | None = None
	) -> list[SavedThread]: ...

	# Return the runs of a thread, the newest first, or None when the owner has no such thread
	async def list_runs(self, owner_id: UUID, thread_id: UUID) -> list[SavedRun] | None: ...

	async def delete_thread(self, owner_id: UUID, thread_id: UUID) -> bool:
		"""Delete a thread and its runs.

		Args:
			owner_id: The user who owns the thread.
			thread_id: The thread to delete.

		Returns:
			Whether the owner had such a thread.

		Raises:
			RunHistoryError: A run of the thread is still in progress.
		"""
		...
