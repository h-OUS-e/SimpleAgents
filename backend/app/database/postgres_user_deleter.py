"""Delete a user from Postgres, the checkpoint tables and the file bucket."""

from uuid import UUID

from app.database.checkpointer import PostgresCheckpointer
from app.database.database import Database
from app.database.file_bucket import FileBucket
from app.database.postgres_file_library import build_owner_file_key_prefix
from app.database.tables import threads, users


class PostgresUserDeleter:
	"""Delete a user in an order that never leaves a row whose bytes are gone.

	The checkpoints go first, while the threads rows still name them, since the checkpoint
	tables have no owner column. The users row goes next, which deletes every row the user owns
	through its `owner_id` foreign key, including the rows of tables an app adds. The bytes go
	last, once no row refers to them, found by the prefix every file key of the user starts with.

	A failure before the users row is deleted leaves the row, and one after leaves only bytes
	under the prefix, so calling `delete_user` again finds what is left either way.
	"""

	def __init__(
		self, database: Database, file_bucket: FileBucket, checkpointer: PostgresCheckpointer
	) -> None:
		self._database = database
		self._file_bucket = file_bucket
		self._checkpointer = checkpointer

	async def delete_user(self, user_id: UUID, *, is_user_created_again: bool) -> None:
		# Delete the checkpoints of every thread of the user, found as that user
		async with self._database.open_owner_transaction(user_id) as database_connection:
			thread_ids = await threads.list_thread_ids(database_connection)
		await self._checkpointer.aprune(
			[str(thread_id) for thread_id in thread_ids], strategy="delete"
		)

		# Delete the users row and every row it owns, creating the row again when asked to
		async with self._database.open_backend_transaction() as database_connection:
			await users.delete_user(database_connection, user_id)
			if is_user_created_again:
				await users.create_user(database_connection, user_id)

		await self.delete_outside_tables(user_id)

	async def delete_outside_tables(self, user_id: UUID) -> None:
		"""Delete what the backend keeps for a user outside the tables, once their rows are gone.

		An app that keeps data in another place overrides this, calls it through `super()`,
		and deletes its own data by a key that names the user, which a second call still finds.

		Args:
			user_id: The user whose users row and owned rows are already deleted.
		"""
		await self._file_bucket.delete_files_under_prefix(build_owner_file_key_prefix(user_id))
