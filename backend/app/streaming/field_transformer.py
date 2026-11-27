"""Publish parsed field events for the structured output of agents while it is generated.

Structured output reaches the stream in one of two forms, depending on the strategy
`create_agent` picked for the model: the arguments of a tool call named after the schema,
or the text of the message itself. Both are fed to a field parser here, and the content
block events they came from are removed from the stream so nothing reads them as text.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from langgraph.stream import ProtocolEvent, StreamChannel, StreamTransformer

from app.streaming.field_parser import FieldParser, ParsedFieldEvent
from app.streaming.task_identity import TaskIdentity, read_task_identity

STRUCTURED_OUTPUT_CHANNEL = "structured_output"

_JSON_WHITESPACE = " \t\n\r"


@dataclass(frozen=True, slots=True)
class StructuredOutputPayload:
	task_identity: TaskIdentity
	parsed_field_event: ParsedFieldEvent


class _BlockRole(Enum):
	# A text block whose first visible character has not arrived yet
	UNDECIDED = auto()
	STRUCTURED_OUTPUT = auto()
	PLAIN_TEXT = auto()


@dataclass(slots=True)
class _ContentBlock:
	block_role: _BlockRole
	field_parser: FieldParser = field(default_factory=FieldParser)
	held_whitespace: str = ""
	has_parsed_text: bool = False


@dataclass(slots=True)
class _ModelCall:
	task_identity: TaskIdentity
	content_blocks: dict[int, _ContentBlock] = field(default_factory=dict)


class FieldTransformer(StreamTransformer):
	"""Feed the structured output of each model call to a field parser.

	Args:
		scope: The namespace LangGraph builds this transformer for.
		structured_output_tool_names: The structured output tool name of each agent that
			has a structured output schema, keyed by agent name.
	"""

	required_stream_modes = ("messages",)

	def __init__(
		self,
		scope: tuple[str, ...],
		structured_output_tool_names: Mapping[str, str],
	) -> None:
		super().__init__(scope)
		self._structured_output_tool_names = structured_output_tool_names
		self._channel: StreamChannel[StructuredOutputPayload] = StreamChannel(
			STRUCTURED_OUTPUT_CHANNEL
		)
		self._model_calls: dict[str, _ModelCall] = {}

	def init(self) -> dict[str, Any]:
		return {STRUCTURED_OUTPUT_CHANNEL: self._channel}

	# Parse structured output content and return False to remove its event from the stream
	def process(self, event: ProtocolEvent) -> bool:
		# Skip events seen by a transformer copy that LangGraph made for a subgraph
		if self.scope or event["method"] != "messages":
			return True

		# Skip whole messages and model calls of agents without structured output
		message_event, metadata = event["params"]["data"]
		tool_name = self._structured_output_tool_names.get(metadata.get("lc_agent_name"))
		if tool_name is None or not isinstance(message_event, dict):
			return True

		model_run_id = str(metadata.get("run_id", ""))
		message_event_type = message_event.get("event")

		if message_event_type == "message-start":
			self._model_calls[model_run_id] = _ModelCall(read_task_identity(metadata))
			return True
		if message_event_type == "message-finish":
			self._model_calls.pop(model_run_id, None)
			return True

		model_call = self._model_calls.get(model_run_id)
		if model_call is None:
			return True

		if message_event_type == "content-block-start":
			return self._start_content_block(model_call, message_event, tool_name)
		if message_event_type == "content-block-delta":
			return self._read_content_block_delta(model_call, message_event)
		if message_event_type == "content-block-finish":
			return self._finish_content_block(model_call, message_event)
		return True

	# ------------------------------------------------------------------
	# Content blocks
	# ------------------------------------------------------------------

	# Decide what a new content block holds and return whether its event stays in the stream
	def _start_content_block(
		self, model_call: _ModelCall, message_event: dict[str, Any], tool_name: str
	) -> bool:
		content = message_event["content"]
		content_type = content.get("type")

		# A tool call named after the schema carries the structured output as its arguments
		if content_type in ("tool_call_chunk", "tool_call") and content.get("name") == tool_name:
			content_block = _ContentBlock(_BlockRole.STRUCTURED_OUTPUT)
			model_call.content_blocks[message_event["index"]] = content_block
			initial_arguments = content.get("args")
			if isinstance(initial_arguments, str):
				self._parse(model_call, content_block, initial_arguments)
			return False

		# A text block is structured output only when it turns out to hold a JSON object
		if content_type == "text":
			content_block = _ContentBlock(_BlockRole.UNDECIDED)
			model_call.content_blocks[message_event["index"]] = content_block
			self._read_undecided_text(model_call, content_block, content.get("text") or "")
			return content_block.block_role is _BlockRole.PLAIN_TEXT

		return True

	# Feed a delta to the parser of its block and return whether its event stays in the stream
	def _read_content_block_delta(
		self, model_call: _ModelCall, message_event: dict[str, Any]
	) -> bool:
		content_block = model_call.content_blocks.get(message_event["index"])
		if content_block is None or content_block.block_role is _BlockRole.PLAIN_TEXT:
			return True

		delta = message_event["delta"]
		delta_type = delta.get("type")

		if content_block.block_role is _BlockRole.STRUCTURED_OUTPUT:
			delta_text = delta.get("args") if delta_type == "tool-call-delta" else delta.get("text")
			self._parse(model_call, content_block, delta_text or "")
			return False

		if delta_type != "text-delta":
			return True

		# Give held whitespace back to the delta when the block turns out to be plain text
		held_whitespace = content_block.held_whitespace
		self._read_undecided_text(model_call, content_block, delta.get("text") or "")
		if content_block.block_role is _BlockRole.PLAIN_TEXT:
			delta["text"] = held_whitespace + (delta.get("text") or "")
			return True
		return False

	# Close the parser of a finished block and return whether its event stays in the stream
	def _finish_content_block(self, model_call: _ModelCall, message_event: dict[str, Any]) -> bool:
		content_block = model_call.content_blocks.pop(message_event["index"], None)
		if content_block is None or content_block.block_role is _BlockRole.PLAIN_TEXT:
			return True
		if content_block.block_role is _BlockRole.UNDECIDED:
			return False

		# Parse the complete arguments when the model sent them without any deltas
		complete_arguments = message_event["content"].get("args")
		if not content_block.has_parsed_text and isinstance(complete_arguments, dict):
			self._parse(model_call, content_block, json.dumps(complete_arguments))

		self._publish(model_call, content_block.field_parser.close())
		return False

	# ------------------------------------------------------------------
	# Parsing
	# ------------------------------------------------------------------

	# Hold leading whitespace until the first visible character shows what the block holds
	def _read_undecided_text(
		self, model_call: _ModelCall, content_block: _ContentBlock, text: str
	) -> None:
		text_so_far = content_block.held_whitespace + text
		visible_text = text_so_far.lstrip(_JSON_WHITESPACE)

		if not visible_text:
			content_block.held_whitespace = text_so_far
			return

		content_block.held_whitespace = ""
		if visible_text[0] == "{":
			content_block.block_role = _BlockRole.STRUCTURED_OUTPUT
			self._parse(model_call, content_block, text_so_far)
		else:
			content_block.block_role = _BlockRole.PLAIN_TEXT

	# Feed text to the parser of a block and publish the parsed field events it produces
	def _parse(self, model_call: _ModelCall, content_block: _ContentBlock, text: str) -> None:
		if not text:
			return
		content_block.has_parsed_text = True
		self._publish(model_call, content_block.field_parser.feed(text))

	# Push each parsed field event onto the channel with the task it came from
	def _publish(self, model_call: _ModelCall, parsed_field_events: list[ParsedFieldEvent]) -> None:
		for parsed_field_event in parsed_field_events:
			self._channel.push(
				StructuredOutputPayload(model_call.task_identity, parsed_field_event)
			)
