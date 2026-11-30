"""List every graph the server can run, and build any of them by name."""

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
