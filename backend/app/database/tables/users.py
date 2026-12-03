"""Read and write the users table."""

from typing import ClassVar
from uuid import UUID

from psycopg.rows import class_row

from app.database.database import DatabaseConnection
from app.database.tables.table_row import TableRow


class UserRow(TableRow):
	table_name: ClassVar[str] = "users"


# Create the user with this id, leaving a user that already exists as it is
async def create_user(database_connection: DatabaseConnection, user_id: UUID) -> None:
	await database_connection.execute(
		"insert into users (id) values (%s) on conflict (id) do nothing", (user_id,)
	)


# Delete the user with this id, which deletes every row it owns through their owner_id foreign key
async def delete_user(database_connection: DatabaseConnection, user_id: UUID) -> None:
	await database_connection.execute("delete from users where id = %s", (user_id,))


# Return the user with this id, or None when the transaction may not read such a user
async def get_user(database_connection: DatabaseConnection, user_id: UUID) -> UserRow | None:
	async with database_connection.cursor(row_factory=class_row(UserRow)) as cursor:
		await cursor.execute("select * from users where id = %s", (user_id,))
		return await cursor.fetchone()
