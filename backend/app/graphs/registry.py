"""List every graph the server can run, and build any of them by name."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Protocol

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.graphs.article.graph import ARTICLE_GRAPH_NAME, build_article_graph_definition
from app.graphs.graph_definition import GraphDefinition
from app.settings import Settings


class GraphDefinitionBuilder(Protocol):
	def __call__(
		self, settings: Settings, *, checkpointer: BaseCheckpointSaver | None = None
	) -> GraphDefinition: ...


_GRAPH_DEFINITION_BUILDERS: dict[str, GraphDefinitionBuilder] = {
	ARTICLE_GRAPH_NAME: build_article_graph_definition,
}

GRAPH_NAMES = tuple(_GRAPH_DEFINITION_BUILDERS)


class UnknownGraphError(KeyError):
	pass


# Build the graph definition with this name, keeping its checkpoints in the given checkpointer
def build_graph_definition(
	graph_name: str, settings: Settings, checkpointer: BaseCheckpointSaver | None = None
) -> GraphDefinition:
	graph_definition_builder = _GRAPH_DEFINITION_BUILDERS.get(graph_name)
	if graph_definition_builder is None:
		raise UnknownGraphError(graph_name)
	return graph_definition_builder(settings, checkpointer=checkpointer)


# Builds the graph definition with a given name, keeping its checkpoints in the given checkpointer
GraphDefinitionBuilderByName = Callable[
	[str, Settings, BaseCheckpointSaver | None], GraphDefinition
]


def build_graph_definitions(
	graph_names: Sequence[str],
	settings: Settings,
	checkpointer: BaseCheckpointSaver,
	graph_definition_builder: GraphDefinitionBuilderByName = build_graph_definition,
) -> dict[str, GraphDefinition]:
	"""Build every graph under the checkpoint policy its settings name.

	Args:
		graph_names: The graphs to build.
		settings: The settings every graph is built with, which name its checkpoint policy.
		checkpointer: Where every graph whose checkpoints are not off keeps them.
		graph_definition_builder: Builds the graph definition with a given name from the
			settings, keeping its checkpoints in the given checkpointer, or none when it is None.

	Returns:
		The graph definition of each graph, keyed by graph name, holding its checkpoint policy.
		A graph whose checkpoints are off is compiled without a checkpointer.
	"""
	graph_definitions: dict[str, GraphDefinition] = {}
	for graph_name in graph_names:
		checkpoint_policy = settings.read_checkpoint_policy(graph_name)
		graph_checkpointer = None if checkpoint_policy == "off" else checkpointer
		graph_definition = graph_definition_builder(graph_name, settings, graph_checkpointer)
		graph_definitions[graph_name] = replace(
			graph_definition, checkpoint_policy=checkpoint_policy
		)
	return graph_definitions
