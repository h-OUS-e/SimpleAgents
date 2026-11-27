"""Identify which task of which node a graph event came from."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class TaskIdentity:
	node_name: str
	task_id: str


# Read the node and task at the root of the graph from a graph event's metadata
def read_task_identity(metadata: Mapping[str, Any]) -> TaskIdentity:
	# The checkpoint namespace lists `node_name:task_id` segments from the root down
	checkpoint_namespace = str(metadata.get("langgraph_checkpoint_ns", ""))
	root_segment = checkpoint_namespace.split("|", 1)[0]
	node_name, _, task_id = root_segment.partition(":")
	return TaskIdentity(node_name=node_name, task_id=task_id)
