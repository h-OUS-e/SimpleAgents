"""Run the article graph through a real connection, with fake models in place of real ones."""

import gc
import time
import weakref
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.server.server_dependencies import ServerDependencies
from app.settings import AgentSettingsOverride, GraphSettings, Settings
from app.tools.search_web import SEARCH_WEB_CAPTIONS, SEARCH_WEB_TOOL_NAME, MissingApiKeyError
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	RUN_ID,
	SECOND_RUN_ID,
	SECTION_TEXT,
	SECTION_TEXT_PIECES,
	THIRD_RUN_ID,
	THREAD_ID,
	UNKNOWN_RUN_ID,
	create_client,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.default_settings import DEFAULT_SETTINGS, replace_section_settings
from tests.automated.fake_authenticator import FakeAuthenticator, authenticate_connection
from tests.automated.fake_chat_model import FakeChatModel, RefusingChatModel
from tests.automated.fake_tavily_client import SEARCH_HITS, FakeTavilyClient

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Script one call to the search_web tool for a fake planner model
def search_web_call(query: str, **other_arguments: Any) -> dict[str, Any]:
	return {"name": SEARCH_WEB_TOOL_NAME, "args": {"query": query, **other_arguments}}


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
	return create_writer_model()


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
	assert server_events[0]["data"] == {"graph_name": "article", "thread_id": THREAD_ID}
	assert [server_event["sequence"] for server_event in server_events] == list(
		range(1, len(server_events) + 1)
	)
	assert {server_event["run_id"] for server_event in server_events} == {RUN_ID}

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
			create_run(websocket, run_id=RUN_ID)
			first_run_events = receive_run_events(websocket)
			create_run(websocket, run_id=SECOND_RUN_ID, topic="snow")
			second_run_events = receive_run_events(websocket)

	assert (
		second_run_events[-1]["data"]["graph_output"]
		== first_run_events[-1]["data"]["graph_output"]
	)


# ------------------------------------------------------------------
# Tool calls
# ------------------------------------------------------------------


@pytest.mark.parametrize("planner_profile", [None, {"structured_output": True}])
def test_a_tool_call_streams_its_tool_input_then_starts_and_finishes(
	writer_model: FakeChatModel, planner_profile: dict[str, Any] | None
):
	written_caption = {"caption_text": "Checking rain records", "caption_emoji": "\U0001f327"}
	planner_model = create_planner_model(
		profile=planner_profile,
		tool_calls_per_model_call=[
			[search_web_call("rain records", tool_call_caption=written_caption)]
		],
	)
	tavily_client = FakeTavilyClient()

	with create_client(planner_model, writer_model, tavily_client) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The tool input arrives as field events that name the tool call, before the tool starts
	tool_input_events = [
		event
		for event in server_events
		if event["type"].startswith("field-") and event["data"]["tool_call_id"] is not None
	]
	tool_start = events_of_type(server_events, "tool-start")[0]
	tool_call_id = tool_start["data"]["tool_call_id"]
	assert {event["data"]["tool_call_id"] for event in tool_input_events} == {tool_call_id}
	assert {event["data"]["tool_name"] for event in tool_input_events} == {"search_web"}
	assert rebuild_structured_output(tool_input_events) == {
		"query": "rain records",
		"tool_call_caption": written_caption,
	}
	assert tool_input_events[-1]["sequence"] < tool_start["sequence"]

	# The tool starts with its complete input and the caption the model wrote
	assert tool_start["data"]["node_name"] == "planner"
	assert tool_start["data"]["tool_name"] == "search_web"
	assert tool_start["data"]["tool_input"] == {"query": "rain records"}
	assert tool_start["data"]["tool_call_caption"] == written_caption

	# The tool finishes with the title and URL of each hit, and reports no error
	tool_finish = events_of_type(server_events, "tool-finish")[0]
	assert tool_finish["data"]["tool_call_id"] == tool_call_id
	assert tool_finish["data"]["tool_artifact"] == {
		"hits": [{"title": hit["title"], "url": hit["url"]} for hit in SEARCH_HITS]
	}
	assert events_of_type(server_events, "tool-error") == []
	assert [search["query"] for search in tavily_client.searches] == ["rain records"]

	# The structured output still arrives as field events of its own, and the run completes
	structured_output_events = [
		event
		for event in server_events
		if event["type"].startswith("field-") and event["data"]["tool_call_id"] is None
	]
	assert rebuild_structured_output(structured_output_events) == ARTICLE_OUTLINE
	assert server_events[-1]["data"]["run_status"] == "completed"


def test_a_tool_call_without_a_written_caption_picks_one_from_the_tool(
	writer_model: FakeChatModel,
):
	planner_model = create_planner_model(
		tool_calls_per_model_call=[[search_web_call("rain records")]]
	)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	picked_caption = events_of_type(server_events, "tool-start")[0]["data"]["tool_call_caption"]
	assert picked_caption in [caption.model_dump() for caption in SEARCH_WEB_CAPTIONS]


def test_two_tool_calls_of_one_model_call_are_told_apart(writer_model: FakeChatModel):
	planner_model = create_planner_model(
		tool_calls_per_model_call=[
			[search_web_call("rain records"), search_web_call("storm drains")]
		]
	)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	started_queries = {
		event["data"]["tool_call_id"]: event["data"]["tool_input"]["query"]
		for event in events_of_type(server_events, "tool-start")
	}
	finished_tool_call_ids = [
		event["data"]["tool_call_id"] for event in events_of_type(server_events, "tool-finish")
	]
	assert sorted(started_queries.values()) == ["rain records", "storm drains"]
	assert sorted(finished_tool_call_ids) == sorted(started_queries)


def test_a_failed_tool_call_reports_a_tool_error_and_the_run_continues(
	writer_model: FakeChatModel,
):
	planner_model = create_planner_model(
		tool_calls_per_model_call=[[search_web_call("rain records")]]
	)
	tavily_client = FakeTavilyClient(error=RuntimeError("no network"))

	with create_client(planner_model, writer_model, tavily_client) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The failed tool call ends with a tool error, never with a tool finish
	tool_error = events_of_type(server_events, "tool-error")[0]
	assert tool_error["data"]["tool_name"] == "search_web"
	assert tool_error["data"]["error_message"] == "no network"
	assert events_of_type(server_events, "tool-finish") == []

	# The planner reads the error as text and still returns its outline
	tool_message = planner_model.received_messages[-1][-1]
	assert tool_message.status == "error"
	assert "search_web failed (no network)" in tool_message.content
	assert server_events[-1]["data"]["run_status"] == "completed"
	assert server_events[-1]["data"]["graph_output"]["outline"] == ARTICLE_OUTLINE


def test_tool_calls_beyond_the_limit_are_not_executed(writer_model: FakeChatModel):
	planner_settings_override = AgentSettingsOverride(max_tool_calls=2)
	settings = DEFAULT_SETTINGS.model_copy(
		update={"graphs": {"article": GraphSettings(agents={"planner": planner_settings_override})}}
	)
	planner_model = create_planner_model(
		tool_calls_per_model_call=[
			[search_web_call("first")],
			[search_web_call("second")],
			[search_web_call("third")],
		]
	)
	tavily_client = FakeTavilyClient()

	with create_client(planner_model, writer_model, tavily_client, settings=settings) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The third tool call streams its tool input but emits no tool events
	assert [search["query"] for search in tavily_client.searches] == ["first", "second"]
	assert len(events_of_type(server_events, "tool-start")) == 2
	assert len(events_of_type(server_events, "tool-finish")) == 2
	written_queries = [
		event["data"]["field_value"]
		for event in events_of_type(server_events, "field-finish")
		if event["data"]["tool_call_id"] is not None
	]
	assert written_queries == ["first", "second", "third"]

	# The structured output is not counted as a tool call, so the planner still returns it
	assert server_events[-1]["data"]["run_status"] == "completed"
	assert server_events[-1]["data"]["graph_output"]["outline"] == ARTICLE_OUTLINE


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
					"run_id": RUN_ID,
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
			websocket.send_json({"type": "run-cancel", "run_id": RUN_ID})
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
				{"type": "run-replay", "run_id": RUN_ID, "data": {"after_sequence": 5}}
			)
			replayed_events = receive_run_events(websocket)

	assert replayed_events == server_events[5:]


# ------------------------------------------------------------------
# Errors
# ------------------------------------------------------------------


def test_the_server_refuses_to_start_when_a_graph_cannot_be_built():
	@asynccontextmanager
	async def open_server_dependencies(settings: Settings) -> AsyncGenerator[ServerDependencies]:
		raise MissingApiKeyError("TAVILY_API_KEY is not set")
		yield

	with pytest.raises(MissingApiKeyError, match="TAVILY_API_KEY"):
		with TestClient(create_app(DEFAULT_SETTINGS, open_server_dependencies)):
			pass


def test_a_run_beyond_the_runs_allowed_in_progress_gets_a_connection_error(
	writer_model: FakeChatModel,
):
	settings = replace_section_settings("runs", max_runs_in_progress=1)
	planner_model = create_planner_model(piece_delay_seconds=0.02)

	with create_client(planner_model, writer_model, settings=settings) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket, run_id=RUN_ID)
			create_run(websocket, run_id=SECOND_RUN_ID)
			first_run_events = receive_run_events(websocket)

			# A run can start again once the first run has finished
			create_run(websocket, run_id=THIRD_RUN_ID)
			third_run_events = receive_run_events(websocket)

	connection_errors = events_of_type(first_run_events, "connection-error")
	assert len(connection_errors) == 1
	assert connection_errors[0]["run_id"] == SECOND_RUN_ID
	assert "already has 1 runs in progress" in connection_errors[0]["data"]["error_message"]
	assert first_run_events[-1]["data"]["run_status"] == "completed"
	assert third_run_events[-1]["data"]["run_status"] == "completed"


def test_an_open_connection_does_not_keep_a_dropped_run(writer_model: FakeChatModel):
	settings = replace_section_settings("runs", finished_run_retention_seconds=0)
	planner_model = create_planner_model(piece_delay_seconds=0.02)

	with create_client(planner_model, writer_model, settings=settings) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)

			# Reference the run weakly once its first run event shows it has started
			assert websocket.receive_json()["type"] == "run-start"
			run_registry = client.app.state.run_registry
			followed_run = weakref.ref(run_registry.get_run(UUID(RUN_ID)))
			receive_run_events(websocket)

			# Wait for the run registry to drop the finished run while the connection stays open
			drop_deadline = time.monotonic() + 2
			while (
				run_registry.get_run(UUID(RUN_ID)) is not None and time.monotonic() < drop_deadline
			):
				time.sleep(0.01)
			gc.collect()

			assert run_registry.get_run(UUID(RUN_ID)) is None
			assert followed_run() is None


def test_malformed_structured_output_ends_the_run_with_an_error(writer_model: FakeChatModel):
	planner_model = FakeChatModel(structured_output_text='{"title": "Rain", "sections": [}')

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	assert server_events[-1]["type"] == "run-error"
	assert "FieldParserError" in server_events[-1]["data"]["error_message"]


@pytest.mark.parametrize("planner_profile", [None, {"structured_output": True}])
def test_a_model_refusal_by_the_planner_ends_the_run_with_an_error(
	writer_model: FakeChatModel, planner_profile: dict[str, Any] | None
):
	planner_model = RefusingChatModel(profile=planner_profile)

	with create_client(planner_model, writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The run error names the model refusal, under either structured output strategy
	assert server_events[-1]["type"] == "run-error"
	assert server_events[-1]["data"]["error_message"].startswith("ModelRefusalError")

	# The planner task never finishes, and no writer is started on an outline that does not exist
	assert events_of_type(server_events, "node-finish") == []
	assert writer_model.received_messages == []


def test_a_model_refusal_by_a_writer_ends_the_run_after_the_text_it_streamed():
	writer_model = RefusingChatModel(text_pieces=SECTION_TEXT_PIECES, streamed_piece_count=2)

	with create_client(create_planner_model(), writer_model) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_events = receive_run_events(websocket)

	# The text a writer streamed before the model refused has already reached the frontend
	streamed_text = "".join(SECTION_TEXT_PIECES[:2])
	message_deltas = events_of_type(server_events, "message-delta")
	assert message_deltas
	assert {event["data"]["node_name"] for event in message_deltas} == {"writer"}
	assert streamed_text.startswith(message_deltas[0]["data"]["message_delta"])

	# The run ends with the model refusal, and no article is assembled from the refused sections
	assert server_events[-1]["type"] == "run-error"
	assert server_events[-1]["data"]["error_message"].startswith("ModelRefusalError")
	started_nodes = [
		event["data"]["node_name"] for event in events_of_type(server_events, "node-start")
	]
	assert "assemble" not in started_nodes


@pytest.mark.parametrize(
	("client_event", "expected_error"),
	[
		("not json", "invalid client event"),
		({"type": "run-delete", "run_id": RUN_ID, "data": {}}, "invalid client event"),
		(
			{
				"type": "run-create",
				"run_id": RUN_ID,
				"data": {"graph_name": "poem", "thread_id": THREAD_ID, "graph_input": {}},
			},
			"no graph named 'poem'",
		),
		(
			{
				"type": "run-create",
				"run_id": RUN_ID,
				"data": {
					"graph_name": "article",
					"thread_id": THREAD_ID,
					"graph_input": {"topic": ""},
				},
			},
			"invalid graph_input",
		),
		(
			{"type": "run-steer", "run_id": UNKNOWN_RUN_ID, "data": {"steer_text": "faster"}},
			f"no run with run_id '{UNKNOWN_RUN_ID}'",
		),
		(
			{"type": "run-hold", "run_id": UNKNOWN_RUN_ID, "data": {}},
			f"no run with run_id '{UNKNOWN_RUN_ID}'",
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


# ------------------------------------------------------------------
# Sign-in
# ------------------------------------------------------------------

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)
ACCESS_TOKEN = "access-token-of-the-owner"
OTHER_ACCESS_TOKEN = "access-token-of-the-other-owner"


# Create an authenticator that requires sign-in and knows two users by their access tokens
def create_authenticator() -> FakeAuthenticator:
	return FakeAuthenticator({ACCESS_TOKEN: OWNER_ID, OTHER_ACCESS_TOKEN: OTHER_OWNER_ID})


def test_a_connection_acts_on_no_client_event_before_it_is_authenticated(
	writer_model: FakeChatModel,
):
	planner_model = create_planner_model()
	client = create_client(planner_model, writer_model, authenticator=create_authenticator())

	with client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			server_event = websocket.receive_json()

	assert server_event["type"] == "connection-error"
	assert server_event["run_id"] == RUN_ID
	assert "connection-authenticate" in server_event["data"]["error_message"]
	assert planner_model.received_messages == []


def test_an_authenticated_connection_runs_a_graph(writer_model: FakeChatModel):
	client = create_client(
		create_planner_model(), writer_model, authenticator=create_authenticator()
	)

	with client:
		with client.websocket_connect("/connection") as websocket:
			authenticate_connection(websocket, ACCESS_TOKEN)
			create_run(websocket)
			server_events = receive_run_events(websocket)

	assert server_events[0]["type"] == "run-start"
	assert server_events[-1]["data"]["run_status"] == "completed"


def test_an_access_token_the_server_does_not_know_leaves_the_connection_unauthenticated(
	writer_model: FakeChatModel,
):
	client = create_client(
		create_planner_model(), writer_model, authenticator=create_authenticator()
	)

	with client:
		with client.websocket_connect("/connection") as websocket:
			authenticate_connection(websocket, "forged")
			refused_token_event = websocket.receive_json()
			create_run(websocket)
			refused_run_event = websocket.receive_json()

	assert refused_token_event["type"] == "connection-error"
	assert "not valid" in refused_token_event["data"]["error_message"]
	assert "connection-authenticate" in refused_run_event["data"]["error_message"]


def test_a_connection_cannot_change_the_user_it_acts_for(writer_model: FakeChatModel):
	client = create_client(
		create_planner_model(), writer_model, authenticator=create_authenticator()
	)

	with client:
		with client.websocket_connect("/connection") as websocket:
			authenticate_connection(websocket, ACCESS_TOKEN)
			authenticate_connection(websocket, OTHER_ACCESS_TOKEN)
			server_event = websocket.receive_json()

	assert server_event["type"] == "connection-error"
	assert "cannot change the user" in server_event["data"]["error_message"]


def test_a_connection_with_an_expired_access_token_must_authenticate_again(
	writer_model: FakeChatModel,
):
	authenticator = create_authenticator()
	authenticator.expires_at_by_access_token[ACCESS_TOKEN] = datetime.now(UTC) - timedelta(
		seconds=1
	)
	client = create_client(create_planner_model(), writer_model, authenticator=authenticator)

	with client:
		with client.websocket_connect("/connection") as websocket:
			# Authenticate with a token that has already expired, then with a renewed one
			authenticate_connection(websocket, ACCESS_TOKEN)
			create_run(websocket)
			expired_event = websocket.receive_json()

			del authenticator.expires_at_by_access_token[ACCESS_TOKEN]
			authenticate_connection(websocket, ACCESS_TOKEN)
			create_run(websocket)
			server_events = receive_run_events(websocket)

	assert expired_event["type"] == "connection-error"
	assert "has expired" in expired_event["data"]["error_message"]
	assert server_events[-1]["data"]["run_status"] == "completed"
