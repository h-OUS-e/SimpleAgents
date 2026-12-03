from uuid import UUID

from app.server.events import (
	FieldDeltaData,
	FieldFinishData,
	FieldStartData,
	MessageDeltaData,
	MessageFinishData,
	MessageStartData,
	NodeStartData,
	RunEventData,
	RunStartData,
	ToolStartData,
)
from app.server.runs.partial_output import PartialOutput, TaskOutput

PLANNER_TASK = {"node_name": "planner", "task_id": "task_1"}
WRITER_TASK = {"node_name": "writer", "task_id": "task_2"}
SEARCH_TOOL_CALL = {"tool_call_id": "tool_call_1", "tool_name": "search_web"}

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Apply every run event data in order and return the partial output it builds
def build_partial_output(run_event_data_list: list[RunEventData]) -> PartialOutput:
	partial_output = PartialOutput()
	for run_event_data in run_event_data_list:
		partial_output.apply(run_event_data)
	return partial_output


# ------------------------------------------------------------------
# Tasks
# ------------------------------------------------------------------


def test_keeps_one_task_output_per_task_in_the_order_the_tasks_started():
	partial_output = build_partial_output(
		[
			RunStartData(graph_name="article", thread_id=UUID(int=1)),
			NodeStartData(**PLANNER_TASK),
			NodeStartData(**WRITER_TASK),
			MessageStartData(**PLANNER_TASK, message_id="message_1"),
		]
	)

	assert partial_output.task_outputs == [TaskOutput(**PLANNER_TASK), TaskOutput(**WRITER_TASK)]


# ------------------------------------------------------------------
# Message text
# ------------------------------------------------------------------


def test_joins_the_message_text_of_every_message_of_a_task():
	partial_output = build_partial_output(
		[
			MessageStartData(**WRITER_TASK, message_id="message_1"),
			MessageDeltaData(**WRITER_TASK, message_id="message_1", message_delta="Let me "),
			MessageDeltaData(**WRITER_TASK, message_id="message_1", message_delta="search."),
			MessageFinishData(**WRITER_TASK, message_id="message_1", message_text="Let me search."),
			MessageStartData(**WRITER_TASK, message_id="message_2"),
			MessageDeltaData(**WRITER_TASK, message_id="message_2", message_delta=" The street"),
		]
	)

	assert partial_output.task_outputs[0].message_text == "Let me search. The street"


# ------------------------------------------------------------------
# Structured output
# ------------------------------------------------------------------


def test_rebuilds_the_structured_output_fields_streamed_so_far():
	partial_output = build_partial_output(
		[
			FieldStartData(**PLANNER_TASK, field_path=["word_count"], field_kind="number"),
			FieldFinishData(
				**PLANNER_TASK, field_path=["word_count"], field_kind="number", field_value=120
			),
			FieldStartData(**PLANNER_TASK, field_path=["title"], field_kind="string"),
			FieldDeltaData(**PLANNER_TASK, field_path=["title"], field_delta="Rain at ni"),
		]
	)

	assert partial_output.task_outputs[0].structured_output == {
		"word_count": 120,
		"title": "Rain at ni",
	}


def test_leaves_out_the_fields_of_a_tool_input():
	partial_output = build_partial_output(
		[
			FieldStartData(
				**PLANNER_TASK, **SEARCH_TOOL_CALL, field_path=["query"], field_kind="string"
			),
			FieldDeltaData(
				**PLANNER_TASK, **SEARCH_TOOL_CALL, field_path=["query"], field_delta="rain"
			),
			ToolStartData(**PLANNER_TASK, **SEARCH_TOOL_CALL, tool_input={"query": "rain"}),
		]
	)

	assert partial_output.task_outputs == [TaskOutput(**PLANNER_TASK)]
