"""List every graph the server can run, building each one the first time it is asked for."""

from collections.abc import Callable
from functools import cache

from app.graphs.article.graph import ARTICLE_GRAPH_NAME, build_article_graph_definition
from app.graphs.graph_definition import GraphDefinition

_GRAPH_DEFINITION_BUILDERS: dict[str, Callable[[], GraphDefinition]] = {
	ARTICLE_GRAPH_NAME: build_article_graph_definition,
}

GRAPH_NAMES = tuple(_GRAPH_DEFINITION_BUILDERS)


class UnknownGraphError(KeyError):
	pass


# Return the graph definition with this name, building it on first use
@cache
def get_graph_definition(graph_name: str) -> GraphDefinition:
	build_graph_definition = _GRAPH_DEFINITION_BUILDERS.get(graph_name)
	if build_graph_definition is None:
		raise UnknownGraphError(graph_name)
	return build_graph_definition()
