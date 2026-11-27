"""Build the stream transformers a graph is compiled with."""

from collections.abc import Callable, Mapping

from langchain.agents.structured_output import ToolStrategy
from langgraph.stream import StreamTransformer
from pydantic import BaseModel

from app.streaming.field_transformer import FieldTransformer
from app.streaming.task_transformer import TaskTransformer

StreamTransformerFactory = Callable[[tuple[str, ...]], StreamTransformer]


# Return the transformer factories for a graph whose agents use these structured output schemas
def create_stream_transformers(
	structured_output_schemas: Mapping[str, type[BaseModel]],
) -> list[StreamTransformerFactory]:
	# Ask the library for the tool name it gives each schema under the tool strategy
	structured_output_tool_names = {
		agent_name: ToolStrategy(schema=schema).schema_specs[0].name
		for agent_name, schema in structured_output_schemas.items()
	}

	return [
		TaskTransformer,
		lambda scope: FieldTransformer(scope, structured_output_tool_names),
	]
