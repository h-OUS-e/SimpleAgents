"""Delete users from the local Postgres, its checkpoint tables and the local file bucket."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import TypedDict
from uuid import UUID

import pytest
from langgraph.graph import END, START, StateGraph
from psycopg import sql

from app.database.checkpointer import PostgresCheckpointer, open_checkpointer
from app.database.database import Database
from app.database.file_bucket import FileBucket
from app.database.postgres_file_library import PostgresFileLibrary, build_file_key
from app.database.postgres_run_history import PostgresRunHistory
from app.database.postgres_user_deleter import PostgresUserDeleter
from app.database.tables.table_row import create_row_id
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_file_embedder import FakeFileEmbedder

IMAGE_BYTES = b"\x89PNG not a real image"

# Lists the tables LangGraph keeps the checkpoints of every thread in
CHECKPOINT_TABLE_NAMES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


@dataclass(frozen=True)
class SavedUserData:
	thread_id: UUID
	file_id: UUID
	# Names bytes under the prefix of the user that no row refers to, as a failed upload leaves
	unreferenced_file_key: str


class NoteState(TypedDict):
	note_text: str


@pytest.fixture
async def checkpointer(database: Database) -> PostgresCheckpointer:
	return await open_checkpointer(database)


# Hold the threads a test saved checkpoints for, and delete those checkpoints once it ends
@pytest.fixture
async def checkpointed_thread_ids(
	checkpointer: PostgresCheckpointer,
) -> AsyncGenerator[list[UUID]]:
	checkpointed_thread_ids: list[UUID] = []
	yield checkpointed_thread_ids
	await checkpointer.aprune(
		[str(thread_id) for thread_id in checkpointed_thread_ids], strategy="delete"
	)


# Save checkpoints of a thread by running a graph of one node on it
async def save_checkpoints(checkpointer: PostgresCheckpointer, thread_id: UUID) -> None:
	graph_builder = StateGraph(NoteState)
	graph_builder.add_node("write_note", lambda state: {"note_text": f"{state['note_text']}!"})
	graph_builder.add_edge(START, "write_note")
	graph_builder.add_edge("write_note", END)

	graph = graph_builder.compile(checkpointer=checkpointer)
	await graph.ainvoke({"note_text": "rain"}, {"configurable": {"thread_id": str(thread_id)}})


async def save_user_data(
	database: Database,
	file_bucket: FileBucket,
	checkpointer: PostgresCheckpointer,
	checkpointed_thread_ids: list[UUID],
	user_id: UUID,
) -> SavedUserData:
	"""Save for a user a thread with a run and its checkpoints, and a file with an embedding.

	Args:
		database: The local Postgres.
		file_bucket: The bucket of the tests.
		checkpointer: The checkpointer of the local Postgres.
		checkpointed_thread_ids: The threads whose checkpoints the test deletes once it ends,
			to which this adds the thread it saves.
		user_id: The user who owns everything saved.

	Returns:
		The ids of the thread and the file, and the key of bytes under the prefix of the user
		that no row refers to.
	"""
	# Save a completed run on a thread, with the checkpoints the run left
	thread_id = create_row_id()
	run_id = create_row_id()
	run_history = PostgresRunHistory(database, DEFAULT_SETTINGS.runs)
	await run_history.save_run_start(user_id, run_id, thread_id, "article", {"topic": "rain"})
	checkpointed_thread_ids.append(thread_id)
	await save_checkpoints(checkpointer, thread_id)
	await run_history.save_run_finish(user_id, run_id, "completed", graph_output={"text": "!"})

	# Save a file with its bytes and its embedding
	file_library = PostgresFileLibrary(
		database, file_bucket, FakeFileEmbedder(), DEFAULT_SETTINGS.files
	)
	file_id = create_row_id()
	await file_library.save_file(user_id, file_id, IMAGE_BYTES, "image/png", run_id=run_id)
	await file_library.wait_for_embeddings()

	# Put bytes under the prefix of the user that no row refers to
	unreferenced_file_key = build_file_key(user_id, create_row_id())
	await file_bucket.put_file(unreferenced_file_key, IMAGE_BYTES, "image/png")

	return SavedUserData(thread_id, file_id, unreferenced_file_key)


# Return how many rows the user has in users and in every table with an owner_id column
async def count_user_rows(database: Database, user_id: UUID) -> dict[str, int]:
	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select table_name from information_schema.columns "
			"where table_schema = 'public' and column_name = 'owner_id' order by table_name"
		)
		owned_table_names = [column["table_name"] for column in await cursor.fetchall()]

		# Count the rows of each owned table, then the users row itself
		user_row_counts: dict[str, int] = {}
		for table_name in owned_table_names:
			cursor = await database_connection.execute(
				sql.SQL("select count(*) as row_count from {} where owner_id = %s").format(
					sql.Identifier(table_name)
				),
				(user_id,),
			)
			user_row_counts[table_name] = (await cursor.fetchone())["row_count"]
		cursor = await database_connection.execute(
			"select count(*) as row_count from users where id = %s", (user_id,)
		)
		user_row_counts["users"] = (await cursor.fetchone())["row_count"]

	return user_row_counts


# Return how many rows each checkpoint table holds for a thread
async def count_checkpoint_rows(database: Database, thread_id: UUID) -> dict[str, int]:
	checkpoint_row_counts: dict[str, int] = {}
	async with database.open_backend_transaction() as database_connection:
		for table_name in CHECKPOINT_TABLE_NAMES:
			cursor = await database_connection.execute(
				sql.SQL(
					"select count(*) as row_count from langgraph.{} where thread_id = %s"
				).format(sql.Identifier(table_name)),
				(str(thread_id),),
			)
			checkpoint_row_counts[table_name] = (await cursor.fetchone())["row_count"]
	return checkpoint_row_counts


# Return whether the bucket still holds the bytes of the file and the unreferenced bytes
async def read_kept_bytes(
	file_bucket: FileBucket, user_id: UUID, saved_user_data: SavedUserData
) -> tuple[bool, bool]:
	file_bytes = await file_bucket.get_file(build_file_key(user_id, saved_user_data.file_id))
	unreferenced_bytes = await file_bucket.get_file(saved_user_data.unreferenced_file_key)
	return file_bytes is not None, unreferenced_bytes is not None


class FailingUserDeleter(PostgresUserDeleter):
	"""Fail once the rows are gone, as a file bucket that does not answer would."""

	def __init__(
		self, database: Database, file_bucket: FileBucket, checkpointer: PostgresCheckpointer
	) -> None:
		super().__init__(database, file_bucket, checkpointer)
		self._database = database

		# Holds the rows the user had left when the deletion reached what is outside the tables
		self.user_row_counts: dict[str, int] = {}

	async def delete_outside_tables(self, user_id: UUID) -> None:
		self.user_row_counts = await count_user_rows(self._database, user_id)
		raise RuntimeError("the file bucket did not answer")


# ------------------------------------------------------------------
# Deleted users
# ------------------------------------------------------------------


async def test_deletes_every_row_checkpoint_and_file_of_the_user_and_nothing_of_another_user(
	database: Database,
	file_bucket: FileBucket,
	checkpointer: PostgresCheckpointer,
	checkpointed_thread_ids: list[UUID],
	owner_id: UUID,
	other_owner_id: UUID,
) -> None:
	saved_data = await save_user_data(
		database, file_bucket, checkpointer, checkpointed_thread_ids, owner_id
	)
	other_saved_data = await save_user_data(
		database, file_bucket, checkpointer, checkpointed_thread_ids, other_owner_id
	)
	other_user_row_counts = await count_user_rows(database, other_owner_id)
	other_checkpoint_row_counts = await count_checkpoint_rows(database, other_saved_data.thread_id)

	await PostgresUserDeleter(database, file_bucket, checkpointer).delete_user(
		owner_id, is_user_created_again=False
	)

	# Nothing of the user is left in the tables, the checkpoint tables or the bucket
	assert set((await count_user_rows(database, owner_id)).values()) == {0}
	assert set((await count_checkpoint_rows(database, saved_data.thread_id)).values()) == {0}
	assert await read_kept_bytes(file_bucket, owner_id, saved_data) == (False, False)

	# Everything of the other user is left, which held a row in every table the user had
	assert await count_user_rows(database, other_owner_id) == other_user_row_counts
	assert 0 not in other_user_row_counts.values()
	assert (
		await count_checkpoint_rows(database, other_saved_data.thread_id)
		== other_checkpoint_row_counts
	)
	assert other_checkpoint_row_counts["checkpoints"] > 0
	assert await read_kept_bytes(file_bucket, other_owner_id, other_saved_data) == (True, True)


async def test_creates_the_users_row_again_when_asked_and_deletes_every_row_it_owned(
	database: Database,
	file_bucket: FileBucket,
	checkpointer: PostgresCheckpointer,
	checkpointed_thread_ids: list[UUID],
	owner_id: UUID,
) -> None:
	saved_data = await save_user_data(
		database, file_bucket, checkpointer, checkpointed_thread_ids, owner_id
	)

	await PostgresUserDeleter(database, file_bucket, checkpointer).delete_user(
		owner_id, is_user_created_again=True
	)

	user_row_counts = await count_user_rows(database, owner_id)
	assert user_row_counts.pop("users") == 1
	assert set(user_row_counts.values()) == {0}
	assert set((await count_checkpoint_rows(database, saved_data.thread_id)).values()) == {0}
	assert await read_kept_bytes(file_bucket, owner_id, saved_data) == (False, False)


async def test_deleting_again_deletes_the_bytes_a_failed_deletion_left(
	database: Database,
	file_bucket: FileBucket,
	checkpointer: PostgresCheckpointer,
	checkpointed_thread_ids: list[UUID],
	owner_id: UUID,
) -> None:
	saved_data = await save_user_data(
		database, file_bucket, checkpointer, checkpointed_thread_ids, owner_id
	)
	failing_user_deleter = FailingUserDeleter(database, file_bucket, checkpointer)

	with pytest.raises(RuntimeError, match="did not answer"):
		await failing_user_deleter.delete_user(owner_id, is_user_created_again=False)
	kept_bytes_after_failure = await read_kept_bytes(file_bucket, owner_id, saved_data)

	await PostgresUserDeleter(database, file_bucket, checkpointer).delete_user(
		owner_id, is_user_created_again=False
	)

	# The failure left no row of the user, only bytes, which the second deletion found
	assert set(failing_user_deleter.user_row_counts.values()) == {0}
	assert kept_bytes_after_failure == (True, True)
	assert await read_kept_bytes(file_bucket, owner_id, saved_data) == (False, False)


async def test_deletes_a_user_who_saved_nothing(
	database: Database,
	file_bucket: FileBucket,
	checkpointer: PostgresCheckpointer,
	checkpointed_thread_ids: list[UUID],
	owner_id: UUID,
) -> None:
	await PostgresUserDeleter(database, file_bucket, checkpointer).delete_user(
		owner_id, is_user_created_again=False
	)

	assert set((await count_user_rows(database, owner_id)).values()) == {0}
