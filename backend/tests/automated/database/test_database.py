"""Open owner and backend transactions on the local Postgres and check what each may read."""

import asyncio
import sys
from typing import Any
from uuid import UUID

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.database.database import (
	DATABASE_URL_NAME,
	Database,
	MissingDatabaseUrlError,
	UnreachableDatabaseError,
	UnsupportedEventLoopError,
	read_database_url,
)
from tests.automated.database.conftest import LOCAL_DATABASE_URL
from tests.automated.database.table_writes import create_thread, insert_thread, read_thread_ids
from tests.automated.default_settings import DEFAULT_SETTINGS

# ------------------------------------------------------------------
# Owner transactions
# ------------------------------------------------------------------


async def test_owner_reads_only_its_own_rows(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	thread_id = await create_thread(database, owner_id)
	await create_thread(database, other_owner_id)

	async with database.open_owner_transaction(owner_id) as database_connection:
		thread_ids = await read_thread_ids(database_connection)

	assert thread_ids == {thread_id}


async def test_refuses_a_row_written_for_another_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_thread(database_connection, other_owner_id)


async def test_owner_cannot_delete_the_rows_of_another_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	other_thread_id = await create_thread(database, other_owner_id)

	async with database.open_owner_transaction(owner_id) as database_connection:
		await database_connection.execute("delete from threads")

	async with database.open_owner_transaction(other_owner_id) as database_connection:
		assert await read_thread_ids(database_connection) == {other_thread_id}


async def test_ends_the_owner_role_with_the_transaction(database: Database, owner_id: UUID) -> None:
	async with database.open_owner_transaction(owner_id) as database_connection:
		cursor = await database_connection.execute(
			"select current_user as role_name, current_owner_id() as owner_id"
		)
		assert await cursor.fetchone() == {"role_name": "row_owner", "owner_id": owner_id}

	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select current_user as role_name, current_owner_id() as owner_id"
		)
		assert await cursor.fetchone() == {"role_name": "postgres", "owner_id": None}


async def test_undoes_every_write_when_the_transaction_fails(
	database: Database, owner_id: UUID
) -> None:
	with pytest.raises(RuntimeError):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_thread(database_connection, owner_id)
			raise RuntimeError("fail after the write")

	async with database.open_owner_transaction(owner_id) as database_connection:
		assert await read_thread_ids(database_connection) == set()


# ------------------------------------------------------------------
# Backend transactions
# ------------------------------------------------------------------


async def test_backend_transaction_reads_the_rows_of_every_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	thread_id = await create_thread(database, owner_id)
	other_thread_id = await create_thread(database, other_owner_id)

	async with database.open_backend_transaction() as database_connection:
		thread_ids = await read_thread_ids(database_connection)

	assert {thread_id, other_thread_id} <= thread_ids


# ------------------------------------------------------------------
# Database address
# ------------------------------------------------------------------


def test_refuses_a_missing_database_address(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv(DATABASE_URL_NAME, raising=False)

	with pytest.raises(MissingDatabaseUrlError):
		read_database_url()


async def test_refuses_a_database_that_does_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
	# Fail the way the pool does when no database answers, without waiting for its timeout
	async def fail_to_open(*arguments: Any, **keyword_arguments: Any) -> None:
		raise PoolTimeout("pool initialization incomplete")

	monkeypatch.setattr(AsyncConnectionPool, "open", fail_to_open)
	database = Database(LOCAL_DATABASE_URL, DEFAULT_SETTINGS.database)

	with pytest.raises(UnreachableDatabaseError):
		await database.open()


# ------------------------------------------------------------------
# Event loop
# ------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has the ProactorEventLoop")
def test_refuses_the_event_loop_psycopg_cannot_use() -> None:
	database = Database(LOCAL_DATABASE_URL, DEFAULT_SETTINGS.database)

	with pytest.raises(UnsupportedEventLoopError):
		asyncio.run(database.open(), loop_factory=asyncio.ProactorEventLoop)
