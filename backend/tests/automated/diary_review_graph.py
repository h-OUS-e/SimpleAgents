"""Build a graph that reviews the unreviewed diary entries of an owner, which a run trigger starts.

The graph takes no graph input. Its graph adapter loads the entries to review, and its run
trigger starts it once an owner has written enough entries with the diary graph.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.streaming.stream_transformers import create_stream_transformers

DIARY_REVIEW_GRAPH_NAME = "diary_review"
WRITE_REVIEW_NODE_NAME = "write_review"


class DiaryReviewGraphInput(BaseModel):
	"""Take no graph input, since a triggered run starts from an empty one."""


class DiaryReviewState(TypedDict, total=False):
	# Holds the ids and texts of the entries to review, which the graph adapter loads
	entry_ids: list[str]
	entry_texts: list[str]
	review_text: str


@dataclass(frozen=True)
class ReviewHold:
	"""Keep every review in progress until a test releases it."""

	# Is set once a review has reached the hold, so the test knows its run is in progress
	reached: asyncio.Event = field(default_factory=asyncio.Event)
	# Is set by the test to let every review held, and every later one, end
	released: asyncio.Event = field(default_factory=asyncio.Event)


# Report the review and the entries it covered, which the graph adapter marks as reviewed
def build_diary_review_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	return {
		"reviewed_entry_ids": final_state.get("entry_ids", []),
		"review_text": final_state.get("review_text"),
	}


def build_diary_review_graph_definition(review_hold: ReviewHold | None = None) -> GraphDefinition:
	"""Build the diary review graph, which keeps no checkpoints.

	Args:
		review_hold: Keeps every review in progress until the test releases it. Every review
			ends at once when omitted.

	Returns:
		The graph definition of the diary review graph.
	"""

	# Review the entries, waiting for the test to release the hold when one is given
	async def write_review(state: DiaryReviewState) -> dict[str, Any]:
		if review_hold is not None:
			review_hold.reached.set()
			await review_hold.released.wait()

		entry_texts = state["entry_texts"]
		return {"review_text": f"{len(entry_texts)} entries: {'; '.join(entry_texts)}"}

	graph_builder = StateGraph(DiaryReviewState, context_schema=RunContext)
	graph_builder.add_node(WRITE_REVIEW_NODE_NAME, write_review)
	graph_builder.add_edge(START, WRITE_REVIEW_NODE_NAME)
	graph_builder.add_edge(WRITE_REVIEW_NODE_NAME, END)

	graph = graph_builder.compile(
		transformers=create_stream_transformers({}), name=DIARY_REVIEW_GRAPH_NAME
	)
	return GraphDefinition(
		graph_name=DIARY_REVIEW_GRAPH_NAME,
		graph=graph,
		graph_input_schema=DiaryReviewGraphInput,
		build_graph_output=build_diary_review_graph_output,
		checkpoint_policy="off",
	)
