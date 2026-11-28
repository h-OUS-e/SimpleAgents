"""Build the stream transformers a graph is compiled with."""

from collections.abc import Callable, Mapping, Sequence

from langchain.agents.structured_output import ToolStrategy
from langchain_core.tools import BaseTool
from langgraph.stream import StreamTransformer
from pydantic import BaseModel

from app.streaming.field_transformer import FieldTransformer
from app.streaming.task_transformer import TaskTransformer
from app.streaming.tool_transformer import ToolTransformer
from app.tools.tool_call_caption import read_tool_call_captions

StreamTransformerFactory = Callable[[tuple[str, ...]], StreamTransformer]


def create_stream_transformers(
	structured_output_schemas: Mapping[str, type[BaseModel]],
	tools: Sequence[BaseTool] = (),
) -> list[StreamTransformerFactory]:
	"""Return the transformer factories for a graph.

	Args:
		structured_output_schemas: The structured output schema of each agent that has one,
			keyed by agent name.
		tools: Every tool an agent of the graph can call.

	Returns:
		The factories LangGraph calls to build the transformers of a run.
	"""
	# Ask the library for the tool name it gives each schema under the tool strategy
	structured_output_tool_names = {
		agent_name: ToolStrategy(schema=schema).schema_specs[0].name
		for agent_name, schema in structured_output_schemas.items()
	}

	# Read the captions each tool call picks from when the model writes none
	tool_call_captions = {tool.name: read_tool_call_captions(tool) for tool in tools}

	return [
		TaskTransformer,
		lambda scope: FieldTransformer(scope, structured_output_tool_names),
		lambda scope: ToolTransformer(scope, tool_call_captions),
	]
