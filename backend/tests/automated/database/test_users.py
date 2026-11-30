"""Create and read users on the local Postgres."""

from uuid import UUID

from app.database.database import Database
from app.database.tables.users import create_user, get_user


async def test_leaves_a_user_that_already_exists_as_it_is(
	database: Database, owner_id: UUID
) -> None:
	async with database.open_backend_transaction() as database_connection:
		user = await get_user(database_connection, owner_id)
		await create_user(database_connection, owner_id)

		assert await get_user(database_connection, owner_id) == user


async def test_owner_reads_its_own_user_and_no_other(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	async with database.open_owner_transaction(owner_id) as database_connection:
		user = await get_user(database_connection, owner_id)
		other_user = await get_user(database_connection, other_owner_id)

	assert user is not None
	assert user.id == owner_id
	assert other_user is None
