"""Give the database tests a database on the local Postgres, or skip them when it is not running."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from uuid import UUID

import psycopg
import pytest

from app.database.checkpointer import open_checkpointer
from app.database.database import Database
from app.database.table_row import create_row_id
from app.database.users import create_user

# Names the database of `supabase start`, so a test can never write to a hosted database
LOCAL_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

# Give up on the local Postgres after this long, since it answers at once when it is running
POSTGRES_CONNECT_TIMEOUT_SECONDS = 3


# Run the database tests on a selector event loop, which psycopg requires on Windows
def pytest_asyncio_loop_factories(
	config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
	return {"selector": asyncio.SelectorEventLoop}


# ------------------------------------------------------------------
# Database
# ------------------------------------------------------------------


# Report whether the local Postgres answers, asking it once for the whole test session
@pytest.fixture(scope="session")
def is_postgres_running() -> bool:
	try:
		psycopg.connect(
			LOCAL_DATABASE_URL, connect_timeout=POSTGRES_CONNECT_TIMEOUT_SECONDS
		).close()
	except psycopg.OperationalError:
		return False
	return True


# Open a database on the local Postgres, or skip the test when Postgres is not running
@pytest.fixture
async def database(is_postgres_running: bool) -> AsyncGenerator[Database]:
	if not is_postgres_running:
		pytest.skip("Postgres is not running. Start it with `supabase start` in the repo root.")

	database = Database(LOCAL_DATABASE_URL)
	await database.open()
	yield database
	await database.close()


# ------------------------------------------------------------------
# Users
# ------------------------------------------------------------------


# Create a user that exists only for the length of one test
async def create_test_user(database: Database) -> UUID:
	user_id = create_row_id()
	async with database.open_backend_transaction() as database_connection:
		await create_user(database_connection, user_id)
	return user_id


# Delete a test user, which also deletes every row it owns
async def delete_test_user(database: Database, user_id: UUID) -> None:
	async with database.open_backend_transaction() as database_connection:
		await database_connection.execute("delete from users where id = %s", (user_id,))


@pytest.fixture
async def owner_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = await create_test_user(database)
	yield user_id
	await delete_test_user(database, user_id)


@pytest.fixture
async def other_owner_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = await create_test_user(database)
	yield user_id
	await delete_test_user(database, user_id)


# ------------------------------------------------------------------
# Threads
# ------------------------------------------------------------------


# Name a thread for the test, and delete the checkpoints LangGraph kept for it afterwards
@pytest.fixture
async def thread_id(database: Database) -> AsyncGenerator[UUID]:
	thread_id = create_row_id()
	yield thread_id
	checkpointer = await open_checkpointer(database)
	await checkpointer.adelete_thread(str(thread_id))
