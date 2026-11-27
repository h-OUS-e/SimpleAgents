from typing import Any

from app.streaming.field_parser import ParsedFieldDelta, ParsedFieldFinish, ParsedFieldStart
from app.streaming.field_transformer import FieldTransformer, StructuredOutputPayload
from app.streaming.task_identity import TaskIdentity

PLANNER_METADATA = {
	"run_id": "model-run-1",
	"lc_agent_name": "planner",
	"langgraph_checkpoint_ns": "planner:task-1|model:task-2",
}
PLANNER_TASK = TaskIdentity(node_name="planner", task_id="task-1")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a transformer for the planner and collect what it publishes on its channel
def create_transformer() -> tuple[FieldTransformer, list[StructuredOutputPayload]]:
	transformer = FieldTransformer((), {"planner": "ArticleOutline"})
	published_payloads: list[StructuredOutputPayload] = []
	transformer._channel._wire(published_payloads.append)
	return transformer, published_payloads


def message_graph_event(
	message_event: dict[str, Any], metadata: dict[str, Any] = PLANNER_METADATA
) -> dict[str, Any]:
	return {
		"type": "event",
		"method": "messages",
		"params": {
			"namespace": ["planner:task-1"],
			"timestamp": 0,
			"data": (message_event, metadata),
		},
	}


def start_message(transformer: FieldTransformer) -> None:
	transformer.process(message_graph_event({"event": "message-start", "role": "ai", "id": "m"}))


def text_block_start() -> dict[str, Any]:
	return message_graph_event(
		{"event": "content-block-start", "index": 0, "content": {"type": "text", "text": ""}}
	)


def text_delta(text: str) -> dict[str, Any]:
	return message_graph_event(
		{"event": "content-block-delta", "index": 0, "delta": {"type": "text-delta", "text": text}}
	)


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


def test_tool_call_arguments_are_parsed_and_removed_from_the_stream():
	transformer, published_payloads = create_transformer()
	start_message(transformer)
	tool_call_chunk = {
		"type": "tool_call_chunk",
		"id": "call",
		"name": "ArticleOutline",
		"args": "",
	}
	tool_call = {
		"type": "tool_call",
		"id": "call",
		"name": "ArticleOutline",
		"args": {"title": "Rain"},
	}

	kept = [
		transformer.process(
			message_graph_event(
				{"event": "content-block-start", "index": 0, "content": tool_call_chunk}
			)
		),
		transformer.process(
			message_graph_event(
				{
					"event": "content-block-delta",
					"index": 0,
					"delta": {"type": "tool-call-delta", "args": '{"title": "Rain"}'},
				}
			)
		),
		transformer.process(
			message_graph_event({"event": "content-block-finish", "index": 0, "content": tool_call})
		),
	]

	assert kept == [False, False, False]
	assert published_payloads == [
		StructuredOutputPayload(PLANNER_TASK, ParsedFieldStart(("title",), "string")),
		StructuredOutputPayload(PLANNER_TASK, ParsedFieldDelta(("title",), "Rain")),
		StructuredOutputPayload(PLANNER_TASK, ParsedFieldFinish(("title",), "string", "Rain")),
	]


def test_tool_call_arguments_that_arrive_without_deltas_are_parsed_at_the_finish():
	transformer, published_payloads = create_transformer()
	start_message(transformer)
	tool_call_chunk = {
		"type": "tool_call_chunk",
		"id": "call",
		"name": "ArticleOutline",
		"args": "",
	}
	tool_call = {
		"type": "tool_call",
		"id": "call",
		"name": "ArticleOutline",
		"args": {"title": "Rain"},
	}

	transformer.process(
		message_graph_event(
			{"event": "content-block-start", "index": 0, "content": tool_call_chunk}
		)
	)
	transformer.process(
		message_graph_event({"event": "content-block-finish", "index": 0, "content": tool_call})
	)

	assert published_payloads[-1] == StructuredOutputPayload(
		PLANNER_TASK, ParsedFieldFinish(("title",), "string", "Rain")
	)


def test_a_call_to_another_tool_stays_in_the_stream():
	transformer, published_payloads = create_transformer()
	start_message(transformer)
	search_call = {"type": "tool_call_chunk", "id": "call", "name": "search", "args": ""}

	kept = transformer.process(
		message_graph_event({"event": "content-block-start", "index": 0, "content": search_call})
	)

	assert kept is True
	assert published_payloads == []


def test_text_that_holds_a_json_object_is_parsed_as_structured_output():
	transformer, published_payloads = create_transformer()
	start_message(transformer)

	kept = [
		transformer.process(text_block_start()),
		transformer.process(text_delta("\n ")),
		transformer.process(text_delta('{"title": "Ra')),
		transformer.process(text_delta('in"}')),
	]

	assert kept == [False, False, False, False]
	assert published_payloads[-1] == StructuredOutputPayload(
		PLANNER_TASK, ParsedFieldFinish(("title",), "string", "Rain")
	)


def test_plain_text_stays_in_the_stream_and_gets_its_held_whitespace_back():
	transformer, published_payloads = create_transformer()
	start_message(transformer)
	first_visible_delta = text_delta("Here is the outline")

	kept = [
		transformer.process(text_block_start()),
		transformer.process(text_delta("\n ")),
		transformer.process(first_visible_delta),
		transformer.process(text_delta(" you asked for")),
	]

	assert kept == [False, False, True, True]
	assert first_visible_delta["params"]["data"][0]["delta"]["text"] == "\n Here is the outline"
	assert published_payloads == []


def test_agents_without_structured_output_are_left_alone():
	transformer, published_payloads = create_transformer()
	writer_metadata = {**PLANNER_METADATA, "lc_agent_name": "writer"}

	kept = [
		transformer.process(
			message_graph_event(
				{"event": "message-start", "role": "ai", "id": "m"}, writer_metadata
			)
		),
		transformer.process(
			message_graph_event(
				{
					"event": "content-block-delta",
					"index": 0,
					"delta": {"type": "text-delta", "text": '{"title": "Rain"}'},
				},
				writer_metadata,
			)
		),
	]

	assert kept == [True, True]
	assert published_payloads == []
