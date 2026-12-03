"""Define the planner agent, which turns a topic into an article outline."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, Field

from app.graphs.article.state import ArticleState
from app.graphs.run_context import RunContext
from app.middleware.model_refusal import model_refusal_middleware
from app.middleware.steering import steering_middleware
from app.middleware.tool_calls import create_tool_call_limit_middlewares, tool_error_middleware
from app.utils.prompts import read_agent_prompt

PLANNER_AGENT_NAME = "planner"


# ------------------------------------------------------------------
# Structured output schema
# ------------------------------------------------------------------


class ArticleSection(BaseModel):
	heading: str = Field(description="The heading of the section.")
	key_points: list[str] = Field(description="Short phrases the section must cover.")


class ArticleOutline(BaseModel):
	title: str = Field(description="The title of the article.")
	sections: list[ArticleSection] = Field(description="The sections of the article, in order.")


# ------------------------------------------------------------------
# Agent and node
# ------------------------------------------------------------------


# Create the planner agent on the given chat model, with the tools it may call
def create_planner_agent(
	model: BaseChatModel, tools: Sequence[BaseTool], max_tool_calls: int
) -> CompiledStateGraph:
	return create_agent(
		model=model,
		tools=list(tools),
		system_prompt=read_agent_prompt(__file__),
		response_format=ArticleOutline,
		middleware=[
			steering_middleware,
			tool_error_middleware,
			*create_tool_call_limit_middlewares(tools, max_tool_calls),
			# Fail the run on a model refusal, listed last so a fallback before it sees the error
			model_refusal_middleware,
		],
		context_schema=RunContext,
		name=PLANNER_AGENT_NAME,
	)


# Create the graph node that runs the planner agent and stores its outline in the state
def create_planner_node(
	model: BaseChatModel, tools: Sequence[BaseTool], max_tool_calls: int
) -> Callable[[ArticleState, Runtime[RunContext]], Awaitable[dict[str, Any]]]:
	planner_agent = create_planner_agent(model, tools, max_tool_calls)

	# Plan the outline for the topic and clear the section texts of any earlier run
	async def planner_node(state: ArticleState, runtime: Runtime[RunContext]) -> dict[str, Any]:
		planner_result = await planner_agent.ainvoke(
			{"messages": [HumanMessage(content=f"Topic: {state['topic']}")]},
			context=runtime.context,
		)
		article_outline: ArticleOutline = planner_result["structured_response"]
		return {"outline": article_outline.model_dump(), "section_texts": None}

	return planner_node
