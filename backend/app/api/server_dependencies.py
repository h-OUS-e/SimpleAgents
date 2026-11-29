"""Define what the api layer needs for as long as the server runs."""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.graphs.graph_definition import GraphDefinition
from app.run_history import RunHistory


@dataclass(frozen=True)
class ServerDependencies:
	# Holds every graph the server can run, keyed by graph name
	graph_definitions: Mapping[str, GraphDefinition]
	run_history: RunHistory
	# Keeps the checkpoints of every graph, so a deleted thread loses its checkpoints too
	checkpointer: BaseCheckpointSaver


# Opens the server dependencies when the server starts and releases them when it stops
ServerDependenciesOpener = Callable[[], AbstractAsyncContextManager[ServerDependencies]]
