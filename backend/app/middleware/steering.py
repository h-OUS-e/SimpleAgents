"""Give an agent the steer texts of its run before each model call."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentState, before_model
from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime

from app.graphs.run_context import RunContext


class SteeringState(AgentState):
	# Counts the steer texts this agent has already been given
	steer_read_count: NotRequired[int]


# Add each steer text the agent has not seen yet as a human message
@before_model(state_schema=SteeringState, name="SteeringMiddleware")
def steering_middleware(
	state: SteeringState, runtime: Runtime[RunContext]
) -> dict[str, Any] | None:
	if runtime.context is None:
		return None

	steer_read_count = state.get("steer_read_count", 0)
	unread_steer_texts = runtime.context.steer_texts[steer_read_count:]
	if not unread_steer_texts:
		return None

	return {
		"messages": [
			HumanMessage(content=f"New guidance from the user: {steer_text}")
			for steer_text in unread_steer_texts
		],
		"steer_read_count": steer_read_count + len(unread_steer_texts),
	}
