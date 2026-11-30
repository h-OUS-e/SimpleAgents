from typing import Any
from uuid import UUID

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.article.graph import build_article_graph_definition
from app.server.adapters.client_event_adapter import ClientEventError, validate_graph_input
from app.server.adapters.graph_event_adapter import GraphEventAdapter
from app.server.events import (
	FieldDeltaData,
	FieldFinishData,
	FieldStartData,
	MessageDeltaData,
	MessageFinishData,
	MessageStartData,
	NodeFinishData,
	NodeStartData,
	RunCreateData,
	RunCreateEvent,
	ToolErrorData,
	ToolFinishData,
	ToolStartData,
)
from app.streaming.field_parser import ParsedFieldDelta, ParsedFieldFinish, ParsedFieldStart
from app.streaming.field_transformer import StructuredOutputPayload, ToolInputPayload
from app.streaming.task_identity import TaskIdentity
from app.streaming.task_transformer import TaskPayload
from app.streaming.tool_call_identity import ToolCallIdentity
from app.streaming.tool_transformer import ToolCallPayload
from app.tools.tool_call_caption import ToolCallCaption
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_tavily_client import create_fake_search_web_tool

MESSAGE_METADATA = {
	"run_id": "model-run-1",
	"langgraph_checkpoint_ns": "writer:task-1|model:task-2",
}
WRITER_TASK = TaskIdentity(node_name="writer", task_id="task-1")
SEARCH_CALL = ToolCallIdentity(tool_call_id="call-1", tool_name="search_web")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def graph_event(method: str, data: Any) -> dict[str, Any]:
	return {
		"type": "event",
		"method": method,
		"params": {"namespace": [], "timestamp": 0, "data": data},
	}


def message_graph_event(message_event: dict[str, Any]) -> dict[str, Any]:
	return graph_event("messages", (message_event, MESSAGE_METADATA))


def text_delta_graph_event(text: str) -> dict[str, Any]:
	return message_graph_event(
		{"event": "content-block-delta", "index": 0, "delta": {"type": "text-delta", "text": text}}
	)


# ------------------------------------------------------------------
# Graph event adapter
# ------------------------------------------------------------------


def test_message_starts_at_its_first_text_and_finishes_with_the_whole_text():
	adapter = GraphEventAdapter()
	message_identity = {"node_name": "writer", "task_id": "task-1", "message_id": "message-1"}

	started = adapter.adapt(
		message_graph_event({"event": "message-start", "role": "ai", "id": "message-1"})
	)
	first_delta = adapter.adapt(text_delta_graph_event("Wet "))
	second_delta = adapter.adapt(text_delta_graph_event("streets"))
	finished = adapter.adapt(message_graph_event({"event": "message-finish"}))

	assert started == []
	assert first_delta == [
		MessageStartData(**message_identity),
		MessageDeltaData(**message_identity, message_delta="Wet "),
	]
	assert second_delta == [MessageDeltaData(**message_identity, message_delta="streets")]
	assert finished == [MessageFinishData(**message_identity, message_text="Wet streets")]


def test_a_model_call_without_text_produces_no_message_events():
	adapter = GraphEventAdapter()
	tool_call_delta = {"type": "tool-call-delta", "args": '{"a": 1}'}

	server_event_data = [
		*adapter.adapt(message_graph_event({"event": "message-start", "role": "ai", "id": "m"})),
		*adapter.adapt(
			message_graph_event(
				{"event": "content-block-delta", "index": 0, "delta": tool_call_delta}
			)
		),
		*adapter.adapt(message_graph_event({"event": "message-finish"})),
	]

	assert server_event_data == []


def test_parsed_field_events_become_field_event_data():
	adapter = GraphEventAdapter()
	parsed_field_events = [
		ParsedFieldStart(("sections", 0, "heading"), "string"),
		ParsedFieldDelta(("sections", 0, "heading"), "Wet"),
		ParsedFieldFinish(("sections", 0, "heading"), "string", "Wet"),
	]

	server_event_data = [
		adapter.adapt(
			graph_event("custom:structured_output", StructuredOutputPayload(WRITER_TASK, parsed))
		)
		for parsed in parsed_field_events
	]

	field_identity = {
		"node_name": "writer",
		"task_id": "task-1",
		"field_path": ["sections", 0, "heading"],
		"tool_call_id": None,
		"tool_name": None,
	}
	assert server_event_data == [
		[FieldStartData(**field_identity, field_kind="string")],
		[FieldDeltaData(**field_identity, field_delta="Wet")],
		[FieldFinishData(**field_identity, field_kind="string", field_value="Wet")],
	]


def test_parsed_field_events_of_a_tool_input_name_their_tool_call():
	adapter = GraphEventAdapter()
	parsed_field_events = [
		ParsedFieldStart(("query",), "string"),
		ParsedFieldDelta(("query",), "rain"),
		ParsedFieldFinish(("query",), "string", "rain"),
	]

	server_event_data = [
		adapter.adapt(
			graph_event("custom:tool_input", ToolInputPayload(WRITER_TASK, SEARCH_CALL, parsed))
		)
		for parsed in parsed_field_events
	]

	field_identity = {
		"node_name": "writer",
		"task_id": "task-1",
		"field_path": ["query"],
		"tool_call_id": "call-1",
		"tool_name": "search_web",
	}
	assert server_event_data == [
		[FieldStartData(**field_identity, field_kind="string")],
		[FieldDeltaData(**field_identity, field_delta="rain")],
		[FieldFinishData(**field_identity, field_kind="string", field_value="rain")],
	]


def test_tool_calls_become_tool_events():
	adapter = GraphEventAdapter()
	tool_call_caption = ToolCallCaption(caption_text="Searching the web")
	tool_call_identity = {
		"node_name": "writer",
		"task_id": "task-1",
		"tool_call_id": "call-1",
		"tool_name": "search_web",
	}

	def adapt_tool_call(tool_call_status: str, **payload_fields: Any) -> list[Any]:
		tool_call_payload = ToolCallPayload(
			WRITER_TASK, SEARCH_CALL, tool_call_status, **payload_fields
		)
		return adapter.adapt(graph_event("custom:tool_calls", tool_call_payload))

	assert adapt_tool_call(
		"start", tool_input={"query": "rain"}, tool_call_caption=tool_call_caption
	) == [
		ToolStartData(
			**tool_call_identity,
			tool_input={"query": "rain"},
			tool_call_caption=tool_call_caption,
		)
	]
	assert adapt_tool_call("finish", tool_artifact={"hits": []}) == [
		ToolFinishData(**tool_call_identity, tool_artifact={"hits": []})
	]
	assert adapt_tool_call("error", error_message="no network") == [
		ToolErrorData(**tool_call_identity, error_message="no network")
	]


def test_root_tasks_become_node_events_and_a_failed_task_becomes_none():
	adapter = GraphEventAdapter()

	def adapt_task(task_status: str, task_input: dict[str, Any] | None = None) -> list[Any]:
		task_payload = TaskPayload(WRITER_TASK, task_status, task_input)
		return adapter.adapt(graph_event("custom:root_tasks", task_payload))

	assert adapt_task("start", {"section_index": 1}) == [
		NodeStartData(node_name="writer", task_id="task-1", task_input={"section_index": 1})
	]
	assert adapt_task("finish") == [NodeFinishData(node_name="writer", task_id="task-1")]
	assert adapt_task("error") == []


def test_other_graph_events_are_dropped():
	adapter = GraphEventAdapter()

	assert adapter.adapt(graph_event("values", {"topic": "rain"})) == []
	assert adapter.adapt(graph_event("lifecycle", {"event": "started"})) == []


# ------------------------------------------------------------------
# Client event adapter
# ------------------------------------------------------------------


def create_run_create_event(graph_input: dict[str, Any]) -> RunCreateEvent:
	return RunCreateEvent(
		run_id=UUID(int=1),
		data=RunCreateData(graph_name="article", thread_id=UUID(int=101), graph_input=graph_input),
	)


def test_run_create_becomes_graph_input():
	graph_definition = build_article_graph_definition(
		DEFAULT_SETTINGS,
		InMemorySaver(),
		FakeChatModel(),
		FakeChatModel(),
		create_fake_search_web_tool(),
	)

	graph_input = validate_graph_input(create_run_create_event({"topic": "rain"}), graph_definition)

	assert graph_input == {"topic": "rain"}


@pytest.mark.parametrize("graph_input", [{}, {"topic": ""}, {"topic": 3}])
def test_invalid_graph_input_raises_a_client_event_error(graph_input: dict[str, Any]):
	graph_definition = build_article_graph_definition(
		DEFAULT_SETTINGS,
		InMemorySaver(),
		FakeChatModel(),
		FakeChatModel(),
		create_fake_search_web_tool(),
	)

	with pytest.raises(ClientEventError):
		validate_graph_input(create_run_create_event(graph_input), graph_definition)
