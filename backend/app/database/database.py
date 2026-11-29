"""Hold the pool of database connections and open the transactions every query runs in."""

import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.config import (
	DATABASE_CONNECTION_POOL_MAX_SIZE,
	DATABASE_CONNECTION_POOL_MIN_SIZE,
	DATABASE_OPEN_TIMEOUT_SECONDS,
)

DATABASE_URL_NAME = "DATABASE_URL"

DatabaseConnection = AsyncConnection[DictRow]


class MissingDatabaseUrlError(RuntimeError):
	"""Report a database address that the environment does not hold."""


class UnsupportedEventLoopError(RuntimeError):
	"""Report an event loop on which psycopg cannot open a database connection."""


class UnreachableDatabaseError(RuntimeError):
	"""Report a database that did not answer when the pool was opened."""


# Return the address of the database from the environment, refusing a missing one
def read_database_url() -> str:
	database_url = os.getenv(DATABASE_URL_NAME)
	if not database_url:
		raise MissingDatabaseUrlError(
			f"{DATABASE_URL_NAME} is not set. Add it to backend/.env, "
			"since the backend keeps its users, threads and runs in Postgres."
		)
	return database_url


# Refuse the Windows event loop psycopg cannot use, which uvicorn picks when it does not reload
def check_event_loop() -> None:
	proactor_event_loop = getattr(asyncio, "ProactorEventLoop", None)
	if proactor_event_loop is None:
		return

	if isinstance(asyncio.get_running_loop(), proactor_event_loop):
		raise UnsupportedEventLoopError(
			"psycopg cannot open a database connection on the Windows ProactorEventLoop. "
			"Start uvicorn with `--reload` or with `--loop asyncio:SelectorEventLoop`."
		)


class Database:
	"""Share one pool of database connections and open every transaction on it.

	An owner transaction acts for one user, and Postgres hides every row that user does not
	own. A backend transaction acts for no user and reads every row.
	"""

	def __init__(self, database_url: str) -> None:
		self._database_connection_pool: AsyncConnectionPool[DatabaseConnection] = (
			AsyncConnectionPool(
				database_url,
				min_size=DATABASE_CONNECTION_POOL_MIN_SIZE,
				max_size=DATABASE_CONNECTION_POOL_MAX_SIZE,
				open=False,
				# Commit outside a transaction and return rows as dicts, as LangGraph also requires
				kwargs={"autocommit": True, "row_factory": dict_row},
			)
		)

	# ------------------------------------------------------------------
	# Pool
	# ------------------------------------------------------------------

	# Open the pool and wait for the database to answer, so a wrong address fails here
	async def open(self, open_timeout_seconds: float = DATABASE_OPEN_TIMEOUT_SECONDS) -> None:
		check_event_loop()

		try:
			await self._database_connection_pool.open(wait=True, timeout=open_timeout_seconds)
		except BaseException as error:
			# Stop the pool from retrying in the background after the failure is reported
			await self._database_connection_pool.close()

			if isinstance(error, PoolTimeout):
				raise UnreachableDatabaseError(
					f"The database did not answer within {open_timeout_seconds:g} seconds. "
					f"Start the local Postgres with `supabase start`, or check {DATABASE_URL_NAME}."
				) from error
			raise

	# Close every database connection of the pool
	async def close(self) -> None:
		await self._database_connection_pool.close()

	# ------------------------------------------------------------------
	# Transactions
	# ------------------------------------------------------------------

	@asynccontextmanager
	async def open_owner_transaction(self, owner_id: UUID) -> AsyncGenerator[DatabaseConnection]:
		"""Open a transaction that acts for one owner.

		Args:
			owner_id: The id of the user whose rows the transaction may read and write.

		Yields:
			A database connection on which Postgres applies the row level security policies
			of that owner until the transaction ends.
		"""
		async with (
			self._database_connection_pool.connection() as database_connection,
			database_connection.transaction(),
		):
			# Switch to the role the policies bind, and name the owner, for this transaction only
			await database_connection.execute("set local role row_owner")
			await database_connection.execute(
				"select set_config('app.owner_id', %s, true)", (str(owner_id),)
			)

			yield database_connection

	# Open a transaction that acts for no owner, for work that belongs to the backend itself
	@asynccontextmanager
	async def open_backend_transaction(self) -> AsyncGenerator[DatabaseConnection]:
		async with (
			self._database_connection_pool.connection() as database_connection,
			database_connection.transaction(),
		):
			yield database_connection


# Create the database at the address the environment names
def create_database() -> Database:
	return Database(read_database_url())
