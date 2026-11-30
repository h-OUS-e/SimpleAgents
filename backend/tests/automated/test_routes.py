"""Read and delete saved threads and runs through the HTTP routes, after article graph runs."""

import asyncio
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.server.routes import read_owner_id
from app.server.sign_in.authenticator import LOCAL_USER_ID
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	RUN_ID,
	SECOND_RUN_ID,
	SECOND_THREAD_ID,
	SECTION_TEXT,
	THREAD_ID,
	UNKNOWN_RUN_ID,
	create_client,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.fake_authenticator import (
	FakeAuthenticator,
	authenticate_connection,
	build_authorization_header,
)
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_run_history import FakeRunHistory

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)

# Names the access token of each of the two users a server with sign-in knows
ACCESS_TOKEN = "access-token-of-the-owner"
OTHER_ACCESS_TOKEN = "access-token-of-the-other-owner"

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Run the article graph to its end on a thread, over a connection of its own
def complete_run(
	client: TestClient, run_id: str = RUN_ID, thread_id: str = THREAD_ID, topic: str = "rain"
) -> None:
	with client.websocket_connect("/connection") as websocket:
		create_run(websocket, run_id=run_id, thread_id=thread_id, topic=topic)
		receive_run_events(websocket)


# Create a client of a server that requires sign-in and knows two users by their access tokens
def create_signed_in_client(planner_model: FakeChatModel | None = None) -> TestClient:
	authenticator = FakeAuthenticator({ACCESS_TOKEN: OWNER_ID, OTHER_ACCESS_TOKEN: OTHER_OWNER_ID})
	return create_client(
		planner_model or create_planner_model(),
		create_writer_model(),
		authenticator=authenticator,
	)


@pytest.fixture
def client() -> TestClient:
	return create_client(create_planner_model(), create_writer_model())


# ------------------------------------------------------------------
# Saved runs
# ------------------------------------------------------------------


def test_a_completed_run_is_saved_with_its_graph_input_and_graph_output(client: TestClient):
	with client:
		complete_run(client)
		runs = client.get(f"/threads/{THREAD_ID}/runs").json()

	assert len(runs) == 1
	assert runs[0]["run_id"] == RUN_ID
	assert runs[0]["thread_id"] == THREAD_ID
	assert runs[0]["run_status"] == "completed"
	assert runs[0]["graph_input"] == {"topic": "rain"}
	assert runs[0]["graph_output"]["outline"] == ARTICLE_OUTLINE
	assert runs[0]["graph_output"]["section_texts"] == [SECTION_TEXT, SECTION_TEXT]
	assert runs[0]["error_message"] is None


def test_a_cancelled_run_is_saved_as_cancelled():
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	with create_client(planner_model, create_writer_model()) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			while websocket.receive_json()["type"] != "field-start":
				pass
			websocket.send_json({"type": "run-cancel", "run_id": RUN_ID})
			receive_run_events(websocket)
		runs = client.get(f"/threads/{THREAD_ID}/runs").json()

	assert runs[0]["run_status"] == "cancelled"
	assert runs[0]["graph_output"] is None


def test_a_failed_run_is_saved_with_its_error_message():
	planner_model = FakeChatModel(structured_output_text='{"title": "Rain", "sections": [}')

	with create_client(planner_model, create_writer_model()) as client:
		complete_run(client)
		runs = client.get(f"/threads/{THREAD_ID}/runs").json()

	assert runs[0]["run_status"] == "failed"
	assert "FieldParserError" in runs[0]["error_message"]


def test_a_run_still_in_progress_when_the_server_stops_is_saved_as_cancelled():
	planner_model = create_planner_model(piece_delay_seconds=0.05)
	run_history = FakeRunHistory()

	with create_client(planner_model, create_writer_model(), run_history=run_history) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			while websocket.receive_json()["type"] != "field-start":
				pass

	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].run_status == "cancelled"


def test_a_run_on_the_thread_of_another_user_ends_with_an_error():
	run_history = FakeRunHistory()
	asyncio.run(
		run_history.save_run_start(
			OTHER_OWNER_ID, UUID(UNKNOWN_RUN_ID), UUID(THREAD_ID), "article", {"topic": "snow"}
		)
	)
	planner_model = create_planner_model()

	with create_client(planner_model, create_writer_model(), run_history=run_history) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The run ends before any model is called, and nothing is saved for the local user
	assert server_events[-1]["type"] == "run-error"
	assert "already in use" in server_events[-1]["data"]["error_message"]
	assert planner_model.received_messages == []
	assert asyncio.run(run_history.list_threads(LOCAL_USER_ID)) == []


# ------------------------------------------------------------------
# Threads
# ------------------------------------------------------------------


def test_lists_threads_used_last_first_with_their_latest_run(client: TestClient):
	with client:
		complete_run(client, RUN_ID, THREAD_ID, topic="rain")
		complete_run(client, SECOND_RUN_ID, SECOND_THREAD_ID, topic="snow")
		complete_run(client, UNKNOWN_RUN_ID, THREAD_ID, topic="hail")
		threads = client.get("/threads").json()

	assert [thread["thread_id"] for thread in threads] == [THREAD_ID, SECOND_THREAD_ID]
	assert threads[0]["graph_name"] == "article"
	assert threads[0]["latest_run"]["run_id"] == UNKNOWN_RUN_ID
	assert threads[0]["latest_run"]["graph_input"] == {"topic": "hail"}
	assert threads[1]["latest_run"]["graph_input"] == {"topic": "snow"}


def test_lists_the_runs_of_a_thread_newest_first(client: TestClient):
	with client:
		complete_run(client, RUN_ID)
		complete_run(client, SECOND_RUN_ID)
		runs = client.get(f"/threads/{THREAD_ID}/runs").json()

	assert [run["run_id"] for run in runs] == [SECOND_RUN_ID, RUN_ID]


def test_lists_only_the_threads_of_the_named_graph(client: TestClient):
	with client:
		complete_run(client)
		article_threads = client.get("/threads", params={"graph_name": "article"}).json()
		poem_threads = client.get("/threads", params={"graph_name": "poem"}).json()

	assert len(article_threads) == 1
	assert poem_threads == []


def test_reports_no_thread_for_an_unknown_thread_id(client: TestClient):
	with client:
		runs_response = client.get(f"/threads/{THREAD_ID}/runs")
		delete_response = client.delete(f"/threads/{THREAD_ID}")

	assert runs_response.status_code == 404
	assert delete_response.status_code == 404


def test_deletes_a_thread_with_its_runs_and_its_checkpoints(client: TestClient):
	thread_config = {"configurable": {"thread_id": THREAD_ID}}

	with client:
		complete_run(client)
		checkpointer = client.app.state.server_dependencies.checkpointer
		assert checkpointer.get_tuple(thread_config) is not None

		delete_response = client.delete(f"/threads/{THREAD_ID}")
		threads = client.get("/threads").json()

		assert delete_response.status_code == 204
		assert threads == []
		assert checkpointer.get_tuple(thread_config) is None


def test_refuses_to_delete_a_thread_with_a_run_in_progress():
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	with create_client(planner_model, create_writer_model()) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			while websocket.receive_json()["type"] != "field-start":
				pass
			delete_response = client.delete(f"/threads/{THREAD_ID}")
			receive_run_events(websocket)
		threads = client.get("/threads").json()

	assert delete_response.status_code == 409
	assert "still in progress" in delete_response.json()["detail"]
	assert len(threads) == 1


# ------------------------------------------------------------------
# Owners
# ------------------------------------------------------------------


def test_another_user_reads_none_of_the_threads_and_runs(client: TestClient):
	with client:
		complete_run(client)
		client.app.dependency_overrides[read_owner_id] = lambda: OTHER_OWNER_ID

		threads = client.get("/threads").json()
		runs_response = client.get(f"/threads/{THREAD_ID}/runs")
		delete_response = client.delete(f"/threads/{THREAD_ID}")

	assert threads == []
	assert runs_response.status_code == 404
	assert delete_response.status_code == 404


def test_another_user_cannot_cancel_a_run():
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	with create_signed_in_client(planner_model) as client:
		with client.websocket_connect("/connection") as websocket:
			authenticate_connection(websocket, ACCESS_TOKEN)
			create_run(websocket)
			while websocket.receive_json()["type"] != "field-start":
				pass

			# Open a second connection as another user and try to cancel the run of the first
			with client.websocket_connect("/connection") as other_websocket:
				authenticate_connection(other_websocket, OTHER_ACCESS_TOKEN)
				other_websocket.send_json({"type": "run-cancel", "run_id": RUN_ID})
				other_server_event = other_websocket.receive_json()

			server_events = receive_run_events(websocket)

	assert other_server_event["type"] == "connection-error"
	assert f"no run with run_id '{RUN_ID}'" in other_server_event["data"]["error_message"]
	assert server_events[-1]["data"]["run_status"] == "completed"


# ------------------------------------------------------------------
# Sign-in
# ------------------------------------------------------------------


def test_refuses_a_request_without_an_access_token_when_sign_in_is_required():
	with create_signed_in_client() as client:
		threads_response = client.get("/threads")
		files_response = client.get("/files")

	assert threads_response.status_code == 401
	assert "sign in first" in threads_response.json()["detail"]
	assert threads_response.headers["www-authenticate"] == "Bearer"
	assert files_response.status_code == 401


def test_refuses_an_access_token_it_does_not_know():
	with create_signed_in_client() as client:
		threads_response = client.get("/threads", headers=build_authorization_header("forged"))

	assert threads_response.status_code == 401
	assert "not valid" in threads_response.json()["detail"]


def test_each_access_token_reads_the_threads_of_its_own_user():
	with create_signed_in_client() as client:
		with client.websocket_connect("/connection") as websocket:
			authenticate_connection(websocket, ACCESS_TOKEN)
			create_run(websocket)
			receive_run_events(websocket)

		threads = client.get("/threads", headers=build_authorization_header(ACCESS_TOKEN)).json()
		other_threads = client.get(
			"/threads", headers=build_authorization_header(OTHER_ACCESS_TOKEN)
		).json()

	assert [thread["thread_id"] for thread in threads] == [THREAD_ID]
	assert other_threads == []


def test_tells_the_frontend_whether_sign_in_is_required(client: TestClient):
	with client:
		sign_in_settings = client.get("/sign-in").json()
	with create_signed_in_client() as signed_in_client:
		required_sign_in_settings = signed_in_client.get("/sign-in").json()

	assert sign_in_settings["is_sign_in_required"] is False
	assert required_sign_in_settings["is_sign_in_required"] is True
