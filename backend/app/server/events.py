"""Define every client event and server event that travels over the connection.

Rules for adding or changing an event:
1. `type` is `subject-word` in kebab case, and the subject is a CONTEXT.md term.
2. Server events use only `start`, `delta`, `finish`, `error`. Client events use a command verb.
3. Each `type` has exactly one event model, and every model lives in this file.
4. An existing `type` only gains optional fields in `data`. Any other change is a new `type`.
5. After any change, run `scripts.export_event_schema`, whose header names the frontend command.
"""

from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.streaming.field_parser import FieldKind, FieldValue
from app.tools.tool_call_caption import ToolCallCaption


class EventModel(BaseModel):
	# Mark fields with defaults as required in the exported schema, since they are always sent
	model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


class EmptyData(EventModel):
	pass


# ------------------------------------------------------------------
# Client events
# ------------------------------------------------------------------


class RunCreateData(EventModel):
	graph_name: str
	thread_id: UUID
	graph_input: dict[str, Any]


class RunCreateEvent(EventModel):
	type: Literal["run-create"] = "run-create"
	run_id: UUID
	data: RunCreateData


class RunCancelEvent(EventModel):
	type: Literal["run-cancel"] = "run-cancel"
	run_id: UUID
	data: EmptyData = Field(default_factory=EmptyData)


class RunSteerData(EventModel):
	steer_text: str


class RunSteerEvent(EventModel):
	type: Literal["run-steer"] = "run-steer"
	run_id: UUID
	data: RunSteerData


class RunHoldEvent(EventModel):
	type: Literal["run-hold"] = "run-hold"
	run_id: UUID
	data: EmptyData = Field(default_factory=EmptyData)


class RunReplayData(EventModel):
	after_sequence: int


class RunReplayEvent(EventModel):
	type: Literal["run-replay"] = "run-replay"
	run_id: UUID
	data: RunReplayData


class ConnectionAuthenticateData(EventModel):
	# Holds the access token of the signed-in user, which names who the connection acts for
	access_token: str


class ConnectionAuthenticateEvent(EventModel):
	type: Literal["connection-authenticate"] = "connection-authenticate"
	data: ConnectionAuthenticateData


ClientEvent = Annotated[
	RunCreateEvent
	| RunCancelEvent
	| RunSteerEvent
	| RunHoldEvent
	| RunReplayEvent
	| ConnectionAuthenticateEvent,
	Field(discriminator="type"),
]
client_event_validator: TypeAdapter[ClientEvent] = TypeAdapter(ClientEvent)


# ------------------------------------------------------------------
# Server event data
# ------------------------------------------------------------------


class RunStartData(EventModel):
	graph_name: str
	thread_id: UUID


class RunFinishData(EventModel):
	run_status: Literal["completed", "cancelled"]
	graph_output: dict[str, Any] | None


class RunErrorData(EventModel):
	error_message: str


class TaskData(EventModel):
	node_name: str
	task_id: str


class NodeStartData(TaskData):
	# Holds the input of a task that `Send` started, which is how parallel tasks differ
	task_input: dict[str, Any] | None = None


class NodeFinishData(TaskData):
	pass


class MessageStartData(TaskData):
	message_id: str


class MessageDeltaData(TaskData):
	message_id: str
	message_delta: str


class MessageFinishData(TaskData):
	message_id: str
	message_text: str


class FieldData(TaskData):
	field_path: list[str | int]
	# Name the tool call whose tool input holds the field, or None for a structured output field
	tool_call_id: str | None = None
	tool_name: str | None = None


class FieldStartData(FieldData):
	field_kind: FieldKind


class FieldDeltaData(FieldData):
	field_delta: str


class FieldFinishData(FieldData):
	field_kind: FieldKind
	field_value: FieldValue


class ToolCallData(TaskData):
	tool_call_id: str
	tool_name: str


class ToolStartData(ToolCallData):
	# Holds the complete tool input, without the tool call caption argument
	tool_input: dict[str, Any]
	tool_call_caption: ToolCallCaption | None = None


class ToolFinishData(ToolCallData):
	# Holds what the tool returned for the frontend, apart from the text the agent reads
	tool_artifact: dict[str, Any] | None = None


class ToolErrorData(ToolCallData):
	error_message: str


class ConnectionErrorData(EventModel):
	error_message: str


# ------------------------------------------------------------------
# Server events
# ------------------------------------------------------------------


class RunEventModel(EventModel):
	run_id: UUID
	sequence: int


class RunStartEvent(RunEventModel):
	type: Literal["run-start"] = "run-start"
	data: RunStartData


class RunFinishEvent(RunEventModel):
	type: Literal["run-finish"] = "run-finish"
	data: RunFinishData


class RunErrorEvent(RunEventModel):
	type: Literal["run-error"] = "run-error"
	data: RunErrorData


class NodeStartEvent(RunEventModel):
	type: Literal["node-start"] = "node-start"
	data: NodeStartData


class NodeFinishEvent(RunEventModel):
	type: Literal["node-finish"] = "node-finish"
	data: NodeFinishData


class MessageStartEvent(RunEventModel):
	type: Literal["message-start"] = "message-start"
	data: MessageStartData


class MessageDeltaEvent(RunEventModel):
	type: Literal["message-delta"] = "message-delta"
	data: MessageDeltaData


class MessageFinishEvent(RunEventModel):
	type: Literal["message-finish"] = "message-finish"
	data: MessageFinishData


class FieldStartEvent(RunEventModel):
	type: Literal["field-start"] = "field-start"
	data: FieldStartData


class FieldDeltaEvent(RunEventModel):
	type: Literal["field-delta"] = "field-delta"
	data: FieldDeltaData


class FieldFinishEvent(RunEventModel):
	type: Literal["field-finish"] = "field-finish"
	data: FieldFinishData


class ToolStartEvent(RunEventModel):
	type: Literal["tool-start"] = "tool-start"
	data: ToolStartData


class ToolFinishEvent(RunEventModel):
	type: Literal["tool-finish"] = "tool-finish"
	data: ToolFinishData


class ToolErrorEvent(RunEventModel):
	type: Literal["tool-error"] = "tool-error"
	data: ToolErrorData


class ConnectionErrorEvent(EventModel):
	type: Literal["connection-error"] = "connection-error"
	run_id: UUID | None = None
	data: ConnectionErrorData


RunEvent = (
	RunStartEvent
	| RunFinishEvent
	| RunErrorEvent
	| NodeStartEvent
	| NodeFinishEvent
	| MessageStartEvent
	| MessageDeltaEvent
	| MessageFinishEvent
	| FieldStartEvent
	| FieldDeltaEvent
	| FieldFinishEvent
	| ToolStartEvent
	| ToolFinishEvent
	| ToolErrorEvent
)
RunEventData = (
	RunStartData
	| RunFinishData
	| RunErrorData
	| NodeStartData
	| NodeFinishData
	| MessageStartData
	| MessageDeltaData
	| MessageFinishData
	| FieldStartData
	| FieldDeltaData
	| FieldFinishData
	| ToolStartData
	| ToolFinishData
	| ToolErrorData
)
ServerEvent = Annotated[RunEvent | ConnectionErrorEvent, Field(discriminator="type")]


_RUN_EVENT_MODEL_BY_DATA: dict[type[EventModel], type[RunEventModel]] = {
	run_event_model.model_fields["data"].annotation: run_event_model
	for run_event_model in get_args(RunEvent)
}


# Wrap event data in the run event model that belongs to it
def build_run_event(run_id: UUID, sequence: int, data: RunEventData) -> RunEvent:
	run_event_model = _RUN_EVENT_MODEL_BY_DATA[type(data)]
	return run_event_model(run_id=run_id, sequence=sequence, data=data)
