"""Run one node alone as `scripts.run_node` does, with fake ports from its node input file."""

import json
import re
from dataclasses import fields
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from app.graphs.run_context import RunContext
from app.ports.fakes.fake_port_error import FakePortDataError
from app.ports.fakes.registry import FAKE_PORTS, MissingPort, describe_fake_saved_data
from app.ports.missing_port import MissingPortError
from scripts.run_node import NODE_INPUTS_PATH, PORTS_KEY, read_node_input, run_node
from tests.automated.article_client import (
	build_fake_article_graph_definition,
	create_planner_model,
	create_writer_model,
)
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.file_note_graph import (
	NOTE_CONTENT_TYPE,
	NOTE_FILE_NAME,
	NOTE_WRITER_AGENT_NAME,
	SAVE_NOTE_NODE_NAME,
	SAVE_NOTE_TOOL_NAME,
	build_file_note_agent_graph_definition,
	build_file_note_graph_definition,
)

NOTE_TEXT = "Rain at night"
STARTING_FILE_ID = UUID(int=301)

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Write a node input file in a folder of its own and return its path
def write_node_input_file(tmp_path: Path, node_input: dict[str, Any]) -> Path:
	node_input_path = tmp_path / "save_note.json"
	node_input_path.write_text(json.dumps(node_input), encoding="utf-8")
	return node_input_path


# Read a node input file for one node of a graph, the way the script does
def read_graph_node_input(
	graph: CompiledStateGraph, node_name: str, node_input_path: Path
) -> tuple[Any, RunContext]:
	return read_node_input(node_input_path, graph.builder.nodes[node_name].input_schema)


# ------------------------------------------------------------------
# File storage
# ------------------------------------------------------------------


async def test_a_node_saves_a_file_through_the_fake_file_storage(tmp_path: Path):
	graph = build_file_note_graph_definition(InMemorySaver()).graph
	node_input_path = write_node_input_file(
		tmp_path, {"note_text": NOTE_TEXT, PORTS_KEY: {"file_storage": {"files": []}}}
	)

	node_input, run_context = read_graph_node_input(graph, SAVE_NOTE_NODE_NAME, node_input_path)
	final_state = await run_node(graph, SAVE_NOTE_NODE_NAME, node_input, run_context)

	# The node read back what it saved, and the script can describe the saved file
	assert final_state["read_note_text"] == NOTE_TEXT
	assert describe_fake_saved_data(run_context) == {
		"file_storage": {
			"saved_files": [
				{
					"file_id": final_state["file_id"],
					"content_type": NOTE_CONTENT_TYPE,
					"byte_size": len(NOTE_TEXT.encode()),
					"file_name": NOTE_FILE_NAME,
				}
			]
		}
	}


async def test_the_files_a_node_input_file_names_start_in_the_fake_file_storage(tmp_path: Path):
	(tmp_path / "files").mkdir()
	(tmp_path / "files" / "rain.png").write_bytes(b"\x89PNG not a real image")
	node_input_path = write_node_input_file(
		tmp_path,
		{
			"note_text": NOTE_TEXT,
			PORTS_KEY: {
				"file_storage": {
					"files": [
						{
							"file_id": str(STARTING_FILE_ID),
							"content_type": "image/png",
							"file_path": "files/rain.png",
						}
					]
				}
			},
		},
	)
	graph = build_file_note_graph_definition(InMemorySaver()).graph

	_, run_context = read_graph_node_input(graph, SAVE_NOTE_NODE_NAME, node_input_path)
	assert run_context.file_storage is not None
	file_content = await run_context.file_storage.read_file(STARTING_FILE_ID)

	assert file_content.file_bytes == b"\x89PNG not a real image"
	assert file_content.content_type == "image/png"
	assert describe_fake_saved_data(run_context) == {"file_storage": {"saved_files": []}}


# ------------------------------------------------------------------
# Missing and unknown ports
# ------------------------------------------------------------------


async def test_a_node_that_reads_a_port_without_data_stops_and_names_it(tmp_path: Path):
	graph = build_file_note_graph_definition(InMemorySaver()).graph
	node_input_path = write_node_input_file(tmp_path, {"note_text": NOTE_TEXT})

	node_input, run_context = read_graph_node_input(graph, SAVE_NOTE_NODE_NAME, node_input_path)

	with pytest.raises(
		MissingPortError, match=r"'file_storage'.*" + re.escape(str(node_input_path))
	):
		await run_node(graph, SAVE_NOTE_NODE_NAME, node_input, run_context)


async def test_a_tool_that_reads_a_port_without_data_stops_its_node(tmp_path: Path):
	note_writer_model = FakeChatModel(
		tool_calls_per_model_call=[
			[{"name": SAVE_NOTE_TOOL_NAME, "args": {"note_text": NOTE_TEXT}}]
		],
		text_pieces=["The note ", "is saved."],
	)
	graph = build_file_note_agent_graph_definition(note_writer_model, InMemorySaver()).graph
	node_input_path = write_node_input_file(tmp_path, {"note_text": NOTE_TEXT})

	node_input, run_context = read_graph_node_input(graph, NOTE_WRITER_AGENT_NAME, node_input_path)

	# The tool error middleware lets the error through, so the model never reads it as text
	with pytest.raises(MissingPortError, match="'file_storage'"):
		await run_node(graph, NOTE_WRITER_AGENT_NAME, node_input, run_context)
	assert len(note_writer_model.received_messages) == 1


def test_refuses_port_data_for_a_port_without_a_fake(tmp_path: Path):
	graph = build_file_note_graph_definition(InMemorySaver()).graph
	node_input_path = write_node_input_file(
		tmp_path, {"note_text": NOTE_TEXT, PORTS_KEY: {"file_storag": {}}}
	)

	with pytest.raises(FakePortDataError, match='"file_storag"'):
		read_graph_node_input(graph, SAVE_NOTE_NODE_NAME, node_input_path)


def test_every_port_of_the_run_context_has_a_fake():
	port_names = {field.name for field in fields(RunContext)} - {"steer_texts", "hold_moments"}

	assert port_names == set(FAKE_PORTS)


# ------------------------------------------------------------------
# Node input files of the article graph
# ------------------------------------------------------------------


@pytest.mark.parametrize("node_name", ["planner", "writer", "assemble"])
def test_reads_the_node_input_files_kept_for_the_article_graph(node_name: str):
	graph = build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), InMemorySaver()
	).graph
	node_input_path = NODE_INPUTS_PATH / "article" / f"{node_name}.json"

	node_input, run_context = read_graph_node_input(graph, node_name, node_input_path)

	assert node_input
	assert isinstance(run_context.file_storage, MissingPort)
