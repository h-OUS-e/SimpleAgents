"""Start runs of the diary review graph by its run trigger, after diary runs and on the timer."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from app.database.run_history import SavedRun
from app.database.tables.table_row import create_row_id
from app.server.run_triggers.run_trigger_checker import RunTriggerError
from app.server.runs.run import Run
from app.settings import Settings
from tests.automated.default_settings import DEFAULT_SETTINGS, replace_section_settings
from tests.automated.diary_graph import (
	DIARY_GRAPH_NAME,
	DiaryGraphInput,
	build_diary_graph_definition,
)
from tests.automated.diary_graph_adapter import (
	DiaryGraphAdapter,
	DiaryServerDependencies,
	read_diary,
)
from tests.automated.diary_review_graph import (
	DIARY_REVIEW_GRAPH_NAME,
	ReviewHold,
	build_diary_review_graph_definition,
)
from tests.automated.diary_review_graph_adapter import DiaryReviewGraphAdapter
from tests.automated.diary_review_run_trigger import (
	MIN_UNREVIEWED_ENTRY_COUNT,
	DiaryReviewRunTrigger,
)
from tests.automated.fake_diary import FakeDiary
from tests.automated.server_client import create_server_application

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)
DIARY_THREAD_ID = UUID(int=101)
ENTRY_TEXT = "Rain at night"

# Bounds how long a test waits for a triggered run, so a run that never starts fails the test
RUN_TIMEOUT_SECONDS = 5

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a server that runs the diary graph and the diary review graph with its run trigger
def create_diary_review_application(
	settings: Settings = DEFAULT_SETTINGS, review_hold: ReviewHold | None = None
) -> FastAPI:
	checkpointer = InMemorySaver()
	return create_server_application(
		[
			build_diary_graph_definition(checkpointer),
			build_diary_review_graph_definition(review_hold),
		],
		checkpointer,
		settings=settings,
		graph_adapters={
			DIARY_GRAPH_NAME: DiaryGraphAdapter(),
			DIARY_REVIEW_GRAPH_NAME: DiaryReviewGraphAdapter(),
		},
		server_dependencies_type=DiaryServerDependencies,
		run_triggers=[DiaryReviewRunTrigger()],
	)


# Run the server of the application for the length of the block, on the loop of the test
@asynccontextmanager
async def start_server(application: FastAPI) -> AsyncGenerator[None]:
	async with application.router.lifespan_context(application):
		yield


# Return the diary of an application whose server has started
def read_application_diary(application: FastAPI) -> FakeDiary:
	return read_diary(application.state.server_dependencies)


# Run the diary graph to its end on a new thread of the owner, which saves the entry and its summary
async def write_entry(
	application: FastAPI, owner_id: UUID = OWNER_ID, sharing_owner_id: UUID | None = None
) -> None:
	server_dependencies = application.state.server_dependencies
	graph_input = DiaryGraphInput(
		entry_text=ENTRY_TEXT,
		sharing_owner_id=None if sharing_owner_id is None else str(sharing_owner_id),
	)

	run = application.state.run_registry.start_run(
		create_row_id(),
		server_dependencies.graph_definitions[DIARY_GRAPH_NAME],
		server_dependencies.graph_adapters[DIARY_GRAPH_NAME],
		create_row_id(),
		graph_input.model_dump(),
		owner_id,
	)
	await run.wait_until_finished()


# Save unreviewed entries for the owner without a run, as earlier runs would have left them
async def save_unreviewed_entries(
	application: FastAPI, entry_count: int, owner_id: UUID = OWNER_ID
) -> None:
	for _ in range(entry_count):
		await read_application_diary(application).save_entry(owner_id, DIARY_THREAD_ID, ENTRY_TEXT)


# Return a future that resolves with the next run of the diary review graph to finish
def expect_finished_review(application: FastAPI) -> asyncio.Future[Run]:
	finished_review: asyncio.Future[Run] = asyncio.get_running_loop().create_future()

	# Resolve the future with the first diary review run that finishes after this call
	def resolve_finished_review(run: Run) -> None:
		if run.graph_name == DIARY_REVIEW_GRAPH_NAME and not finished_review.done():
			finished_review.set_result(run)

	application.state.run_registry.on_run_finished(resolve_finished_review)
	return finished_review


# Return the runs of every diary review thread of the owner, the newest first
async def list_review_runs(application: FastAPI, owner_id: UUID = OWNER_ID) -> list[SavedRun]:
	run_history = application.state.server_dependencies.run_history
	review_runs: list[SavedRun] = []
	for review_thread in await run_history.list_threads(owner_id, DIARY_REVIEW_GRAPH_NAME):
		review_runs.extend(await run_history.list_runs(owner_id, review_thread.thread_id) or [])
	return review_runs


# ------------------------------------------------------------------
# Checks after a run ends
# ------------------------------------------------------------------


async def test_a_run_starts_once_a_run_of_the_checked_graph_ends_with_a_run_due():
	application = create_diary_review_application()

	async with start_server(application):
		finished_review = expect_finished_review(application)
		await write_entry(application)
		await write_entry(application)
		await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)
		diary = read_application_diary(application)
		unreviewed_entries = await diary.list_unreviewed_entries(OWNER_ID)

	# The run started from an empty graph input, and its graph adapter loaded and marked the entries
	assert [review_run.run_status for review_run in review_runs] == ["completed"]
	assert review_runs[0].graph_input == {}
	assert review_runs[0].graph_output is not None
	assert len(review_runs[0].graph_output["reviewed_entry_ids"]) == MIN_UNREVIEWED_ENTRY_COUNT
	assert unreviewed_entries == []


async def test_no_run_starts_for_an_owner_without_a_run_due():
	application = create_diary_review_application()

	async with start_server(application):
		await write_entry(application)

		# Let another owner reach a run due, whose review ends after the check of the first owner
		finished_review = expect_finished_review(application)
		await write_entry(application, owner_id=OTHER_OWNER_ID)
		await write_entry(application, owner_id=OTHER_OWNER_ID)
		await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)
		other_review_runs = await list_review_runs(application, OTHER_OWNER_ID)

	assert review_runs == []
	assert len(other_review_runs) == 1


async def test_a_run_starts_after_a_run_of_the_checked_graph_that_did_not_complete():
	application = create_diary_review_application()

	async with start_server(application):
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)

		# Name a file share the diary graph adapter refuses, which fails the run before it saves
		finished_review = expect_finished_review(application)
		await write_entry(application, sharing_owner_id=OTHER_OWNER_ID)
		await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["completed"]


async def test_no_second_run_starts_while_one_is_in_progress_for_the_same_owner():
	review_hold = ReviewHold()
	application = create_diary_review_application(review_hold=review_hold)

	async with start_server(application):
		finished_review = expect_finished_review(application)
		await write_entry(application)
		await write_entry(application)
		await asyncio.wait_for(review_hold.reached.wait(), RUN_TIMEOUT_SECONDS)

		# Bring the owner past the condition again while the first review is held in progress
		await write_entry(application)
		await write_entry(application)
		review_hold.released.set()
		await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["completed"]


async def test_a_later_triggered_run_continues_the_thread_of_the_first():
	application = create_diary_review_application()

	async with start_server(application):
		for _ in range(2):
			finished_review = expect_finished_review(application)
			await write_entry(application)
			await write_entry(application)
			await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert len(review_runs) == 2
	assert review_runs[0].thread_id == review_runs[1].thread_id


# ------------------------------------------------------------------
# Timer
# ------------------------------------------------------------------


async def test_the_timer_starts_a_run_for_an_owner_with_a_run_due():
	settings = replace_section_settings("runs", run_trigger_timer_interval_seconds=0.01)
	application = create_diary_review_application(settings)

	async with start_server(application):
		# Save the entries without a diary run, so only the timer can find the run due
		finished_review = expect_finished_review(application)
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)
		await save_unreviewed_entries(application, 1, OTHER_OWNER_ID)
		await asyncio.wait_for(finished_review, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)
		other_review_runs = await list_review_runs(application, OTHER_OWNER_ID)

	assert [review_run.run_status for review_run in review_runs] == ["completed"]
	assert other_review_runs == []


# ------------------------------------------------------------------
# Refused run triggers
# ------------------------------------------------------------------


async def test_the_server_refuses_to_start_with_a_run_trigger_of_a_graph_it_cannot_run():
	checkpointer = InMemorySaver()
	application = create_server_application(
		[build_diary_graph_definition(checkpointer)],
		checkpointer,
		server_dependencies_type=DiaryServerDependencies,
		run_triggers=[DiaryReviewRunTrigger()],
	)

	with pytest.raises(RunTriggerError, match=DIARY_REVIEW_GRAPH_NAME):
		async with start_server(application):
			pass
