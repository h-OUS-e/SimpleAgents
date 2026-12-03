"""Create the checkpointer that keeps LangGraph checkpoints in Postgres."""

from collections.abc import Sequence

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from app.database.database import Database, DatabaseConnection

# Deletes the writes, blobs and checkpoints of every subgraph call of the given threads
_DELETE_SUBGRAPH_CALLS_SQL = tuple(
	f"delete from {table_name} where thread_id = any(%s) and strpos(checkpoint_ns, ':') > 0"
	for table_name in ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
)


class PostgresCheckpointer(AsyncPostgresSaver):
	"""Keep LangGraph checkpoints in Postgres, where `keep_latest` leaves one checkpoint per run.

	LangGraph's `keep_latest` keeps the latest checkpoint of every namespace, and deletes the
	namespace of a subgraph call, such as an agent a node calls, with the root checkpoint the
	call started from. A run that is cancelled or fails saves the call it stopped in, whose
	root checkpoint is the latest one, so that call outlives the prune. No later run reads it,
	since every call gets a namespace of its own. `aprune` here also deletes every subgraph call
	namespace, which a task id after a ":" marks, so the thread keeps its latest root checkpoint
	and the latest checkpoint of each subgraph compiled with `checkpointer=True`.
	"""

	def __init__(self, checkpoint_database_connection_pool: AsyncConnectionPool) -> None:
		super().__init__(checkpoint_database_connection_pool)
		self._checkpoint_database_connection_pool: AsyncConnectionPool[DatabaseConnection] = (
			checkpoint_database_connection_pool
		)

	async def aprune(self, thread_ids: Sequence[str], *, strategy: str = "keep_latest") -> None:
		"""Prune the checkpoints of the given threads.

		Args:
			thread_ids: The threads to prune.
			strategy: `"delete"` removes every checkpoint of the threads. `"keep_latest"` keeps
				the latest root checkpoint of each thread, and the latest checkpoint of each
				subgraph compiled with `checkpointer=True`.

		Raises:
			NotImplementedError: `strategy` is `"keep_latest"` and a thread uses a
				`DeltaChannel`, which LangGraph refuses to prune.
		"""
		await super().aprune(thread_ids, strategy=strategy)
		if strategy != "keep_latest" or not thread_ids:
			return

		# Delete the subgraph calls the prune kept, in one transaction
		thread_id_texts = [str(thread_id) for thread_id in thread_ids]
		async with (
			self._checkpoint_database_connection_pool.connection() as database_connection,
			database_connection.transaction(),
		):
			for delete_sql in _DELETE_SUBGRAPH_CALLS_SQL:
				await database_connection.execute(delete_sql, (thread_id_texts,))


# Create the checkpointer on an open database, creating or updating the tables LangGraph owns
async def open_checkpointer(database: Database) -> PostgresCheckpointer:
	checkpointer = PostgresCheckpointer(database.checkpoint_database_connection_pool)
	await checkpointer.setup()
	return checkpointer
