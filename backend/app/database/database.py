"""Hold the pools of database connections and open the transactions every query runs in."""

import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.settings import DatabaseSettings

DATABASE_URL_NAME = "DATABASE_URL"

# Names the Postgres schema in which LangGraph keeps its checkpoint tables
CHECKPOINT_SCHEMA_NAME = "langgraph"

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


# Point a database connection at the schema LangGraph keeps its checkpoint tables in
async def use_checkpoint_schema(database_connection: DatabaseConnection) -> None:
	await database_connection.execute(f"set search_path to {CHECKPOINT_SCHEMA_NAME}")


# Create a pool that stays closed until the database opens it
def create_database_connection_pool(
	database_url: str,
	database_settings: DatabaseSettings,
	configure: Callable[[DatabaseConnection], Awaitable[None]] | None = None,
) -> AsyncConnectionPool[DatabaseConnection]:
	return AsyncConnectionPool(
		database_url,
		min_size=database_settings.database_connection_pool_min_size,
		max_size=database_settings.database_connection_pool_max_size,
		open=False,
		configure=configure,
		# Commit outside a transaction and return rows as dicts, as LangGraph requires
		kwargs={"autocommit": True, "row_factory": dict_row},
	)


class Database:
	"""Hold the pools of database connections and open every transaction of the backend.

	An owner transaction acts for one user, and Postgres hides every row the policies of its
	table do not let that user read. A backend transaction acts for no user and reads every
	row. LangGraph keeps its checkpoints through a pool of its own, which reads the checkpoint
	schema.
	"""

	def __init__(self, database_url: str, database_settings: DatabaseSettings) -> None:
		self._open_timeout_seconds = database_settings.database_open_timeout_seconds
		self._database_connection_pool = create_database_connection_pool(
			database_url, database_settings
		)

		# Keep the database connections LangGraph uses apart, since they read another schema
		self.checkpoint_database_connection_pool = create_database_connection_pool(
			database_url, database_settings, configure=use_checkpoint_schema
		)

	# ------------------------------------------------------------------
	# Pools
	# ------------------------------------------------------------------

	# Open both pools and wait for the database to answer, so a wrong address fails here
	async def open(self) -> None:
		check_event_loop()
		open_timeout_seconds = self._open_timeout_seconds

		try:
			await self._database_connection_pool.open(wait=True, timeout=open_timeout_seconds)
			await self.checkpoint_database_connection_pool.open(
				wait=True, timeout=open_timeout_seconds
			)
		except BaseException as error:
			# Stop the pools from retrying in the background after the failure is reported
			await self.close()

			if isinstance(error, PoolTimeout):
				raise UnreachableDatabaseError(
					f"The database did not answer within {open_timeout_seconds:g} seconds. "
					f"Start the local Postgres with `supabase start`, or check {DATABASE_URL_NAME}."
				) from error
			raise

	# Close every database connection of both pools
	async def close(self) -> None:
		await self._database_connection_pool.close()
		await self.checkpoint_database_connection_pool.close()

	# ------------------------------------------------------------------
	# Transactions
	# ------------------------------------------------------------------

	@asynccontextmanager
	async def open_owner_transaction(self, owner_id: UUID) -> AsyncGenerator[DatabaseConnection]:
		"""Open a transaction that acts for one owner.

		Args:
			owner_id: The id of the user the transaction acts for, who reads and writes the rows
				they own and reads the shared rows and public rows the policies let them.

		Yields:
			A database connection on which Postgres applies the row level security policies
			to that user until the transaction ends.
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


# Create the database at the address the environment names, with the pools the settings size
def create_database(database_settings: DatabaseSettings) -> Database:
	return Database(read_database_url(), database_settings)
