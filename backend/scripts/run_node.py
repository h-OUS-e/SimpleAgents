"""Run one node of a graph alone, printing its run events and then the state after it.

Run from the `backend/` folder with `uv run python -m scripts.run_node article planner`.
The node input is read from `scripts/node_inputs/<graph_name>/<node_name>.json` unless
`--node-input-path` names another file. The settings are read from `config.toml` unless
`--settings-path` names another file. An agent node calls its real model.

The ports of the node are fakes loaded from the "$ports" key of the node input file, so the
node reads the same data on every run and needs no database.

Each run event is printed as it arrives, as the JSON text a connection would send. The state
after the node follows, then what the node saved through its fake ports, such as its files.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import TypeAdapter

from app.graphs.registry import GRAPH_NAMES, UnknownGraphError, build_graph_definition
from app.graphs.run_context import RunContext
from app.ports.fakes.fake_port_error import FakePortDataError
from app.ports.fakes.registry import build_fake_run_context, describe_fake_saved_data
from app.ports.missing_port import MissingPortError
from app.server.adapters.graph_event_adapter import GraphEventAdapter
from app.server.events import build_run_event
from app.settings import DEFAULT_SETTINGS_PATH, load_settings

NODE_INPUTS_PATH = Path(__file__).resolve().parent / "node_inputs"

# Names the key of a node input file that holds the data of its fake ports
PORTS_KEY = "$ports"

# Names the run in every printed run event, since no client event supplies a run id here
RUN_ID = UUID(int=0)


# Build a graph holding only this node, compiled with the stream transformers of its graph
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

	return node_graph_builder.compile(transformers=graph.stream_transformers)


def read_node_input(node_input_path: Path, node_input_schema: type[Any]) -> tuple[Any, RunContext]:
	"""Read a node input file into the node input and the run context of its fake ports.

	Args:
		node_input_path: The JSON file holding the node input, and the port data under "$ports".
		node_input_schema: The input schema of the node, which the node input is converted to.

	Returns:
		The node input, and the run context whose ports are loaded from "$ports".

	Raises:
		FakePortDataError: The port data names a port without a fake, or cannot be loaded.
	"""
	node_input = json.loads(node_input_path.read_text(encoding="utf-8"))

	# Take the port data out of the node input, which the node input schema does not declare
	port_data_by_port_name = node_input.pop(PORTS_KEY, {})
	run_context = build_fake_run_context(port_data_by_port_name, node_input_path)

	return TypeAdapter(node_input_schema).validate_python(node_input), run_context


# Run the node once, print each run event as it arrives, and return the state after the node
async def run_node(
	graph: CompiledStateGraph, node_name: str, node_input: Any, run_context: RunContext
) -> dict[str, Any]:
	node_graph = build_node_graph(graph, node_name)
	graph_event_adapter = GraphEventAdapter()
	sequence = 0

	# Stream the graph events of the node the way a run streams those of its graph
	graph_event_stream = await node_graph.astream_events(
		node_input, version="v3", context=run_context
	)

	# Adapt each graph event and print the run events as the JSON text a connection sends
	async with graph_event_stream:
		async for graph_event in graph_event_stream:
			for run_event_data in graph_event_adapter.adapt(graph_event):
				sequence += 1
				run_event = build_run_event(RUN_ID, sequence, run_event_data)
				print(run_event.model_dump_json(), flush=True)
		final_state = await graph_event_stream.output()

	return final_state


# Read the graph name, the node name, and the optional file paths from the command line
def parse_arguments() -> argparse.Namespace:
	argument_parser = argparse.ArgumentParser(description="Run one node of a graph alone.")
	argument_parser.add_argument("graph_name", help="The name of the graph, such as article.")
	argument_parser.add_argument("node_name", help="The name of the node, such as planner.")
	argument_parser.add_argument(
		"--node-input-path",
		type=Path,
		help="The JSON file holding the node input. Defaults to the file in scripts/node_inputs.",
	)
	argument_parser.add_argument(
		"--settings-path",
		type=Path,
		default=DEFAULT_SETTINGS_PATH,
		help="The TOML file holding the settings. Defaults to backend/config.toml.",
	)
	return argument_parser.parse_args()


if __name__ == "__main__":
	arguments = parse_arguments()

	# Load the API keys the models need and the settings, as the server does on start
	load_dotenv()
	settings = load_settings(arguments.settings_path)
	settings.check_graph_names(GRAPH_NAMES)

	# Find the graph and check that it has the node
	try:
		graph = build_graph_definition(arguments.graph_name, settings).graph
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
	try:
		node_input, run_context = read_node_input(
			node_input_path, graph.builder.nodes[arguments.node_name].input_schema
		)
	except FakePortDataError as fake_port_data_error:
		sys.exit(str(fake_port_data_error))

	# Print model text as UTF-8 even when the output is sent to a file
	sys.stdout.reconfigure(encoding="utf-8")
	try:
		final_state = asyncio.run(run_node(graph, arguments.node_name, node_input, run_context))
	except MissingPortError as missing_port_error:
		sys.exit(str(missing_port_error))
	print(json.dumps(final_state, indent="  ", ensure_ascii=False, default=str))

	# Print what the node saved through its fake ports, such as the id, type and size of each file
	fake_saved_data = describe_fake_saved_data(run_context)
	if fake_saved_data:
		print(json.dumps(fake_saved_data, indent="  ", ensure_ascii=False))
