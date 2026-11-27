"""Publish the start and finish of every root task as graph events.

LangGraph removes its own `tasks` events from the stream that callers read, so this
transformer republishes the root ones on a channel of its own.
"""

from dataclasses import dataclass
from typing import Any, Literal

from langgraph.stream import ProtocolEvent, StreamChannel, StreamTransformer
from pydantic_core import to_jsonable_python

from app.streaming.task_identity import TaskIdentity

TASK_CHANNEL = "root_tasks"

# Marks a task that `Send` started, which LangGraph names only in a private constant
_SEND_TRIGGER = "__pregel_push"


@dataclass(frozen=True, slots=True)
class TaskPayload:
	task_identity: TaskIdentity
	task_status: Literal["start", "finish", "error"]
	# Holds the input of a task that `Send` started, which is how parallel tasks differ
	task_input: dict[str, Any] | None = None


class TaskTransformer(StreamTransformer):
	required_stream_modes = ("tasks",)

	def __init__(self, scope: tuple[str, ...] = ()) -> None:
		super().__init__(scope)
		self._channel: StreamChannel[TaskPayload] = StreamChannel(TASK_CHANNEL)

	def init(self) -> dict[str, Any]:
		return {TASK_CHANNEL: self._channel}

	# Publish a task payload for each task event that belongs to the root graph
	def process(self, event: ProtocolEvent) -> bool:
		# Skip events seen by a transformer copy that LangGraph made for a subgraph
		if self.scope or event["method"] != "tasks" or event["params"]["namespace"]:
			return True

		task = event["params"]["data"]
		task_identity = TaskIdentity(node_name=task["name"], task_id=task["id"])

		# A task event without a result marks the start of the task
		if "result" not in task:
			self._channel.push(TaskPayload(task_identity, "start", self._read_sent_input(task)))
		elif task.get("error"):
			self._channel.push(TaskPayload(task_identity, "error"))
		else:
			self._channel.push(TaskPayload(task_identity, "finish"))
		return True

	# Return the input of a task that `Send` started, in a form that can be sent as JSON
	def _read_sent_input(self, task: dict[str, Any]) -> dict[str, Any] | None:
		task_input = task.get("input")
		if _SEND_TRIGGER not in task.get("triggers", ()) or not isinstance(task_input, dict):
			return None
		return to_jsonable_python(task_input, fallback=str)
