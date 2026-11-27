"""Turn graph events into the data of server events."""

from dataclasses import dataclass, field
from typing import Any

from langgraph.stream import ProtocolEvent

from app.events import (
	FieldDeltaData,
	FieldFinishData,
	FieldStartData,
	MessageDeltaData,
	MessageFinishData,
	MessageStartData,
	NodeFinishData,
	NodeStartData,
	RunEventData,
)
from app.streaming.field_parser import ParsedFieldDelta, ParsedFieldFinish, ParsedFieldStart
from app.streaming.field_transformer import STRUCTURED_OUTPUT_CHANNEL, StructuredOutputPayload
from app.streaming.task_identity import TaskIdentity, read_task_identity
from app.streaming.task_transformer import TASK_CHANNEL, TaskPayload

_STRUCTURED_OUTPUT_METHOD = f"custom:{STRUCTURED_OUTPUT_CHANNEL}"
_TASK_METHOD = f"custom:{TASK_CHANNEL}"


@dataclass(slots=True)
class _OpenMessage:
	task_identity: TaskIdentity
	message_id: str
	has_started: bool = False
	text_parts: list[str] = field(default_factory=list)


class GraphEventAdapter:
	"""Turn the graph events of one run into server event data, in order.

	Plain text from a model becomes message events, parsed structured output becomes
	field events, and root tasks become node events. Every other graph event is dropped.
	"""

	def __init__(self) -> None:
		self._open_messages: dict[str, _OpenMessage] = {}

	# Return the server event data that one graph event produces
	def adapt(self, graph_event: ProtocolEvent) -> list[RunEventData]:
		method = graph_event["method"]
		graph_event_data = graph_event["params"]["data"]

		if method == "messages":
			return self._adapt_message_event(*graph_event_data)
		if method == _STRUCTURED_OUTPUT_METHOD:
			return [self._adapt_structured_output(graph_event_data)]
		if method == _TASK_METHOD:
			return self._adapt_task(graph_event_data)
		return []

	# ------------------------------------------------------------------
	# Messages
	# ------------------------------------------------------------------

	# Turn the text of a model call into message events, starting at its first text
	def _adapt_message_event(
		self, message_event: Any, metadata: dict[str, Any]
	) -> list[RunEventData]:
		# Skip whole messages, which arrive as message objects after a node finishes
		if not isinstance(message_event, dict):
			return []

		model_run_id = str(metadata.get("run_id", ""))
		message_event_type = message_event.get("event")

		if message_event_type == "message-start":
			if message_event.get("role") == "ai":
				self._open_messages[model_run_id] = _OpenMessage(
					task_identity=read_task_identity(metadata),
					message_id=str(message_event.get("id", model_run_id)),
				)
			return []

		open_message = self._open_messages.get(model_run_id)
		if open_message is None:
			return []

		if message_event_type == "content-block-delta":
			delta = message_event["delta"]
			if delta.get("type") != "text-delta" or not delta.get("text"):
				return []
			return self._adapt_text_delta(open_message, delta["text"])

		if message_event_type == "message-finish":
			del self._open_messages[model_run_id]
			if not open_message.has_started:
				return []
			return [
				MessageFinishData(
					node_name=open_message.task_identity.node_name,
					task_id=open_message.task_identity.task_id,
					message_id=open_message.message_id,
					message_text="".join(open_message.text_parts),
				)
			]

		return []

	# Emit a message delta, preceded by the message start when this is its first text
	def _adapt_text_delta(
		self, open_message: _OpenMessage, message_delta: str
	) -> list[RunEventData]:
		task_identity = open_message.task_identity
		server_event_data: list[RunEventData] = []

		if not open_message.has_started:
			open_message.has_started = True
			server_event_data.append(
				MessageStartData(
					node_name=task_identity.node_name,
					task_id=task_identity.task_id,
					message_id=open_message.message_id,
				)
			)

		open_message.text_parts.append(message_delta)
		server_event_data.append(
			MessageDeltaData(
				node_name=task_identity.node_name,
				task_id=task_identity.task_id,
				message_id=open_message.message_id,
				message_delta=message_delta,
			)
		)
		return server_event_data

	# ------------------------------------------------------------------
	# Structured output and tasks
	# ------------------------------------------------------------------

	# Turn one parsed field event into the data of the matching field event
	def _adapt_structured_output(self, payload: StructuredOutputPayload) -> RunEventData:
		node_name = payload.task_identity.node_name
		task_id = payload.task_identity.task_id
		parsed_field_event = payload.parsed_field_event
		field_path = list(parsed_field_event.field_path)

		if isinstance(parsed_field_event, ParsedFieldStart):
			return FieldStartData(
				node_name=node_name,
				task_id=task_id,
				field_path=field_path,
				field_kind=parsed_field_event.field_kind,
			)
		if isinstance(parsed_field_event, ParsedFieldDelta):
			return FieldDeltaData(
				node_name=node_name,
				task_id=task_id,
				field_path=field_path,
				field_delta=parsed_field_event.field_delta,
			)
		if isinstance(parsed_field_event, ParsedFieldFinish):
			return FieldFinishData(
				node_name=node_name,
				task_id=task_id,
				field_path=field_path,
				field_kind=parsed_field_event.field_kind,
				field_value=parsed_field_event.field_value,
			)
		raise TypeError(f"unknown parsed field event: {parsed_field_event!r}")

	# Turn the start or finish of a root task into a node event
	def _adapt_task(self, payload: TaskPayload) -> list[RunEventData]:
		node_name = payload.task_identity.node_name
		task_id = payload.task_identity.task_id

		if payload.task_status == "start":
			return [
				NodeStartData(node_name=node_name, task_id=task_id, task_input=payload.task_input)
			]
		if payload.task_status == "finish":
			return [NodeFinishData(node_name=node_name, task_id=task_id)]

		# A failed task ends the run, which reports the failure as a run error
		return []
