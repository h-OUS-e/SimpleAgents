"""Read and write the threads table."""

from typing import ClassVar
from uuid import UUID

from psycopg.rows import class_row

from app.database.database import DatabaseConnection
from app.database.tables.table_row import OwnedTableRow


class ThreadRow(OwnedTableRow):
	table_name: ClassVar[str] = "threads"

	graph_name: str


# Create the thread with this id, leaving a thread that already exists as it is
async def create_thread(
	database_connection: DatabaseConnection, thread_id: UUID, owner_id: UUID, graph_name: str
) -> None:
	await database_connection.execute(
		"insert into threads (id, owner_id, graph_name) values (%s, %s, %s) "
		"on conflict (id) do nothing",
		(thread_id, owner_id, graph_name),
	)


# Return the thread with this id, or None when the transaction may not read such a thread
async def get_thread(database_connection: DatabaseConnection, thread_id: UUID) -> ThreadRow | None:
	async with database_connection.cursor(row_factory=class_row(ThreadRow)) as cursor:
		await cursor.execute("select * from threads where id = %s", (thread_id,))
		return await cursor.fetchone()


# Return the threads the transaction may read, the one used last first, of one graph when named
async def list_threads(
	database_connection: DatabaseConnection, graph_name: str | None, max_threads: int
) -> list[ThreadRow]:
	async with database_connection.cursor(row_factory=class_row(ThreadRow)) as cursor:
		await cursor.execute(
			"select * from threads "
			"where %(graph_name)s::text is null or graph_name = %(graph_name)s "
			"order by updated_at desc limit %(max_threads)s",
			{"graph_name": graph_name, "max_threads": max_threads},
		)
		return await cursor.fetchall()


# Return the id of every thread the transaction may read, with no limit
async def list_thread_ids(database_connection: DatabaseConnection) -> list[UUID]:
	cursor = await database_connection.execute("select id from threads")
	return [thread["id"] for thread in await cursor.fetchall()]


# Mark the thread as used now, which moves it to the top of the list of threads
async def touch_thread(database_connection: DatabaseConnection, thread_id: UUID) -> None:
	await database_connection.execute(
		"update threads set updated_at = now() where id = %s", (thread_id,)
	)


# Delete the thread with this id and return whether the transaction could delete such a thread
async def delete_thread(database_connection: DatabaseConnection, thread_id: UUID) -> bool:
	cursor = await database_connection.execute("delete from threads where id = %s", (thread_id,))
	return cursor.rowcount == 1
