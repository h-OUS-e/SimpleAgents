"""List the graph adapter of every graph that has one, and give every other graph the defaults."""

from app.server.adapters.graphs.graph_adapter import GraphAdapter

# Holds the graph adapter of each graph that needs stored data around its runs, keyed by graph name
GRAPH_ADAPTERS: dict[str, GraphAdapter] = {}

# Passes the graph input and the graph output through, for every graph without an adapter
DEFAULT_GRAPH_ADAPTER = GraphAdapter()


# Return the graph adapter of the graph with this name, or the default one when it has none
def read_graph_adapter(graph_name: str) -> GraphAdapter:
	return GRAPH_ADAPTERS.get(graph_name, DEFAULT_GRAPH_ADAPTER)
