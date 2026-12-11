"""Start runs of the diary review graph by its run trigger, at diary runs and on the timer."""

import asyncio
from collections.abc import Sequence
from typing import cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from app.database.run_history import SavedRun
from app.database.tables.table_row import create_row_id
from app.server.run_triggers.run_trigger import RunTrigger, RunTriggerCheckMoment
from app.server.run_triggers.run_trigger_checker import RunTriggerError
from app.server.runs.run import Run
from app.server.server_dependencies import ServerDependencies
from app.settings import Settings
from tests.automated.default_settings import DEFAULT_SETTINGS, replace_section_settings
from tests.automated.diary_graph import (
	DIARY_GRAPH_NAME,
	DiaryGraphInput,
	SummaryHold,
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
from tests.automated.server_client import create_server_application, start_server

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)
DIARY_THREAD_ID = UUID(int=101)
ENTRY_TEXT = "Rain at night"

# Bounds how long a test waits for a triggered run, so a run that never starts fails the test
RUN_TIMEOUT_SECONDS = 5

# Gives a check that should start no run the time to start one, before a test looks for it
CHECK_WAIT_SECONDS = 0.05

# ------------------------------------------------------------------
# Run triggers
# ------------------------------------------------------------------


class GraphInputDiaryReviewRunTrigger(DiaryReviewRunTrigger):
	"""Start a review once a diary run has adapted its graph input, which saved its entry."""

	checked_when = "graph_input_adapted"


class UnknownMomentDiaryReviewRunTrigger(DiaryReviewRunTrigger):
	"""Name a moment of a run that the server never checks."""

	checked_when = cast(RunTriggerCheckMoment, "run_started")


class TwoTickDiaryReviewRunTrigger(DiaryReviewRunTrigger):
	"""List the owners with a run due on the first two timer ticks, then keep the timer waiting."""

	def __init__(self) -> None:
		self._tick_count = 0
		# Is set once the second tick has listed the owners, so the test knows it came
		self.second_tick_listed = asyncio.Event()

	async def list_due_owner_ids(self, *, server_dependencies: ServerDependencies) -> list[UUID]:
		# Keep the timer waiting from the third tick on, so no later tick starts a run
		self._tick_count += 1
		if self._tick_count > 2:
			await asyncio.Event().wait()

		due_owner_ids = await super().list_due_owner_ids(server_dependencies=server_dependencies)
		if self._tick_count == 2:
			self.second_tick_listed.set()
		return due_owner_ids


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def create_diary_review_application(
	settings: Settings = DEFAULT_SETTINGS,
	review_hold: ReviewHold | None = None,
	summary_hold: SummaryHold | None = None,
	run_triggers: Sequence[RunTrigger] | None = None,
) -> FastAPI:
	"""Create a server that runs the diary graph and the diary review graph with its run trigger.

	Args:
		settings: The settings of the server. Those of `config.toml` when omitted.
		review_hold: Keeps every review in progress until the test releases it.
		summary_hold: Keeps every diary run in progress until the test releases it.
		run_triggers: The run triggers of the server. `DiaryReviewRunTrigger` when omitted.

	Returns:
		The application, whose server starts when its lifespan is entered.
	"""
	checkpointer = InMemorySaver()
	return create_server_application(
		[
			build_diary_graph_definition(checkpointer, summary_hold),
			build_diary_review_graph_definition(review_hold),
		],
		checkpointer,
		settings=settings,
		graph_adapters={
			DIARY_GRAPH_NAME: DiaryGraphAdapter(),
			DIARY_REVIEW_GRAPH_NAME: DiaryReviewGraphAdapter(),
		},
		server_dependencies_type=DiaryServerDependencies,
		run_triggers=[DiaryReviewRunTrigger()] if run_triggers is None else run_triggers,
	)


# Return the diary of an application whose server has started
def read_application_diary(application: FastAPI) -> FakeDiary:
	return read_diary(application.state.server_dependencies)


# Start a run of the diary graph on a new thread of the owner, which saves the entry
def start_diary_run(
	application: FastAPI, owner_id: UUID = OWNER_ID, sharing_owner_id: UUID | None = None
) -> Run:
	server_dependencies = application.state.server_dependencies
	graph_input = DiaryGraphInput(
		entry_text=ENTRY_TEXT,
		sharing_owner_id=None if sharing_owner_id is None else str(sharing_owner_id),
	)

	return application.state.run_registry.start_run(
		create_row_id(),
		server_dependencies.graph_definitions[DIARY_GRAPH_NAME],
		server_dependencies.graph_adapters[DIARY_GRAPH_NAME],
		create_row_id(),
		graph_input.model_dump(),
		owner_id,
	)


# Run the diary graph to its end on a new thread of the owner, which saves the entry and its summary
async def write_entry(
	application: FastAPI, owner_id: UUID = OWNER_ID, sharing_owner_id: UUID | None = None
) -> None:
	await start_diary_run(application, owner_id, sharing_owner_id).wait_until_finished()


# Save unreviewed entries for the owner without a run, as earlier runs would have left them
async def save_unreviewed_entries(
	application: FastAPI, entry_count: int, owner_id: UUID = OWNER_ID
) -> None:
	for _ in range(entry_count):
		await read_application_diary(application).save_entry(owner_id, DIARY_THREAD_ID, ENTRY_TEXT)


# Return a future that resolves once this many runs of the diary review graph have finished
def expect_finished_reviews(application: FastAPI, review_count: int = 1) -> asyncio.Future[None]:
	finished_reviews: asyncio.Future[None] = asyncio.get_running_loop().create_future()
	finished_review_runs: list[Run] = []

	# Count each diary review run that finishes after this call, and resolve the future at the last
	def count_finished_review(run: Run) -> None:
		if run.graph_name != DIARY_REVIEW_GRAPH_NAME or finished_reviews.done():
			return
		finished_review_runs.append(run)
		if len(finished_review_runs) == review_count:
			finished_reviews.set_result(None)

	application.state.run_registry.on_run_finished(count_finished_review)
	return finished_reviews


# Bring the owner to a run due and wait until the review it starts has reached the hold
async def start_held_review(application: FastAPI, review_hold: ReviewHold) -> None:
	await write_entry(application)
	await write_entry(application)
	await asyncio.wait_for(review_hold.reached.wait(), RUN_TIMEOUT_SECONDS)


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
		finished_reviews = expect_finished_reviews(application)
		await write_entry(application)
		await write_entry(application)
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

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
		finished_reviews = expect_finished_reviews(application)
		await write_entry(application, owner_id=OTHER_OWNER_ID)
		await write_entry(application, owner_id=OTHER_OWNER_ID)
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)
		other_review_runs = await list_review_runs(application, OTHER_OWNER_ID)

	assert review_runs == []
	assert len(other_review_runs) == 1


async def test_a_run_starts_after_a_run_of_the_checked_graph_that_did_not_complete():
	application = create_diary_review_application()

	async with start_server(application):
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)

		# Name a file share the diary graph adapter refuses, which fails the run before it saves
		finished_reviews = expect_finished_reviews(application)
		await write_entry(application, sharing_owner_id=OTHER_OWNER_ID)
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["completed"]


async def test_no_run_starts_before_the_checked_run_ends_for_a_run_trigger_that_waits_for_its_end():
	summary_hold = SummaryHold()
	application = create_diary_review_application(summary_hold=summary_hold)

	async with start_server(application):
		# Leave the owner one entry short of a run due, which the graph adapter of the run saves
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT - 1)
		finished_reviews = expect_finished_reviews(application)
		start_diary_run(application)
		await asyncio.wait_for(summary_hold.reached.wait(), RUN_TIMEOUT_SECONDS)

		# Look for a review while the diary run is held in progress with a run due
		await asyncio.sleep(CHECK_WAIT_SECONDS)
		review_runs_during_diary_run = await list_review_runs(application)

		summary_hold.released.set()
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)
		review_runs = await list_review_runs(application)

	assert review_runs_during_diary_run == []
	assert [review_run.run_status for review_run in review_runs] == ["completed"]


async def test_a_later_triggered_run_continues_the_thread_of_the_first():
	application = create_diary_review_application()

	async with start_server(application):
		for _ in range(2):
			finished_reviews = expect_finished_reviews(application)
			await write_entry(application)
			await write_entry(application)
			await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert len(review_runs) == 2
	assert review_runs[0].thread_id == review_runs[1].thread_id


# ------------------------------------------------------------------
# Checks once a graph input is adapted
# ------------------------------------------------------------------


async def test_a_run_starts_while_the_run_that_adapted_its_graph_input_is_still_in_progress():
	summary_hold = SummaryHold()
	application = create_diary_review_application(
		summary_hold=summary_hold, run_triggers=[GraphInputDiaryReviewRunTrigger()]
	)

	async with start_server(application):
		# Leave the owner one entry short of a run due, which the graph adapter of the run saves
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT - 1)
		finished_reviews = expect_finished_reviews(application)
		diary_run = start_diary_run(application)

		# Wait for the review to end while the diary run is held in progress
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)
		is_diary_run_finished = diary_run.is_finished
		review_runs = await list_review_runs(application)

		summary_hold.released.set()
		await diary_run.wait_until_finished()

	# The review read the entry that the diary run saved while it adapted its graph input
	assert not is_diary_run_finished
	assert [review_run.run_status for review_run in review_runs] == ["completed"]
	assert review_runs[0].graph_output is not None
	assert len(review_runs[0].graph_output["reviewed_entry_ids"]) == MIN_UNREVIEWED_ENTRY_COUNT


async def test_no_run_starts_when_a_run_ends_for_a_run_trigger_that_waits_for_the_graph_input():
	application = create_diary_review_application(run_triggers=[GraphInputDiaryReviewRunTrigger()])

	async with start_server(application):
		# Leave the owner two entries short, so only the summary saved at the end makes a run due
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT - 2)
		await write_entry(application)

		await asyncio.sleep(CHECK_WAIT_SECONDS)
		review_runs = await list_review_runs(application)
		diary = read_application_diary(application)
		unreviewed_entries = await diary.list_unreviewed_entries(OWNER_ID)

	assert len(unreviewed_entries) == MIN_UNREVIEWED_ENTRY_COUNT
	assert review_runs == []


async def test_no_run_starts_when_the_checked_run_fails_to_adapt_its_graph_input():
	application = create_diary_review_application(run_triggers=[GraphInputDiaryReviewRunTrigger()])

	async with start_server(application):
		# Leave a run due, so any check of the run trigger would start a run
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)

		# Name a file share the diary graph adapter refuses, which fails the run before it saves
		await write_entry(application, sharing_owner_id=OTHER_OWNER_ID)

		await asyncio.sleep(CHECK_WAIT_SECONDS)
		review_runs = await list_review_runs(application)

	assert review_runs == []


# ------------------------------------------------------------------
# Checks after a triggered run ends
# ------------------------------------------------------------------


async def test_no_second_run_starts_while_one_is_in_progress_for_the_same_owner():
	review_hold = ReviewHold()
	application = create_diary_review_application(review_hold=review_hold)

	async with start_server(application):
		await start_held_review(application, review_hold)

		# Bring the owner past the condition again while the first review is held in progress
		await write_entry(application)
		await write_entry(application)
		await asyncio.sleep(CHECK_WAIT_SECONDS)
		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["in_progress"]


async def test_a_run_that_falls_due_during_a_triggered_run_starts_once_that_run_finishes():
	review_hold = ReviewHold()
	application = create_diary_review_application(review_hold=review_hold)

	async with start_server(application):
		finished_reviews = expect_finished_reviews(application, review_count=2)
		await start_held_review(application, review_hold)

		# Bring the owner past the condition again while the first review is held in progress
		await write_entry(application)
		await write_entry(application)
		review_hold.released.set()
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)
		diary = read_application_diary(application)
		unreviewed_entries = await diary.list_unreviewed_entries(OWNER_ID)

	# Each review covered only the entries of its own run due, so the second started after the first
	assert [review_run.run_status for review_run in review_runs] == ["completed", "completed"]
	for review_run in review_runs:
		assert review_run.graph_output is not None
		assert len(review_run.graph_output["reviewed_entry_ids"]) == MIN_UNREVIEWED_ENTRY_COUNT
	assert unreviewed_entries == []


async def test_a_check_the_timer_skipped_during_a_triggered_run_is_made_once_that_run_finishes():
	review_hold = ReviewHold()
	run_trigger = TwoTickDiaryReviewRunTrigger()
	settings = replace_section_settings("runs", run_trigger_timer_interval_seconds=0.01)
	application = create_diary_review_application(settings, review_hold, run_triggers=[run_trigger])

	async with start_server(application):
		# Let the first tick start a review, and the second tick find that review in progress
		finished_reviews = expect_finished_reviews(application, review_count=2)
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)
		await asyncio.wait_for(review_hold.reached.wait(), RUN_TIMEOUT_SECONDS)
		await asyncio.wait_for(run_trigger.second_tick_listed.wait(), RUN_TIMEOUT_SECONDS)

		# Bring the owner past the condition again without a diary run, which no later tick lists
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)
		review_hold.released.set()
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["completed", "completed"]


async def test_no_run_starts_after_a_triggered_run_that_left_its_run_due_and_skipped_no_check():
	review_hold = ReviewHold()
	application = create_diary_review_application(review_hold=review_hold)

	async with start_server(application):
		finished_reviews = expect_finished_reviews(application)
		await start_held_review(application, review_hold)

		# Cancel the review, which leaves its entries unreviewed and so its run still due
		(held_review_run,) = await list_review_runs(application)
		review_run = application.state.run_registry.get_run(held_review_run.run_id)
		assert review_run is not None
		review_run.cancel()
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

		await asyncio.sleep(CHECK_WAIT_SECONDS)
		review_runs = await list_review_runs(application)

	assert [review_run.run_status for review_run in review_runs] == ["cancelled"]


# ------------------------------------------------------------------
# Timer
# ------------------------------------------------------------------


async def test_the_timer_starts_a_run_for_an_owner_with_a_run_due():
	settings = replace_section_settings("runs", run_trigger_timer_interval_seconds=0.01)
	application = create_diary_review_application(settings)

	async with start_server(application):
		# Save the entries without a diary run, so only the timer can find the run due
		finished_reviews = expect_finished_reviews(application)
		await save_unreviewed_entries(application, MIN_UNREVIEWED_ENTRY_COUNT)
		await save_unreviewed_entries(application, 1, OTHER_OWNER_ID)
		await asyncio.wait_for(finished_reviews, RUN_TIMEOUT_SECONDS)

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


async def test_the_server_refuses_to_start_with_a_run_trigger_checked_at_an_unknown_moment():
	application = create_diary_review_application(
		run_triggers=[UnknownMomentDiaryReviewRunTrigger()]
	)

	with pytest.raises(RunTriggerError, match="UnknownMomentDiaryReviewRunTrigger.*run_started"):
		async with start_server(application):
			pass
