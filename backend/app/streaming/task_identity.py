"""Identify which task of which node a graph event came from."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Separates the `node_name:task_id` segments of a checkpoint namespace, from the root down
_NAMESPACE_SEPARATOR = "|"


@dataclass(frozen=True, slots=True)
class TaskIdentity:
	node_name: str
	task_id: str


# Split one `node_name:task_id` segment of a namespace into a task identity
def _parse_namespace_segment(namespace_segment: str) -> TaskIdentity:
	node_name, _, task_id = namespace_segment.partition(":")
	return TaskIdentity(node_name=node_name, task_id=task_id)


# Read the node and task at the root of the graph from a graph event's metadata
def read_task_identity(metadata: Mapping[str, Any]) -> TaskIdentity:
	checkpoint_namespace = str(metadata.get("langgraph_checkpoint_ns", ""))
	return _parse_namespace_segment(checkpoint_namespace.split(_NAMESPACE_SEPARATOR, 1)[0])


# Read the node and task at the root of the graph from a graph event's namespace
def read_namespace_task_identity(namespace: Sequence[str]) -> TaskIdentity:
	return _parse_namespace_segment(namespace[0] if namespace else "")
