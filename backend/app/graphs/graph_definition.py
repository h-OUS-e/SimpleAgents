"""Describe a graph so the server can run it without knowing what it does."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel

from app.settings import CheckpointPolicy


@dataclass(frozen=True)
class GraphDefinition:
	graph_name: str
	graph: CompiledStateGraph
	# Validates the `graph_input` of a `run-create` client event
	graph_input_schema: type[BaseModel]
	# Picks what the `run-finish` server event reports from the final graph state
	build_graph_output: Callable[[dict[str, Any]], dict[str, Any]]
	# Names which checkpoints stay when a run ends, which the server sets from the settings
	checkpoint_policy: CheckpointPolicy = "keep_all"
