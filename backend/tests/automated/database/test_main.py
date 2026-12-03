"""Start the server on the local Postgres with fake models, and start it again as a restart."""

import asyncio
import time
from functools import partial
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.database.database import Database
from app.database.file_bucket import FileBucket
from app.database.postgres_run_history import BACKEND_STOPPED_ERROR_MESSAGE, PostgresRunHistory
from app.database.tables.table_row import create_row_id
from app.database.tables.users import get_user
from app.graphs.graph_definition import GraphDefinition
from app.main import create_app
from app.server.open_server_dependencies import open_server_dependencies
from app.server.sign_in.authenticator import LocalUserAuthenticator
from app.server.sign_in.sign_in_settings import SignInSettings
from app.settings import Settings
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	build_fake_article_graph_definition,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.database.conftest import LOCAL_DATABASE_URL, create_test_file_bucket
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_file_embedder import FakeFileEmbedder

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Skip every test here when the file bucket is not running, since the server opens it on start
@pytest.fixture(autouse=True)
def running_file_bucket(file_bucket: FileBucket) -> None:
	return None


# Build the article graph on fake models, whichever graph name the server asks for
def build_graph_definition(
	graph_name: str, settings: Settings, checkpointer: BaseCheckpointSaver | None
) -> GraphDefinition:
	return build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), checkpointer, settings=settings
	)


# Create a client of a server on the local Postgres, where every request acts for the given owner
def create_postgres_client(owner_id: UUID) -> TestClient:
	application = create_app(
		DEFAULT_SETTINGS,
		partial(
			open_server_dependencies,
			database_creator=lambda database_settings: Database(
				LOCAL_DATABASE_URL, database_settings
			),
			file_bucket_creator=lambda file_settings: create_test_file_bucket(),
			file_embedder_creator=lambda file_settings: FakeFileEmbedder(),
			sign_in_settings_reader=lambda: SignInSettings(is_sign_in_required=False),
			authenticator_creator=lambda database, settings: LocalUserAuthenticator(owner_id),
			graph_definition_builder=build_graph_definition,
		),
	)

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
	await PostgresRunHistory(database, DEFAULT_SETTINGS.runs).save_run_start(
		owner_id, create_row_id(), thread_id, "article", {"topic": "rain"}
	)

	with create_postgres_client(owner_id) as client:
		runs = client.get(f"/threads/{thread_id}/runs").json()

	assert runs[0]["run_status"] == "failed"
	assert runs[0]["error_message"] == BACKEND_STOPPED_ERROR_MESSAGE


async def test_deleting_the_local_user_deletes_what_it_saved_and_keeps_the_server_working(
	database: Database, file_bucket: FileBucket, owner_id: UUID, thread_id: UUID
) -> None:
	file_id = create_row_id()

	with create_postgres_client(owner_id) as client:
		complete_run(client, thread_id)
		upload_response = client.put(
			f"/files/{file_id}", content=b"rain", headers={"content-type": "image/png"}
		)
		delete_response = client.delete("/users/me")
		threads = client.get("/threads").json()
		files = client.get("/files").json()

		# Read the checkpoints and the users row the deletion left
		async with database.open_backend_transaction() as database_connection:
			cursor = await database_connection.execute(
				"select count(*) as checkpoint_count from langgraph.checkpoints "
				"where thread_id = %s",
				(str(thread_id),),
			)
			checkpoints = await cursor.fetchone()
			user = await get_user(database_connection, owner_id)

		# Run again on the same thread id, which the local user created again can own
		run_finish_after_deletion = complete_run(client, thread_id)

	assert upload_response.status_code == 200
	assert delete_response.status_code == 204
	assert threads == []
	assert files == []
	assert checkpoints == {"checkpoint_count": 0}
	assert await file_bucket.get_file(f"{owner_id}/{file_id}") is None
	assert user is not None
	assert run_finish_after_deletion["data"]["run_status"] == "completed"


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


async def test_an_uploaded_file_loads_through_its_file_link(
	database: Database, owner_id: UUID
) -> None:
	file_id = create_row_id()
	file_bytes = b"\x89PNG not a real image"

	with create_postgres_client(owner_id) as client:
		upload_response = client.put(
			f"/files/{file_id}", content=file_bytes, headers={"content-type": "image/png"}
		)
		file_link = client.get(f"/files/{file_id}/link").json()["file_link"]
		link_response = httpx.get(file_link)
		delete_response = client.delete(f"/files/{file_id}")
		deleted_link_response = httpx.get(file_link)

	assert upload_response.status_code == 200
	assert link_response.content == file_bytes
	assert link_response.headers["content-type"] == "image/png"
	assert delete_response.status_code == 204
	assert deleted_link_response.status_code == 404


async def test_an_uploaded_image_is_embedded_in_the_background_and_found_as_similar(
	database: Database, owner_id: UUID
) -> None:
	file_id = create_row_id()
	similar_file_id = create_row_id()

	with create_postgres_client(owner_id) as client:
		for uploaded_file_id in (file_id, similar_file_id):
			client.put(
				f"/files/{uploaded_file_id}",
				content=b"\x89PNG not a real image",
				headers={"content-type": "image/png"},
			)

		# Ask again until the background embedding of both images has been saved
		wait_deadline = time.monotonic() + 5
		similar_response = client.get(f"/files/{file_id}/similar")
		while not similar_response.json() and time.monotonic() < wait_deadline:
			time.sleep(0.05)
			similar_response = client.get(f"/files/{file_id}/similar")

		for uploaded_file_id in (file_id, similar_file_id):
			client.delete(f"/files/{uploaded_file_id}")

	similar_files = similar_response.json()
	assert similar_response.status_code == 200
	assert [similar_file["saved_file"]["file_id"] for similar_file in similar_files] == [
		str(similar_file_id)
	]
	assert similar_files[0]["similarity"] > 0.99
