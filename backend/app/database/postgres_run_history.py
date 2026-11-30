"""Save threads and runs in Postgres."""

from typing import Any
from uuid import UUID

from psycopg.errors import UniqueViolation

from app.database.database import Database
from app.database.run_history import FinishedRunStatus, RunHistoryError, SavedRun, SavedThread
from app.database.tables import runs, threads
from app.database.tables.runs import RunRow
from app.database.tables.threads import ThreadRow
from app.settings import RunSettings

# Explains a run that was still in progress when the backend stopped
BACKEND_STOPPED_ERROR_MESSAGE = "The backend stopped before the run ended."


# Describe a run row the way the server reports a saved run
def build_saved_run(run: RunRow) -> SavedRun:
	return SavedRun(
		run_id=run.id,
		thread_id=run.thread_id,
		run_status=run.run_status,
		graph_input=run.graph_input,
		graph_output=run.graph_output,
		error_message=run.error_message,
		created_at=run.created_at,
		updated_at=run.updated_at,
	)


# Describe a thread row and the run that started last on it as a saved thread
def build_saved_thread(thread: ThreadRow, latest_run: RunRow | None) -> SavedThread:
	return SavedThread(
		thread_id=thread.id,
		graph_name=thread.graph_name,
		created_at=thread.created_at,
		updated_at=thread.updated_at,
		latest_run=None if latest_run is None else build_saved_run(latest_run),
	)


class PostgresRunHistory:
	"""Keep the run history in the threads and runs tables, one transaction per call."""

	def __init__(self, database: Database, run_settings: RunSettings) -> None:
		self._database = database
		self._run_settings = run_settings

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
		try:
			async with self._database.open_owner_transaction(owner_id) as database_connection:
				# Create the thread on its first run, then read it the way its owner sees it
				await threads.create_thread(database_connection, thread_id, owner_id, graph_name)
				thread = await threads.get_thread(database_connection, thread_id)

				# Refuse a thread the owner cannot read, which is one another user created
				if thread is None:
					raise RunHistoryError(f"thread_id '{thread_id}' is already in use")
				if thread.graph_name != graph_name:
					raise RunHistoryError(
						f"thread '{thread_id}' belongs to the graph '{thread.graph_name}', "
						f"not to '{graph_name}'"
					)

				# Save the run and move its thread to the top of the list of threads
				await runs.create_run(database_connection, run_id, owner_id, thread_id, graph_input)
				await threads.touch_thread(database_connection, thread_id)
		except UniqueViolation as error:
			raise RunHistoryError(f"run_id '{run_id}' is already in use") from error

	async def save_run_finish(
		self,
		owner_id: UUID,
		run_id: UUID,
		run_status: FinishedRunStatus,
		graph_output: dict[str, Any] | None = None,
		error_message: str | None = None,
	) -> None:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			await runs.finish_run(
				database_connection, run_id, run_status, graph_output, error_message
			)

	async def fail_runs_in_progress(self) -> None:
		async with self._database.open_backend_transaction() as database_connection:
			await runs.fail_runs_in_progress(database_connection, BACKEND_STOPPED_ERROR_MESSAGE)

	# ------------------------------------------------------------------
	# Saved threads and runs
	# ------------------------------------------------------------------

	async def list_threads(
		self, owner_id: UUID, graph_name: str | None = None
	) -> list[SavedThread]:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			listed_threads = await threads.list_threads(
				database_connection, graph_name, self._run_settings.max_listed_threads
			)
			latest_runs = await runs.get_latest_runs(
				database_connection, [thread.id for thread in listed_threads]
			)

		return [build_saved_thread(thread, latest_runs.get(thread.id)) for thread in listed_threads]

	async def list_runs(self, owner_id: UUID, thread_id: UUID) -> list[SavedRun] | None:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			if await threads.get_thread(database_connection, thread_id) is None:
				return None
			listed_runs = await runs.list_runs(
				database_connection, thread_id, self._run_settings.max_listed_runs
			)

		return [build_saved_run(run) for run in listed_runs]

	async def delete_thread(self, owner_id: UUID, thread_id: UUID) -> bool:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			if await threads.get_thread(database_connection, thread_id) is None:
				return False

			# Refuse to delete a thread while a run could still write to it
			if await runs.has_run_in_progress(database_connection, thread_id):
				raise RunHistoryError(f"a run of thread '{thread_id}' is still in progress")

			return await threads.delete_thread(database_connection, thread_id)
