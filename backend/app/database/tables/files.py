"""Read and write the files table."""

from typing import ClassVar
from uuid import UUID

from psycopg.rows import class_row

from app.database.database import DatabaseConnection
from app.database.tables.table_row import OwnedTableRow


class FileRow(OwnedTableRow):
	table_name: ClassVar[str] = "files"

	content_type: str
	byte_size: int
	file_name: str | None
	run_id: UUID | None


# Create the row of a file, leaving a file that already exists as it is
async def create_file(
	database_connection: DatabaseConnection,
	file_id: UUID,
	owner_id: UUID,
	content_type: str,
	byte_size: int,
	file_name: str | None,
	run_id: UUID | None,
) -> None:
	await database_connection.execute(
		"insert into files (id, owner_id, content_type, byte_size, file_name, run_id) "
		"values (%s, %s, %s, %s, %s, %s) on conflict (id) do nothing",
		(file_id, owner_id, content_type, byte_size, file_name, run_id),
	)


# Return the file with this id, or None when the transaction may not read such a file
async def get_file(database_connection: DatabaseConnection, file_id: UUID) -> FileRow | None:
	async with database_connection.cursor(row_factory=class_row(FileRow)) as cursor:
		await cursor.execute("select * from files where id = %s", (file_id,))
		return await cursor.fetchone()


# Return the files the transaction may read, the newest first
async def list_files(database_connection: DatabaseConnection, max_files: int) -> list[FileRow]:
	async with database_connection.cursor(row_factory=class_row(FileRow)) as cursor:
		await cursor.execute(
			"select * from files order by created_at desc, id desc limit %s", (max_files,)
		)
		return await cursor.fetchall()


# Delete the file with this id and return whether the transaction could delete such a file
async def delete_file(database_connection: DatabaseConnection, file_id: UUID) -> bool:
	cursor = await database_connection.execute("delete from files where id = %s", (file_id,))
	return cursor.rowcount == 1
