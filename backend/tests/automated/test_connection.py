"""Run the article graph through a real connection, with fake models in place of real ones."""

import gc
import json
import time
import weakref
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import WebSocketTestSession

from app.graphs.article.graph import build_article_graph_definition
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import UnknownGraphError
from app.main import create_app
from tests.automated.fake_chat_model import FakeChatModel

ARTICLE_OUTLINE = {
	"title": "Rain at night",
	"sections": [
		{"heading": "Wet streets", "key_points": ["puddles", "reflections"]},
		{"heading": "Quiet été \U0001f327", "key_points": ["few cars"]},
	],
}
SECTION_TEXT_PIECES = ["The street ", "is wet ", "and bright."]
SECTION_TEXT = "".join(SECTION_TEXT_PIECES)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a planner model that answers with the article outline
def create_planner_model(**overrides: Any) -> FakeChatModel:
	return FakeChatModel(structured_output_text=json.dumps(ARTICLE_OUTLINE), **overrides)


# Create a client whose article graph runs on the given fake models
def create_client(planner_model: FakeChatModel, writer_model: FakeChatModel) -> TestClient:
	article_graph_definition = build_article_graph_definition(
		planner_model=planner_model, writer_model=writer_model, checkpointer=InMemorySaver()
	)

	def get_graph_definition(graph_name: str) -> GraphDefinition:
		if graph_name != article_graph_definition.graph_name:
			raise UnknownGraphError(graph_name)
		return article_graph_definition

	return TestClient(create_app(get_graph_definition))


def create_run(websocket: WebSocketTestSession, run_id: str = "run-1", topic: str = "rain") -> None:
	websocket.send_json(
		{
			"type": "run-create",
			"run_id": run_id,
			"data": {
				"graph_name": "article",
				"thread_id": "thread-1",
				"graph_input": {"topic": topic},
			},
		}
	)


# Receive server events until the run ends, returning all of them
def receive_run_events(websocket: WebSocketTestSession) -> list[dict[str, Any]]:
	server_events: list[dict[str, Any]] = []
	while not server_events or server_events[-1]["type"] not in ("run-finish", "run-error"):
		server_events.append(websocket.receive_json())
	return server_events


def events_of_type(server_events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
	return [server_event for server_event in server_events if server_event["type"] == event_type]


# Rebuild the structured output from field events alone
def rebuild_structured_output(server_events: list[dict[str, Any]]) -> dict[str, Any]:
	structured_output: dict[str, Any] = {}

	def set_at(field_path: list[str | int], value: Any) -> None:
		parent: Any = structured_output
		for position in field_path[:-1]:
			parent = parent[position]
		if isinstance(parent, list):
			parent.append(value)
		else:
			parent[field_path[-1]] = value

	for server_event in server_events:
		data = server_event["data"]
		is_container = data.get("field_kind") in ("object", "list")
		if server_event["type"] == "field-start" and is_container:
			set_at(data["field_path"], {} if data["field_kind"] == "object" else [])
		elif server_event["type"] == "field-finish" and not is_container:
			set_at(data["field_path"], data["field_value"])
	return structured_output


@pytest.fixture
def writer_model() -> FakeChatModel:
	return FakeChatModel(text_pieces=SECTION_TEXT_PIECES)


# ------------------------------------------------------------------
# A complete run
# ------------------------------------------------------------------


@pytest.mark.parametrize("planner_profile", [None, {"structured_output": True}])
def test_run_streams_node_field_and_message_events(
	writer_model: FakeChatModel, planner_profile: dict[str, Any] | None
):
	planner_model = create_planner_model(profile=planner_profile)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The run starts, numbers every event in order, and finishes
	assert server_events[0]["type"] == "run-start"
	assert server_events[0]["data"] == {"graph_name": "article", "thread_id": "thread-1"}
	assert [server_event["sequence"] for server_event in server_events] == list(
		range(1, len(server_events) + 1)
	)
	assert {server_event["run_id"] for server_event in server_events} == {"run-1"}

	# Every root task reports its start and finish, with one writer task per section
	started_nodes = [
		event["data"]["node_name"] for event in events_of_type(server_events, "node-start")
	]
	finished_nodes = [
		event["data"]["node_name"] for event in events_of_type(server_events, "node-finish")
	]
	assert sorted(started_nodes) == ["assemble", "planner", "writer", "writer"]
	assert sorted(finished_nodes) == sorted(started_nodes)

	# Each writer task says which section it was sent, and other tasks carry no input
	sent_section_indexes = [
		event["data"]["task_input"]["section_index"]
		for event in events_of_type(server_events, "node-start")
		if event["data"]["node_name"] == "writer"
	]
	assert sorted(sent_section_indexes) == [0, 1]
	planner_start = events_of_type(server_events, "node-start")[0]
	assert planner_start["data"]["node_name"] == "planner"
	assert planner_start["data"]["task_input"] is None

	# The planner's structured output arrives as field events and never as message text
	field_events = [event for event in server_events if event["type"].startswith("field-")]
	assert {event["data"]["node_name"] for event in field_events} == {"planner"}
	assert rebuild_structured_output(field_events) == ARTICLE_OUTLINE
	title_deltas = [
		event["data"]["field_delta"]
		for event in events_of_type(server_events, "field-delta")
		if event["data"]["field_path"] == ["title"]
	]
	assert len(title_deltas) > 1
	assert "".join(title_deltas) == ARTICLE_OUTLINE["title"]

	# Each writer task streams its own message, told apart by task_id
	message_events = [event for event in server_events if event["type"].startswith("message-")]
	assert {event["data"]["node_name"] for event in message_events} == {"writer"}
	finished_messages = events_of_type(server_events, "message-finish")
	assert len(finished_messages) == 2
	assert len({event["data"]["task_id"] for event in finished_messages}) == 2
	assert {event["data"]["message_text"] for event in finished_messages} == {SECTION_TEXT}
	writer_task_ids = {
		event["data"]["task_id"]
		for event in events_of_type(server_events, "node-start")
		if event["data"]["node_name"] == "writer"
	}
	assert {event["data"]["task_id"] for event in finished_messages} == writer_task_ids

	# The node without a model contributes the assembled article to the graph output
	run_finish = server_events[-1]
	assert run_finish["type"] == "run-finish"
	assert run_finish["data"]["run_status"] == "completed"
	assert run_finish["data"]["graph_output"]["outline"] == ARTICLE_OUTLINE
	assert run_finish["data"]["graph_output"]["article_text"] == (
		"# Rain at night\n\n"
		f"## Wet streets\n\n{SECTION_TEXT}\n\n"
		f"## Quiet été \U0001f327\n\n{SECTION_TEXT}"
	)


def test_a_second_run_on_the_same_thread_replaces_the_section_texts(writer_model: FakeChatModel):
	with create_client(create_planner_model(), writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket, run_id="run-1")
			first_run_events = receive_run_events(websocket)
			create_run(websocket, run_id="run-2", topic="snow")
			second_run_events = receive_run_events(websocket)

	assert (
		second_run_events[-1]["data"]["graph_output"]
		== first_run_events[-1]["data"]["graph_output"]
	)


# ------------------------------------------------------------------
# Steering, cancelling and replaying
# ------------------------------------------------------------------


def test_steer_text_reaches_every_writer(writer_model: FakeChatModel):
	planner_model = create_planner_model(piece_delay_seconds=0.02)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			websocket.send_json(
				{
					"type": "run-steer",
					"run_id": "run-1",
					"data": {"steer_text": "write for children"},
				}
			)
			receive_run_events(websocket)

	assert len(writer_model.received_messages) == 2
	for writer_messages in writer_model.received_messages:
		assert writer_messages[-1].content == "New guidance from the user: write for children"


def test_cancel_ends_the_run_with_a_cancelled_status(writer_model: FakeChatModel):
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			while websocket.receive_json()["type"] != "field-start":
				pass
			websocket.send_json({"type": "run-cancel", "run_id": "run-1"})
			server_events = receive_run_events(websocket)

	assert server_events[-1]["type"] == "run-finish"
	assert server_events[-1]["data"] == {"run_status": "cancelled", "graph_output": None}
	assert writer_model.received_messages == []


def test_a_new_connection_replays_the_events_it_missed(writer_model: FakeChatModel):
	with create_client(create_planner_model(), writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

		with client.websocket_connect("/connection") as websocket:
			websocket.send_json(
				{"type": "run-replay", "run_id": "run-1", "data": {"after_sequence": 5}}
			)
			replayed_events = receive_run_events(websocket)

	assert replayed_events == server_events[5:]


# ------------------------------------------------------------------
# Errors
# ------------------------------------------------------------------


def test_a_run_beyond_the_runs_allowed_in_progress_gets_a_connection_error(
	writer_model: FakeChatModel, monkeypatch: pytest.MonkeyPatch
):
	monkeypatch.setattr("app.api.runs.MAX_RUNS_IN_PROGRESS", 1)
	planner_model = create_planner_model(piece_delay_seconds=0.02)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket, run_id="run-1")
			create_run(websocket, run_id="run-2")
			first_run_events = receive_run_events(websocket)

			# A run can start again once the first run has finished
			create_run(websocket, run_id="run-3")
			third_run_events = receive_run_events(websocket)

	connection_errors = events_of_type(first_run_events, "connection-error")
	assert len(connection_errors) == 1
	assert connection_errors[0]["run_id"] == "run-2"
	assert "already has 1 runs in progress" in connection_errors[0]["data"]["error_message"]
	assert first_run_events[-1]["data"]["run_status"] == "completed"
	assert third_run_events[-1]["data"]["run_status"] == "completed"


def test_an_open_connection_does_not_keep_a_dropped_run(
	writer_model: FakeChatModel, monkeypatch: pytest.MonkeyPatch
):
	monkeypatch.setattr("app.api.runs.FINISHED_RUN_RETENTION_SECONDS", 0)

	planner_model = create_planner_model(piece_delay_seconds=0.02)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)

			# Reference the run weakly once its first run event shows it has started
			assert websocket.receive_json()["type"] == "run-start"
			run_registry = client.app.state.run_registry
			followed_run = weakref.ref(run_registry.get_run("run-1"))
			receive_run_events(websocket)

			# Wait for the run registry to drop the finished run while the connection stays open
			drop_deadline = time.monotonic() + 2
			while run_registry.get_run("run-1") is not None and time.monotonic() < drop_deadline:
				time.sleep(0.01)
			gc.collect()

			assert run_registry.get_run("run-1") is None
			assert followed_run() is None


def test_malformed_structured_output_ends_the_run_with_an_error(writer_model: FakeChatModel):
	planner_model = FakeChatModel(structured_output_text='{"title": "Rain", "sections": [}')

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	assert server_events[-1]["type"] == "run-error"
	assert "FieldParserError" in server_events[-1]["data"]["error_message"]


@pytest.mark.parametrize(
	("client_event", "expected_error"),
	[
		("not json", "invalid client event"),
		({"type": "run-delete", "run_id": "run-1", "data": {}}, "invalid client event"),
		(
			{
				"type": "run-create",
				"run_id": "run-1",
				"data": {"graph_name": "poem", "thread_id": "thread-1", "graph_input": {}},
			},
			"no graph named 'poem'",
		),
		(
			{
				"type": "run-create",
				"run_id": "run-1",
				"data": {
					"graph_name": "article",
					"thread_id": "thread-1",
					"graph_input": {"topic": ""},
				},
			},
			"invalid graph_input",
		),
		(
			{"type": "run-steer", "run_id": "run-9", "data": {"steer_text": "faster"}},
			"no run with run_id 'run-9'",
		),
	],
)
def test_a_client_event_the_server_cannot_act_on_gets_a_connection_error(
	writer_model: FakeChatModel, client_event: Any, expected_error: str
):
	with create_client(create_planner_model(), writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			if isinstance(client_event, str):
				websocket.send_text(client_event)
			else:
				websocket.send_json(client_event)
			server_event = websocket.receive_json()

	assert server_event["type"] == "connection-error"
	assert expected_error in server_event["data"]["error_message"]
