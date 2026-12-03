"""Cancel and refuse the runs of one owner in the run registry, with runs held in progress."""

import asyncio
from uuid import UUID

import pytest
from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from app.database.tables.table_row import create_row_id
from app.server.runs.run import Run
from app.server.runs.run_registry import OwnerRunsRefusedError, RunRegistry
from tests.automated.diary_graph_adapter import DiaryServerDependencies
from tests.automated.diary_review_graph import (
	DIARY_REVIEW_GRAPH_NAME,
	ReviewHold,
	build_diary_review_graph_definition,
)
from tests.automated.diary_review_graph_adapter import DiaryReviewGraphAdapter
from tests.automated.server_client import create_server_application, start_server

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)

# Bounds how long a test waits for a run to reach the hold, so a run that never does fails it
RUN_TIMEOUT_SECONDS = 5

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a server that runs the diary review graph, whose runs stay in progress until released
def create_held_review_application(review_hold: ReviewHold) -> FastAPI:
	return create_server_application(
		[build_diary_review_graph_definition(review_hold)],
		InMemorySaver(),
		graph_adapters={DIARY_REVIEW_GRAPH_NAME: DiaryReviewGraphAdapter()},
		server_dependencies_type=DiaryServerDependencies,
	)


# Start a run of the diary review graph for the owner on a new thread
def start_review(application: FastAPI, owner_id: UUID) -> Run:
	server_dependencies = application.state.server_dependencies
	return application.state.run_registry.start_run(
		create_row_id(),
		server_dependencies.graph_definitions[DIARY_REVIEW_GRAPH_NAME],
		server_dependencies.graph_adapters[DIARY_REVIEW_GRAPH_NAME],
		create_row_id(),
		{},
		owner_id,
	)


# Return the status the run history saved for a run of the owner
async def read_run_status(application: FastAPI, owner_id: UUID, run: Run) -> str:
	run_history = application.state.server_dependencies.run_history
	for saved_thread in await run_history.list_threads(owner_id):
		for saved_run in await run_history.list_runs(owner_id, saved_thread.thread_id) or []:
			if saved_run.run_id == run.run_id:
				return saved_run.run_status
	raise AssertionError(f"the run history holds no run '{run.run_id}'")


# ------------------------------------------------------------------
# Refused owners
# ------------------------------------------------------------------


async def test_refusing_an_owner_cancels_their_runs_and_leaves_those_of_another_owner():
	review_hold = ReviewHold()
	application = create_held_review_application(review_hold)

	async with start_server(application):
		run_registry: RunRegistry = application.state.run_registry

		# Start one review per owner, each held in progress once the run history saved its start
		owner_run = start_review(application, OWNER_ID)
		await asyncio.wait_for(review_hold.reached.wait(), RUN_TIMEOUT_SECONDS)
		review_hold.reached.clear()
		other_run = start_review(application, OTHER_OWNER_ID)
		await asyncio.wait_for(review_hold.reached.wait(), RUN_TIMEOUT_SECONDS)

		async with run_registry.refuse_owner_runs(OWNER_ID):
			is_owner_run_finished = owner_run.is_finished
			is_other_run_finished = other_run.is_finished

		review_hold.released.set()
		await other_run.wait_until_finished()

		owner_run_status = await read_run_status(application, OWNER_ID, owner_run)
		other_run_status = await read_run_status(application, OTHER_OWNER_ID, other_run)

	assert is_owner_run_finished
	assert not is_other_run_finished
	assert owner_run_status == "cancelled"
	assert other_run_status == "completed"


async def test_a_refused_owner_starts_no_run_until_the_refusal_ends():
	review_hold = ReviewHold()
	review_hold.released.set()
	application = create_held_review_application(review_hold)

	async with start_server(application):
		run_registry: RunRegistry = application.state.run_registry

		async with run_registry.refuse_owner_runs(OWNER_ID):
			with pytest.raises(OwnerRunsRefusedError):
				start_review(application, OWNER_ID)
			other_run = start_review(application, OTHER_OWNER_ID)

		owner_run = start_review(application, OWNER_ID)
		await owner_run.wait_until_finished()
		await other_run.wait_until_finished()

		owner_run_status = await read_run_status(application, OWNER_ID, owner_run)

	assert owner_run_status == "completed"


async def test_an_owner_cannot_be_refused_twice_at_once():
	application = create_held_review_application(ReviewHold())

	async with start_server(application):
		run_registry: RunRegistry = application.state.run_registry

		async with run_registry.refuse_owner_runs(OWNER_ID):
			with pytest.raises(OwnerRunsRefusedError, match="already refused"):
				async with run_registry.refuse_owner_runs(OWNER_ID):
					pass
