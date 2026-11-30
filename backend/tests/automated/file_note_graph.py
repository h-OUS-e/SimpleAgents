"""Build two graphs that save a note as a file, to test the file storage port.

The first saves the note in a node. The second saves it in a tool that an agent calls.
"""

from typing import Any, TypedDict

from langchain.agents import create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.middleware.tool_calls import tool_error_middleware
from app.streaming.stream_transformers import create_stream_transformers

FILE_NOTE_GRAPH_NAME = "file_note"
SAVE_NOTE_NODE_NAME = "save_note"
NOTE_FILE_NAME = "note.txt"
NOTE_CONTENT_TYPE = "text/plain"


class FileNoteGraphInput(BaseModel):
	note_text: str


class FileNoteState(TypedDict, total=False):
	note_text: str
	file_id: str
	read_note_text: str


# Save the note as a file through the file storage of the run, then read the file back
async def save_note(state: FileNoteState, runtime: Runtime[RunContext]) -> dict[str, Any]:
	file_storage = runtime.context.file_storage
	assert file_storage is not None

	file_id = await file_storage.save_file(
		state["note_text"].encode(), NOTE_CONTENT_TYPE, NOTE_FILE_NAME
	)
	file_content = await file_storage.read_file(file_id)

	# Keep only the file id in the state, the way a graph refers to any file
	return {"file_id": str(file_id), "read_note_text": file_content.file_bytes.decode()}


# Report the id of the saved file and the text read back from it
def build_file_note_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	return {
		"file_id": final_state.get("file_id"),
		"read_note_text": final_state.get("read_note_text"),
	}


def build_file_note_graph_definition(checkpointer: BaseCheckpointSaver) -> GraphDefinition:
	graph_builder = StateGraph(FileNoteState, context_schema=RunContext)
	graph_builder.add_node(SAVE_NOTE_NODE_NAME, save_note)
	graph_builder.add_edge(START, SAVE_NOTE_NODE_NAME)
	graph_builder.add_edge(SAVE_NOTE_NODE_NAME, END)

	graph = graph_builder.compile(
		checkpointer=checkpointer,
		transformers=create_stream_transformers({}),
		name=FILE_NOTE_GRAPH_NAME,
	)
	return GraphDefinition(
		graph_name=FILE_NOTE_GRAPH_NAME,
		graph=graph,
		graph_input_schema=FileNoteGraphInput,
		build_graph_output=build_file_note_graph_output,
	)


# ------------------------------------------------------------------
# The same note, saved by a tool an agent calls
# ------------------------------------------------------------------

FILE_NOTE_AGENT_GRAPH_NAME = "file_note_agent"
NOTE_WRITER_AGENT_NAME = "note_writer"
SAVE_NOTE_TOOL_NAME = "save_note"


# Save a note as a file through the file storage of the run, which the tool reads at call time
@tool(SAVE_NOTE_TOOL_NAME)
async def save_note_tool(note_text: str, runtime: ToolRuntime[RunContext]) -> str:
	"""Save a note as a file and return the id of the file."""
	file_storage = runtime.context.file_storage
	assert file_storage is not None

	file_id = await file_storage.save_file(note_text.encode(), NOTE_CONTENT_TYPE, NOTE_FILE_NAME)
	return str(file_id)


class FileNoteAgentState(TypedDict, total=False):
	note_text: str
	agent_text: str


# Report the text the agent answered with once its tool had saved the note
def build_file_note_agent_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	return {"agent_text": final_state.get("agent_text")}


def build_file_note_agent_graph_definition(
	model: BaseChatModel, checkpointer: BaseCheckpointSaver
) -> GraphDefinition:
	note_writer_agent = create_agent(
		model=model,
		tools=[save_note_tool],
		middleware=[tool_error_middleware],
		context_schema=RunContext,
		name=NOTE_WRITER_AGENT_NAME,
	)

	# Ask the agent to save the note, passing the run context on so its tool can reach the port
	async def note_writer_node(
		state: FileNoteAgentState, runtime: Runtime[RunContext]
	) -> dict[str, Any]:
		agent_result = await note_writer_agent.ainvoke(
			{"messages": [HumanMessage(content=f"Save this note: {state['note_text']}")]},
			context=runtime.context,
		)
		return {"agent_text": str(agent_result["messages"][-1].text)}

	graph_builder = StateGraph(FileNoteAgentState, context_schema=RunContext)
	graph_builder.add_node(NOTE_WRITER_AGENT_NAME, note_writer_node)
	graph_builder.add_edge(START, NOTE_WRITER_AGENT_NAME)
	graph_builder.add_edge(NOTE_WRITER_AGENT_NAME, END)

	graph = graph_builder.compile(
		checkpointer=checkpointer,
		transformers=create_stream_transformers({}, [save_note_tool]),
		name=FILE_NOTE_AGENT_GRAPH_NAME,
	)
	return GraphDefinition(
		graph_name=FILE_NOTE_AGENT_GRAPH_NAME,
		graph=graph,
		graph_input_schema=FileNoteGraphInput,
		build_graph_output=build_file_note_agent_graph_output,
	)
