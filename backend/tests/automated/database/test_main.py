"""Start the server on the local Postgres with fake models, and start it again as a restart."""

import asyncio
from functools import partial
from uuid import UUID

from fastapi.testclient import TestClient
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.api.routes import read_owner_id
from app.database.database import Database
from app.database.run_history import BACKEND_STOPPED_ERROR_MESSAGE, PostgresRunHistory
from app.database.table_row import create_row_id
from app.graphs.graph_definition import GraphDefinition
from app.main import create_app, open_server_dependencies
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	build_fake_article_graph_definition,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.database.conftest import LOCAL_DATABASE_URL

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Build the article graph on fake models, whichever graph name the server asks for
def build_graph_definition(graph_name: str, checkpointer: BaseCheckpointSaver) -> GraphDefinition:
	return build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), checkpointer
	)


# Create a client of a server on the local Postgres, where every request acts for the given owner
def create_postgres_client(owner_id: UUID) -> TestClient:
	application = create_app(
		partial(
			open_server_dependencies,
			database_creator=lambda: Database(LOCAL_DATABASE_URL),
			graph_definition_builder=build_graph_definition,
		)
	)
	application.dependency_overrides[read_owner_id] = lambda: owner_id

	# Run the server on a selector event loop, which psycopg requires on Windows
	return TestClient(application, backend_options={"loop_factory": asyncio.SelectorEventLoop})


# Run the article graph to its end on a thread and return the last server event
def complete_run(client: TestClient, thread_id: UUID) -> dict:
	with client.websocket_connect("/connection") as websocket:
		create_run(websocket, run_id=str(create_row_id()), thread_id=str(thread_id))
		return receive_run_events(websocket)[-1]


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


async def test_a_thread_and_its_runs_outlive_the_server(
	database: Database, owner_id: UUID, thread_id: UUID
) -> None:
	with create_postgres_client(owner_id) as client:
		first_run_finish = complete_run(client, thread_id)

	# Start a second server on the same database and continue the thread on it
	with create_postgres_client(owner_id) as restarted_client:
		threads = restarted_client.get("/threads").json()
		second_run_finish = complete_run(restarted_client, thread_id)
		runs = restarted_client.get(f"/threads/{thread_id}/runs").json()

	assert first_run_finish["data"]["run_status"] == "completed"
	assert [thread["thread_id"] for thread in threads] == [str(thread_id)]
	assert threads[0]["latest_run"]["run_status"] == "completed"
	assert threads[0]["latest_run"]["graph_output"]["outline"] == ARTICLE_OUTLINE
	assert second_run_finish["data"]["run_status"] == "completed"
	assert [run["run_status"] for run in runs] == ["completed", "completed"]


async def test_a_run_left_in_progress_is_failed_when_the_server_starts(
	database: Database, owner_id: UUID, thread_id: UUID
) -> None:
	await PostgresRunHistory(database).save_run_start(
		owner_id, create_row_id(), thread_id, "article", {"topic": "rain"}
	)

	with create_postgres_client(owner_id) as client:
		runs = client.get(f"/threads/{thread_id}/runs").json()

	assert runs[0]["run_status"] == "failed"
	assert runs[0]["error_message"] == BACKEND_STOPPED_ERROR_MESSAGE


async def test_deleting_a_thread_deletes_its_checkpoints(
	database: Database, owner_id: UUID, thread_id: UUID
) -> None:
	with create_postgres_client(owner_id) as client:
		complete_run(client, thread_id)
		delete_response = client.delete(f"/threads/{thread_id}")
		threads = client.get("/threads").json()

	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select count(*) as checkpoint_count from langgraph.checkpoints where thread_id = %s",
			(str(thread_id),),
		)
		checkpoints = await cursor.fetchone()

	assert delete_response.status_code == 204
	assert threads == []
	assert checkpoints == {"checkpoint_count": 0}
