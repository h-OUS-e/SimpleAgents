"""Run one node of a graph alone and print the state update it returns.

Run from the `backend/` folder with `uv run python -m scripts.run_node article planner`.
The node input is read from `scripts/node_inputs/<graph_name>/<node_name>.json` unless
`--node-input-path` names another file. An agent node calls its real model.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import TypeAdapter

from app.graphs.registry import UnknownGraphError, get_graph_definition
from app.graphs.run_context import RunContext

NODE_INPUTS_PATH = Path(__file__).resolve().parent / "node_inputs"


# Build a graph holding only this node, so the node receives a runtime as it does in a run
def build_node_graph(graph: CompiledStateGraph, node_name: str) -> CompiledStateGraph:
	graph_builder = graph.builder
	node_spec = graph_builder.nodes[node_name]

	node_graph_builder = StateGraph(
		graph_builder.state_schema,
		context_schema=graph_builder.context_schema,
		input_schema=node_spec.input_schema,
	)
	node_graph_builder.add_node(node_name, node_spec.runnable, input_schema=node_spec.input_schema)
	node_graph_builder.add_edge(START, node_name)
	node_graph_builder.add_edge(node_name, END)

	return node_graph_builder.compile()


# Read the node input from its JSON file, converted to the types of the node input schema
def read_node_input(node_input_path: Path, node_input_schema: type[Any]) -> Any:
	node_input = json.loads(node_input_path.read_text(encoding="utf-8"))
	return TypeAdapter(node_input_schema).validate_python(node_input)


# Run the node once on the node input and return the state update of the node
async def run_node(graph: CompiledStateGraph, node_name: str, node_input: Any) -> dict[str, Any]:
	node_graph = build_node_graph(graph, node_name)
	node_updates = await node_graph.ainvoke(node_input, context=RunContext(), stream_mode="updates")
	return node_updates[0][node_name]


# Read the graph name, the node name, and the optional node input path from the command line
def parse_arguments() -> argparse.Namespace:
	argument_parser = argparse.ArgumentParser(description="Run one node of a graph alone.")
	argument_parser.add_argument("graph_name", help="The name of the graph, such as article.")
	argument_parser.add_argument("node_name", help="The name of the node, such as planner.")
	argument_parser.add_argument(
		"--node-input-path",
		type=Path,
		help="The JSON file holding the node input. Defaults to the file in scripts/node_inputs.",
	)
	return argument_parser.parse_args()


if __name__ == "__main__":
	arguments = parse_arguments()

	# Load the API keys the models need, as the server does on start
	load_dotenv()

	# Find the graph and check that it has the node
	try:
		graph = get_graph_definition(arguments.graph_name).graph
	except UnknownGraphError:
		sys.exit(f"unknown graph: {arguments.graph_name}")
	node_names = list(graph.builder.nodes)
	if arguments.node_name not in node_names:
		sys.exit(f"unknown node: {arguments.node_name}. nodes: {', '.join(node_names)}")

	# Read the node input from the given file, or from the file kept for this node
	node_input_path = arguments.node_input_path or (
		NODE_INPUTS_PATH / arguments.graph_name / f"{arguments.node_name}.json"
	)
	if not node_input_path.is_file():
		sys.exit(f"node input file not found: {node_input_path}")
	node_input = read_node_input(
		node_input_path, graph.builder.nodes[arguments.node_name].input_schema
	)

	# Print model text as UTF-8 even when the output is sent to a file
	sys.stdout.reconfigure(encoding="utf-8")
	node_update = asyncio.run(run_node(graph, arguments.node_name, node_input))
	print(json.dumps(node_update, indent="  ", ensure_ascii=False, default=str))
