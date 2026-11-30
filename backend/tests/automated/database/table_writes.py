"""Write rows of the core tables for the database tests, with SQL of their own."""

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.database.database import Database, DatabaseConnection
from app.database.tables.table_row import create_row_id

GRAPH_NAME = "article"
GRAPH_INPUT: dict[str, Any] = {"topic": "rain"}


# Insert a thread on an open transaction, owned by whichever user the caller names
async def insert_thread(database_connection: DatabaseConnection, thread_owner_id: UUID) -> UUID:
	thread_id = create_row_id()
	await database_connection.execute(
		"insert into threads (id, owner_id, graph_name) values (%s, %s, %s)",
		(thread_id, thread_owner_id, GRAPH_NAME),
	)
	return thread_id


# Insert a run on an open transaction, on whichever thread the caller names
async def insert_run(
	database_connection: DatabaseConnection,
	run_owner_id: UUID,
	thread_id: UUID,
	run_status: str = "in_progress",
) -> UUID:
	run_id = create_row_id()
	await database_connection.execute(
		"insert into runs (id, owner_id, thread_id, run_status, graph_input) "
		"values (%s, %s, %s, %s, %s)",
		(run_id, run_owner_id, thread_id, run_status, Jsonb(GRAPH_INPUT)),
	)
	return run_id


# Create a thread that an owner owns, in an owner transaction of its own
async def create_thread(database: Database, owner_id: UUID) -> UUID:
	async with database.open_owner_transaction(owner_id) as database_connection:
		return await insert_thread(database_connection, owner_id)


# Return the ids of every thread an open transaction may read
async def read_thread_ids(database_connection: DatabaseConnection) -> set[UUID]:
	cursor = await database_connection.execute("select id from threads")
	return {thread["id"] for thread in await cursor.fetchall()}
