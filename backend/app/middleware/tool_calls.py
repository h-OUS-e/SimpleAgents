"""Keep the tool calls of an agent within its limit, and keep a failed one from ending the run."""

from collections.abc import Awaitable, Callable, Sequence

from langchain.agents.middleware import ToolCallLimitMiddleware, wrap_tool_call
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphBubbleUp
from langgraph.types import Command

from app.config import AGENT_MAX_TOOL_CALLS, DEFAULT_MAX_TOOL_CALLS


# Return how often this agent may call each of its tools in one run, as set in config.py
def load_agent_max_tool_calls(graph_name: str, agent_name: str) -> int:
	return AGENT_MAX_TOOL_CALLS.get(f"{graph_name}.{agent_name}", DEFAULT_MAX_TOOL_CALLS)


# Create one middleware per tool, since a shared limit would also count the structured output
def create_tool_call_limit_middlewares(
	tools: Sequence[BaseTool], max_tool_calls: int
) -> list[ToolCallLimitMiddleware]:
	return [
		ToolCallLimitMiddleware(
			tool_name=tool.name, run_limit=max_tool_calls, exit_behavior="continue"
		)
		for tool in tools
	]


# Return the error of a failed tool call to the agent as text, so the run continues
@wrap_tool_call(name="ToolErrorMiddleware")
async def tool_error_middleware(
	request: ToolCallRequest,
	handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
) -> ToolMessage | Command:
	tool_name = request.tool_call["name"]

	try:
		return await handler(request)
	except GraphBubbleUp:
		# Let LangGraph pause or stop the graph, which it signals with an exception
		raise
	except Exception as error:
		return ToolMessage(
			content=(
				f"Error: {tool_name} failed ({error}). "
				"Carry on without it, or call it again with different input."
			),
			name=tool_name,
			tool_call_id=request.tool_call["id"],
			status="error",
		)
