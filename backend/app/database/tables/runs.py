"""Read and write the runs table."""

from typing import Any, ClassVar
from uuid import UUID

from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from app.database.database import DatabaseConnection
from app.database.run_history import FinishedRunStatus, RunStatus
from app.database.tables.table_row import OwnedTableRow


class RunRow(OwnedTableRow):
	table_name: ClassVar[str] = "runs"

	thread_id: UUID
	run_status: RunStatus
	graph_input: dict[str, Any]
	graph_output: dict[str, Any] | None
	error_message: str | None


# Create a run in progress on a thread of the same owner
async def create_run(
	database_connection: DatabaseConnection,
	run_id: UUID,
	owner_id: UUID,
	thread_id: UUID,
	graph_input: dict[str, Any],
) -> None:
	await database_connection.execute(
		"insert into runs (id, owner_id, thread_id, run_status, graph_input) "
		"values (%s, %s, %s, 'in_progress', %s)",
		(run_id, owner_id, thread_id, Jsonb(graph_input)),
	)


# Save how a run ended, with its graph output or the error that ended it
async def finish_run(
	database_connection: DatabaseConnection,
	run_id: UUID,
	run_status: FinishedRunStatus,
	graph_output: dict[str, Any] | None,
	error_message: str | None,
) -> None:
	await database_connection.execute(
		"update runs set run_status = %s, graph_output = %s, error_message = %s where id = %s",
		(
			run_status,
			None if graph_output is None else Jsonb(graph_output),
			error_message,
			run_id,
		),
	)


# Mark every run in progress that the transaction may read as failed, with the given reason
async def fail_runs_in_progress(
	database_connection: DatabaseConnection, error_message: str
) -> None:
	await database_connection.execute(
		"update runs set run_status = 'failed', error_message = %s "
		"where run_status = 'in_progress'",
		(error_message,),
	)


# Return the runs of a thread, the newest first
async def list_runs(
	database_connection: DatabaseConnection, thread_id: UUID, max_runs: int
) -> list[RunRow]:
	async with database_connection.cursor(row_factory=class_row(RunRow)) as cursor:
		await cursor.execute(
			"select * from runs where thread_id = %s order by created_at desc limit %s",
			(thread_id, max_runs),
		)
		return await cursor.fetchall()


# Return the run that started last on each of the given threads, keyed by thread id
async def get_latest_runs(
	database_connection: DatabaseConnection, thread_ids: list[UUID]
) -> dict[UUID, RunRow]:
	async with database_connection.cursor(row_factory=class_row(RunRow)) as cursor:
		await cursor.execute(
			"select distinct on (thread_id) * from runs where thread_id = any(%s) "
			"order by thread_id, created_at desc",
			(thread_ids,),
		)
		return {run.thread_id: run for run in await cursor.fetchall()}


# Return whether a run of the thread is still in progress
async def has_run_in_progress(database_connection: DatabaseConnection, thread_id: UUID) -> bool:
	cursor = await database_connection.execute(
		"select exists (select 1 from runs where thread_id = %s and run_status = 'in_progress') "
		"as has_run_in_progress",
		(thread_id,),
	)
	run_check = await cursor.fetchone()
	return run_check is not None and run_check["has_run_in_progress"]
