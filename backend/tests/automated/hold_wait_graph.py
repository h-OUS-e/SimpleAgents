"""Build a graph whose node waits for a hold, to test that a hold reaches the run context."""

import asyncio
import time
from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.streaming.stream_transformers import create_stream_transformers

HOLD_WAIT_GRAPH_NAME = "hold_wait"
WAIT_FOR_HOLD_NODE_NAME = "wait_for_hold"

# Sets how long the node sleeps between two reads of the hold moments
HOLD_READ_INTERVAL_SECONDS = 0.01


class HoldWaitGraphInput(BaseModel):
	# Bounds the wait, so a run that no hold reaches ends without one and never keeps a test waiting
	max_wait_seconds: float


class HoldWaitState(TypedDict, total=False):
	max_wait_seconds: float
	hold_moments: list[float]


# Wait until the run context has a hold or the wait has lasted its maximum, then keep every hold
async def wait_for_hold(state: HoldWaitState, runtime: Runtime[RunContext]) -> dict[str, Any]:
	wait_end_moment = time.monotonic() + state["max_wait_seconds"]
	while not runtime.context.hold_moments and time.monotonic() < wait_end_moment:
		await asyncio.sleep(HOLD_READ_INTERVAL_SECONDS)

	return {"hold_moments": list(runtime.context.hold_moments)}


# Report the moment of every hold the node read from the run context
def build_hold_wait_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	return {"hold_moments": final_state.get("hold_moments", [])}


def build_hold_wait_graph_definition(checkpointer: BaseCheckpointSaver) -> GraphDefinition:
	graph_builder = StateGraph(HoldWaitState, context_schema=RunContext)
	graph_builder.add_node(WAIT_FOR_HOLD_NODE_NAME, wait_for_hold)
	graph_builder.add_edge(START, WAIT_FOR_HOLD_NODE_NAME)
	graph_builder.add_edge(WAIT_FOR_HOLD_NODE_NAME, END)

	graph = graph_builder.compile(
		checkpointer=checkpointer,
		transformers=create_stream_transformers({}),
		name=HOLD_WAIT_GRAPH_NAME,
	)
	return GraphDefinition(
		graph_name=HOLD_WAIT_GRAPH_NAME,
		graph=graph,
		graph_input_schema=HoldWaitGraphInput,
		build_graph_output=build_hold_wait_graph_output,
	)
