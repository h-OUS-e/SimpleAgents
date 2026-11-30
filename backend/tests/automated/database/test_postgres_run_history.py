"""Save, list and delete threads and runs in the local Postgres through the run history."""

from uuid import UUID

import pytest

from app.database.database import Database
from app.database.postgres_run_history import BACKEND_STOPPED_ERROR_MESSAGE, PostgresRunHistory
from app.database.run_history import RunHistoryError
from app.database.tables.table_row import create_row_id
from tests.automated.default_settings import DEFAULT_SETTINGS

GRAPH_NAME = "article"
GRAPH_INPUT = {"topic": "rain"}
GRAPH_OUTPUT = {"article_text": "# Rain"}


@pytest.fixture
def run_history(database: Database) -> PostgresRunHistory:
	return PostgresRunHistory(database, DEFAULT_SETTINGS.runs)


# Save the start of a run on a thread and return the id of the run
async def start_run(
	run_history: PostgresRunHistory, owner_id: UUID, thread_id: UUID, graph_name: str = GRAPH_NAME
) -> UUID:
	run_id = create_row_id()
	await run_history.save_run_start(owner_id, run_id, thread_id, graph_name, GRAPH_INPUT)
	return run_id


# ------------------------------------------------------------------
# Runs in progress
# ------------------------------------------------------------------


async def test_saves_a_run_from_its_start_to_its_finish(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	run_id = await start_run(run_history, owner_id, thread_id)

	started_runs = await run_history.list_runs(owner_id, thread_id)
	await run_history.save_run_finish(owner_id, run_id, "completed", graph_output=GRAPH_OUTPUT)
	finished_runs = await run_history.list_runs(owner_id, thread_id)

	assert started_runs is not None and finished_runs is not None
	assert started_runs[0].run_status == "in_progress"
	assert started_runs[0].graph_input == GRAPH_INPUT
	assert finished_runs[0].run_id == run_id
	assert finished_runs[0].run_status == "completed"
	assert finished_runs[0].graph_output == GRAPH_OUTPUT


async def test_refuses_a_run_on_the_thread_of_another_owner(
	run_history: PostgresRunHistory, owner_id: UUID, other_owner_id: UUID
) -> None:
	thread_id = create_row_id()
	await start_run(run_history, other_owner_id, thread_id)

	with pytest.raises(RunHistoryError, match="already in use"):
		await start_run(run_history, owner_id, thread_id)

	assert await run_history.list_threads(owner_id) == []


async def test_refuses_a_run_of_another_graph_on_a_thread(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	await start_run(run_history, owner_id, thread_id)

	with pytest.raises(RunHistoryError, match="belongs to the graph 'article'"):
		await start_run(run_history, owner_id, thread_id, graph_name="poem")


async def test_refuses_a_run_id_that_is_already_in_use(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	run_id = await start_run(run_history, owner_id, thread_id)

	with pytest.raises(RunHistoryError, match="run_id .* is already in use"):
		await run_history.save_run_start(owner_id, run_id, thread_id, GRAPH_NAME, GRAPH_INPUT)


async def test_fails_every_run_left_in_progress(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	finished_run_id = await start_run(run_history, owner_id, thread_id)
	await run_history.save_run_finish(owner_id, finished_run_id, "completed")
	await start_run(run_history, owner_id, thread_id)

	await run_history.fail_runs_in_progress()
	runs = await run_history.list_runs(owner_id, thread_id)

	assert runs is not None
	assert [run.run_status for run in runs] == ["failed", "completed"]
	assert runs[0].error_message == BACKEND_STOPPED_ERROR_MESSAGE


# ------------------------------------------------------------------
# Saved threads and runs
# ------------------------------------------------------------------


async def test_lists_threads_used_last_first_with_their_latest_run(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	other_thread_id = create_row_id()
	await start_run(run_history, owner_id, thread_id)
	await start_run(run_history, owner_id, other_thread_id)
	latest_run_id = await start_run(run_history, owner_id, thread_id)

	threads = await run_history.list_threads(owner_id)

	assert [thread.thread_id for thread in threads] == [thread_id, other_thread_id]
	assert threads[0].latest_run is not None
	assert threads[0].latest_run.run_id == latest_run_id


async def test_lists_only_the_threads_of_the_named_graph(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	article_thread_id = create_row_id()
	await start_run(run_history, owner_id, article_thread_id)
	await start_run(run_history, owner_id, create_row_id(), graph_name="poem")

	article_threads = await run_history.list_threads(owner_id, GRAPH_NAME)

	assert [thread.thread_id for thread in article_threads] == [article_thread_id]


async def test_another_owner_reads_none_of_the_threads_and_runs(
	run_history: PostgresRunHistory, owner_id: UUID, other_owner_id: UUID
) -> None:
	thread_id = create_row_id()
	await start_run(run_history, owner_id, thread_id)

	assert await run_history.list_threads(other_owner_id) == []
	assert await run_history.list_runs(other_owner_id, thread_id) is None
	assert await run_history.delete_thread(other_owner_id, thread_id) is False


async def test_deletes_a_thread_with_its_runs(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	run_id = await start_run(run_history, owner_id, thread_id)
	await run_history.save_run_finish(owner_id, run_id, "completed")

	was_deleted = await run_history.delete_thread(owner_id, thread_id)

	assert was_deleted is True
	assert await run_history.list_runs(owner_id, thread_id) is None
	assert await run_history.list_threads(owner_id) == []


async def test_refuses_to_delete_a_thread_with_a_run_in_progress(
	run_history: PostgresRunHistory, owner_id: UUID
) -> None:
	thread_id = create_row_id()
	await start_run(run_history, owner_id, thread_id)

	with pytest.raises(RunHistoryError, match="still in progress"):
		await run_history.delete_thread(owner_id, thread_id)
