"""Check what the core tables refuse and what they do without being asked."""

from uuid import UUID

import psycopg
import pytest

from app.database.database import Database
from tests.automated.database.conftest import create_test_user, delete_test_user
from tests.automated.database.table_writes import create_thread, insert_run, read_thread_ids


async def test_refuses_a_run_on_the_thread_of_another_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	other_thread_id = await create_thread(database, other_owner_id)

	with pytest.raises(psycopg.errors.ForeignKeyViolation):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_run(database_connection, owner_id, other_thread_id)


async def test_refuses_an_unknown_run_status(database: Database, owner_id: UUID) -> None:
	thread_id = await create_thread(database, owner_id)

	with pytest.raises(psycopg.errors.CheckViolation):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_run(database_connection, owner_id, thread_id, run_status="paused")


async def test_sets_updated_at_when_a_row_is_updated(database: Database, owner_id: UUID) -> None:
	thread_id = await create_thread(database, owner_id)

	async with database.open_owner_transaction(owner_id) as database_connection:
		cursor = await database_connection.execute(
			"update threads set graph_name = 'postcard' where id = %s "
			"returning created_at, updated_at",
			(thread_id,),
		)
		thread = await cursor.fetchone()

	assert thread is not None
	assert thread["updated_at"] > thread["created_at"]


async def test_deletes_the_runs_of_a_deleted_thread(database: Database, owner_id: UUID) -> None:
	thread_id = await create_thread(database, owner_id)

	async with database.open_owner_transaction(owner_id) as database_connection:
		await insert_run(database_connection, owner_id, thread_id)
		await database_connection.execute("delete from threads where id = %s", (thread_id,))
		cursor = await database_connection.execute("select id from runs")
		runs = await cursor.fetchall()

	assert runs == []


async def test_deletes_every_row_of_a_deleted_user(database: Database) -> None:
	user_id = await create_test_user(database)
	thread_id = await create_thread(database, user_id)

	await delete_test_user(database, user_id)

	async with database.open_backend_transaction() as database_connection:
		assert thread_id not in await read_thread_ids(database_connection)
