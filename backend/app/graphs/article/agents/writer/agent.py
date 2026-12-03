"""Define the writer agent, which writes one section of the article as plain text."""

from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from app.graphs.run_context import RunContext
from app.middleware.model_refusal import model_refusal_middleware
from app.middleware.steering import steering_middleware
from app.utils.prompts import read_agent_prompt

WRITER_AGENT_NAME = "writer"


# Holds what one writer task receives, since each task writes a different section
class WriterInput(TypedDict):
	article_title: str
	section_headings: list[str]
	section_index: int
	section_heading: str
	section_key_points: list[str]


# Create the writer agent on the given chat model
def create_writer_agent(model: BaseChatModel) -> CompiledStateGraph:
	return create_agent(
		model=model,
		system_prompt=read_agent_prompt(__file__),
		middleware=[
			steering_middleware,
			# Fail the run on a model refusal, listed last so a fallback before it sees the error
			model_refusal_middleware,
		],
		context_schema=RunContext,
		name=WRITER_AGENT_NAME,
	)


# Describe the section to write as the human message the writer agent receives
def build_section_request(writer_input: WriterInput) -> str:
	section_headings = "\n".join(f"- {heading}" for heading in writer_input["section_headings"])
	section_key_points = "\n".join(f"- {point}" for point in writer_input["section_key_points"])
	return (
		f"Article title: {writer_input['article_title']}\n\n"
		f"All sections:\n{section_headings}\n\n"
		f"Section to write: {writer_input['section_heading']}\n\n"
		f"Key points:\n{section_key_points}"
	)


# Create the graph node that runs the writer agent for one section
def create_writer_node(
	model: BaseChatModel,
) -> Callable[[WriterInput, Runtime[RunContext]], Awaitable[dict[str, Any]]]:
	writer_agent = create_writer_agent(model)

	# Write one section and store its text under the position of the section
	async def writer_node(
		writer_input: WriterInput, runtime: Runtime[RunContext]
	) -> dict[str, Any]:
		writer_result = await writer_agent.ainvoke(
			{"messages": [HumanMessage(content=build_section_request(writer_input))]},
			context=runtime.context,
		)
		section_text = str(writer_result["messages"][-1].text)
		return {"section_texts": {writer_input["section_index"]: section_text}}

	return writer_node
