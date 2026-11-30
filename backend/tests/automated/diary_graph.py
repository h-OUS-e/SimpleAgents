"""Build a graph that summarizes a diary entry, to test the graph adapter that serves it.

The graph reads the earlier entries of its thread from its graph input, which only its graph
adapter fills, and reads a shared file through the file storage its graph adapter builds.
"""

from typing import Any, TypedDict
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.streaming.stream_transformers import create_stream_transformers

DIARY_GRAPH_NAME = "diary"
WRITE_SUMMARY_NODE_NAME = "write_summary"


class DiaryGraphInput(BaseModel):
	entry_text: str
	# Names a file the run reads, which the owner `sharing_owner_id` names saved
	shared_file_id: str | None = None
	sharing_owner_id: str | None = None


class DiaryState(TypedDict, total=False):
	entry_text: str
	# Holds the entries the thread had before this run, which the graph adapter loads
	earlier_entry_texts: list[str]
	shared_file_id: str | None
	sharing_owner_id: str | None
	summary_text: str


# Summarize the entry, how many entries came before it, and the shared file when one is named
async def write_summary(state: DiaryState, runtime: Runtime[RunContext]) -> dict[str, Any]:
	summary_parts = [
		f"{len(state['earlier_entry_texts'])} earlier entries",
		f"today: {state['entry_text']}",
	]

	# Read the shared file through the file storage the graph adapter gave the run
	shared_file_id = state.get("shared_file_id")
	if shared_file_id is not None:
		file_storage = runtime.context.file_storage
		assert file_storage is not None
		file_content = await file_storage.read_file(UUID(shared_file_id))
		summary_parts.append(f"shared: {file_content.file_bytes.decode()}")

	return {"summary_text": ", ".join(summary_parts)}


# Report the summary of the entry
def build_diary_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	return {"summary_text": final_state.get("summary_text")}


def build_diary_graph_definition(checkpointer: BaseCheckpointSaver) -> GraphDefinition:
	graph_builder = StateGraph(DiaryState, context_schema=RunContext)
	graph_builder.add_node(WRITE_SUMMARY_NODE_NAME, write_summary)
	graph_builder.add_edge(START, WRITE_SUMMARY_NODE_NAME)
	graph_builder.add_edge(WRITE_SUMMARY_NODE_NAME, END)

	graph = graph_builder.compile(
		checkpointer=checkpointer,
		transformers=create_stream_transformers({}),
		name=DIARY_GRAPH_NAME,
	)
	return GraphDefinition(
		graph_name=DIARY_GRAPH_NAME,
		graph=graph,
		graph_input_schema=DiaryGraphInput,
		build_graph_output=build_diary_graph_output,
	)
