from typing import Any

import pytest
from langchain_core.messages import ToolMessage

from app.streaming.task_identity import TaskIdentity
from app.streaming.tool_call_identity import ToolCallIdentity
from app.streaming.tool_transformer import ToolCallPayload, ToolTransformer
from app.tools.tool_call_caption import ToolCallCaption

PLANNER_NAMESPACE = ["planner:task-1"]
PLANNER_TASK = TaskIdentity(node_name="planner", task_id="task-1")
SEARCH_CALL = ToolCallIdentity(tool_call_id="call-1", tool_name="search_web")
PICKED_CAPTION = ToolCallCaption(caption_text="Searching the web")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a transformer and collect what it publishes on its channel
def create_transformer(
	scope: tuple[str, ...] = (),
) -> tuple[ToolTransformer, list[ToolCallPayload]]:
	transformer = ToolTransformer(scope, {"search_web": [PICKED_CAPTION]})
	published_payloads: list[ToolCallPayload] = []
	transformer._channel._wire(published_payloads.append)
	return transformer, published_payloads


def tool_graph_event(
	tool_event: dict[str, Any], namespace: list[str] | None = None
) -> dict[str, Any]:
	return {
		"type": "event",
		"method": "tools",
		"params": {
			"namespace": PLANNER_NAMESPACE if namespace is None else namespace,
			"timestamp": 0,
			"data": tool_event,
		},
	}


def tool_started(tool_input: dict[str, Any], tool_name: str = "search_web") -> dict[str, Any]:
	return tool_graph_event(
		{
			"event": "tool-started",
			"tool_call_id": "call-1",
			"tool_name": tool_name,
			"input": tool_input,
		}
	)


def tool_finished(tool_output: Any) -> dict[str, Any]:
	return tool_graph_event(
		{"event": "tool-finished", "tool_call_id": "call-1", "output": tool_output}
	)


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


def test_a_started_tool_call_is_published_with_its_root_task_and_a_picked_caption():
	transformer, published_payloads = create_transformer()

	kept = transformer.process(tool_started({"query": "rain"}))

	assert kept is True
	assert published_payloads == [
		ToolCallPayload(
			PLANNER_TASK,
			SEARCH_CALL,
			"start",
			tool_input={"query": "rain"},
			tool_call_caption=PICKED_CAPTION,
		)
	]


def test_a_caption_the_model_wrote_is_published_and_taken_out_of_the_tool_input():
	transformer, published_payloads = create_transformer()

	transformer.process(
		tool_started({"query": "rain", "tool_call_caption": {"caption_text": "Checking rain"}})
	)

	assert published_payloads[0].tool_input == {"query": "rain"}
	assert published_payloads[0].tool_call_caption == ToolCallCaption(caption_text="Checking rain")


def test_a_call_to_a_tool_without_captions_has_no_caption():
	transformer, published_payloads = create_transformer()

	transformer.process(tool_started({"path": "notes.md"}, tool_name="read_file"))

	assert published_payloads[0].tool_call_caption is None


def test_a_finished_tool_call_is_published_with_its_tool_artifact():
	transformer, published_payloads = create_transformer()
	tool_message = ToolMessage(content="hits", tool_call_id="call-1", artifact={"hits": []})

	transformer.process(tool_started({"query": "rain"}))
	transformer.process(tool_finished(tool_message))

	assert published_payloads[-1] == ToolCallPayload(
		PLANNER_TASK, SEARCH_CALL, "finish", tool_artifact={"hits": []}
	)


def test_a_finished_tool_call_without_a_tool_artifact_is_published_without_one():
	transformer, published_payloads = create_transformer()

	transformer.process(tool_started({"query": "rain"}))
	transformer.process(tool_finished(ToolMessage(content="hits", tool_call_id="call-1")))

	assert published_payloads[-1] == ToolCallPayload(PLANNER_TASK, SEARCH_CALL, "finish")


def test_a_tool_artifact_that_is_not_a_dict_raises():
	transformer, _ = create_transformer()
	tool_message = ToolMessage(content="hits", tool_call_id="call-1", artifact=["hit"])

	transformer.process(tool_started({"query": "rain"}))

	with pytest.raises(TypeError, match="search_web must be a dict"):
		transformer.process(tool_finished(tool_message))


def test_a_failed_tool_call_is_published_with_its_error_message():
	transformer, published_payloads = create_transformer()

	transformer.process(tool_started({"query": "rain"}))
	transformer.process(
		tool_graph_event({"event": "tool-error", "tool_call_id": "call-1", "message": "no network"})
	)

	assert published_payloads[-1] == ToolCallPayload(
		PLANNER_TASK, SEARCH_CALL, "error", error_message="no network"
	)


def test_a_tool_call_inside_a_subgraph_belongs_to_the_task_at_the_root():
	transformer, published_payloads = create_transformer()

	transformer.process(
		tool_graph_event(
			{"event": "tool-started", "tool_call_id": "call-1", "tool_name": "search_web"},
			namespace=["planner:task-1", "research:task-2"],
		)
	)

	assert published_payloads[0].task_identity == PLANNER_TASK


def test_tool_events_that_cannot_be_placed_publish_nothing():
	transformer, published_payloads = create_transformer()
	subgraph_transformer, subgraph_payloads = create_transformer(scope=("planner:task-1",))

	kept = [
		# Finish a tool call whose start was never seen
		transformer.process(tool_finished(ToolMessage(content="hits", tool_call_id="call-1"))),
		# Start a tool call outside every node
		transformer.process(
			tool_graph_event(
				{"event": "tool-started", "tool_call_id": "call-2", "tool_name": "search_web"},
				namespace=[],
			)
		),
		# Start a tool call in the transformer copy that LangGraph made for a subgraph
		subgraph_transformer.process(tool_started({"query": "rain"})),
	]

	assert kept == [True, True, True]
	assert published_payloads == []
	assert subgraph_payloads == []
