"""Publish the start, finish, and error of every tool call as graph events.

LangGraph reports tool calls on its `tools` stream mode without the root task they belong
to or a tool call caption, so this transformer republishes them with both.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.messages import ToolMessage
from langgraph.stream import ProtocolEvent, StreamChannel, StreamTransformer
from pydantic_core import to_jsonable_python

from app.streaming.task_identity import TaskIdentity, read_namespace_task_identity
from app.streaming.tool_call_identity import ToolCallIdentity
from app.tools.tool_call_caption import (
	TOOL_CALL_CAPTION_ARGUMENT,
	ToolCallCaption,
	choose_tool_call_caption,
)

TOOL_CALL_CHANNEL = "tool_calls"


@dataclass(frozen=True, slots=True)
class ToolCallPayload:
	task_identity: TaskIdentity
	tool_call_identity: ToolCallIdentity
	tool_call_status: Literal["start", "finish", "error"]
	# Holds what a started tool call was given, without the tool call caption argument
	tool_input: dict[str, Any] | None = None
	tool_call_caption: ToolCallCaption | None = None
	# Holds what a finished tool call returned for the frontend, apart from the text the agent reads
	tool_artifact: dict[str, Any] | None = None
	error_message: str | None = None


class ToolTransformer(StreamTransformer):
	"""Republish each tool call of an agent with its root task and its tool call caption.

	Args:
		scope: The namespace LangGraph builds this transformer for.
		tool_call_captions: The captions a call to each tool picks from when the model
			writes none, keyed by tool name.
	"""

	required_stream_modes = ("tools",)

	def __init__(
		self,
		scope: tuple[str, ...],
		tool_call_captions: Mapping[str, Sequence[ToolCallCaption]],
	) -> None:
		super().__init__(scope)
		self._tool_call_captions = tool_call_captions
		self._channel: StreamChannel[ToolCallPayload] = StreamChannel(TOOL_CALL_CHANNEL)
		# Remembers each tool call in progress, since only its start names the tool
		self._tool_call_identities: dict[str, ToolCallIdentity] = {}

	def init(self) -> dict[str, Any]:
		return {TOOL_CALL_CHANNEL: self._channel}

	# Publish a tool call payload for each tool event that came from inside a root task
	def process(self, event: ProtocolEvent) -> bool:
		# Skip events seen by a transformer copy that LangGraph made for a subgraph
		if self.scope or event["method"] != "tools":
			return True

		# Skip a tool called outside every node, which has no root task to belong to
		namespace = event["params"]["namespace"]
		if not namespace:
			return True

		task_identity = read_namespace_task_identity(namespace)
		tool_event = event["params"]["data"]
		tool_event_type = tool_event.get("event")
		tool_call_id = str(tool_event.get("tool_call_id", ""))

		if tool_event_type == "tool-started":
			self._publish_start(task_identity, tool_call_id, tool_event)
			return True

		# Skip the finish or error of a tool call whose start was never seen
		tool_call_identity = self._tool_call_identities.get(tool_call_id)
		if tool_call_identity is None:
			return True

		if tool_event_type == "tool-finished":
			del self._tool_call_identities[tool_call_id]
			self._channel.push(
				ToolCallPayload(
					task_identity,
					tool_call_identity,
					"finish",
					tool_artifact=self._read_tool_artifact(tool_call_identity, tool_event),
				)
			)
		elif tool_event_type == "tool-error":
			del self._tool_call_identities[tool_call_id]
			self._channel.push(
				ToolCallPayload(
					task_identity,
					tool_call_identity,
					"error",
					error_message=str(tool_event.get("message", "")),
				)
			)
		return True

	# Publish the start of a tool call with its caption and the tool input left without it
	def _publish_start(
		self, task_identity: TaskIdentity, tool_call_id: str, tool_event: dict[str, Any]
	) -> None:
		tool_call_identity = ToolCallIdentity(
			tool_call_id=tool_call_id, tool_name=str(tool_event.get("tool_name", ""))
		)
		self._tool_call_identities[tool_call_id] = tool_call_identity

		# Choose the caption before the argument that may hold it is taken out of the tool input
		tool_input = tool_event.get("input")
		tool_input = tool_input if isinstance(tool_input, dict) else {}
		tool_call_caption = choose_tool_call_caption(
			tool_input, self._tool_call_captions.get(tool_call_identity.tool_name, ())
		)
		tool_input = {
			argument_name: argument_value
			for argument_name, argument_value in tool_input.items()
			if argument_name != TOOL_CALL_CAPTION_ARGUMENT
		}

		self._channel.push(
			ToolCallPayload(
				task_identity,
				tool_call_identity,
				"start",
				tool_input=to_jsonable_python(tool_input, fallback=str),
				tool_call_caption=tool_call_caption,
			)
		)

	# Return the tool artifact of a finished tool call in a form that can be sent as JSON
	def _read_tool_artifact(
		self, tool_call_identity: ToolCallIdentity, tool_event: dict[str, Any]
	) -> dict[str, Any] | None:
		tool_output = tool_event.get("output")
		tool_artifact = tool_output.artifact if isinstance(tool_output, ToolMessage) else None
		if tool_artifact is None:
			return None

		if not isinstance(tool_artifact, dict):
			raise TypeError(
				f"the tool artifact of {tool_call_identity.tool_name} must be a dict, "
				f"not {type(tool_artifact).__name__}"
			)
		return to_jsonable_python(tool_artifact, fallback=str)
