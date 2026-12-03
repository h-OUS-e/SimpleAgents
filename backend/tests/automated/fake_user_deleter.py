"""Provide a user deleter that works on the fakes, so tests of the routes need no Postgres."""

from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.database.file_library import FileLibrary
from app.database.run_history import RunHistory


class FakeUserDeleter:
	"""Delete a user from the run history, the file library and the checkpointer the server holds.

	It deletes in the order `PostgresUserDeleter` does, and refuses a thread with a run in
	progress through the run history, as Postgres would lose the rows such a run writes.
	"""

	def __init__(
		self,
		run_history: RunHistory,
		file_library: FileLibrary,
		checkpointer: BaseCheckpointSaver,
	) -> None:
		self._run_history = run_history
		self._file_library = file_library
		self._checkpointer = checkpointer

		# Holds every user deleted so far, in order, with whether their users row was created again
		self.deleted_users: list[tuple[UUID, bool]] = []

	async def delete_user(self, user_id: UUID, *, is_user_created_again: bool) -> None:
		saved_threads = await self._run_history.list_threads(user_id)

		# Delete the checkpoints of every thread of the user
		for saved_thread in saved_threads:
			await self._checkpointer.adelete_thread(str(saved_thread.thread_id))

		# Delete the threads with their runs, then the files with their bytes
		for saved_thread in saved_threads:
			await self._run_history.delete_thread(user_id, saved_thread.thread_id)
		for saved_file in await self._file_library.list_files(user_id):
			await self._file_library.delete_file(user_id, saved_file.file_id)

		self.deleted_users.append((user_id, is_user_created_again))
