"""Collect what every task of a run has streamed so far, as its run events pass through the run."""

from dataclasses import dataclass, field

from app.server.events import (
	FieldData,
	FieldDeltaData,
	FieldFinishData,
	FieldStartData,
	MessageDeltaData,
	RunEventData,
	TaskData,
)
from app.streaming.field_parser import (
	ParsedFieldDelta,
	ParsedFieldEvent,
	ParsedFieldFinish,
	ParsedFieldStart,
)
from app.streaming.field_tree import FieldTree, apply_parsed_field_event


@dataclass
class TaskOutput:
	"""Hold what one task has streamed so far."""

	node_name: str
	task_id: str
	# Holds the structured output fields streamed so far, an unfinished string with its text
	structured_output: FieldTree = field(default_factory=dict)
	# Holds the text of every message of the task, joined in the order it was streamed
	message_text: str = ""


@dataclass
class PartialOutput:
	"""Hold what every task of a run has streamed so far, rebuilt from the run events of the run.

	A graph adapter receives it in `adapt_graph_output`, so it can save what a cancelled or
	failed run had produced. Fields of a tool input are left out, since only the tool reads them.
	"""

	# Holds one task output per task, in the order the tasks emitted their first run event
	task_outputs: list[TaskOutput] = field(default_factory=list)

	# Add what one run event carries to the output of its task
	def apply(self, run_event_data: RunEventData) -> None:
		if not isinstance(run_event_data, TaskData):
			return
		task_output = self._find_or_add_task_output(run_event_data)

		if isinstance(run_event_data, MessageDeltaData):
			task_output.message_text += run_event_data.message_delta
		elif isinstance(run_event_data, FieldData) and run_event_data.tool_call_id is None:
			apply_parsed_field_event(
				task_output.structured_output, _read_parsed_field_event(run_event_data)
			)

	# Return the output of the task a run event belongs to, adding it on the first event of the task
	def _find_or_add_task_output(self, task_data: TaskData) -> TaskOutput:
		for task_output in self.task_outputs:
			if task_output.task_id == task_data.task_id:
				return task_output

		task_output = TaskOutput(node_name=task_data.node_name, task_id=task_data.task_id)
		self.task_outputs.append(task_output)
		return task_output


# Return the parsed field event that the data of a field event was adapted from
def _read_parsed_field_event(field_data: FieldData) -> ParsedFieldEvent:
	field_path = tuple(field_data.field_path)

	if isinstance(field_data, FieldStartData):
		return ParsedFieldStart(field_path, field_data.field_kind)
	if isinstance(field_data, FieldDeltaData):
		return ParsedFieldDelta(field_path, field_data.field_delta)
	if isinstance(field_data, FieldFinishData):
		return ParsedFieldFinish(field_path, field_data.field_kind, field_data.field_value)
	raise TypeError(f"unknown field data: {field_data!r}")
