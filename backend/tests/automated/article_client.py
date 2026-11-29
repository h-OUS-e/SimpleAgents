"""Create a test client whose article graph runs on fake models, and drive runs through it."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import WebSocketTestSession

from app.api.server_dependencies import ServerDependencies
from app.graphs.article.graph import build_article_graph_definition
from app.graphs.graph_definition import GraphDefinition
from app.main import create_app
from app.run_history import RunHistory
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_run_history import FakeRunHistory
from tests.automated.fake_tavily_client import FakeTavilyClient, create_fake_search_web_tool

# Names the runs and the thread of a test the way the frontend does, as the text of a UUID
RUN_ID = str(UUID(int=1))
SECOND_RUN_ID = str(UUID(int=2))
THIRD_RUN_ID = str(UUID(int=3))
UNKNOWN_RUN_ID = str(UUID(int=9))
THREAD_ID = str(UUID(int=101))
SECOND_THREAD_ID = str(UUID(int=102))

ARTICLE_OUTLINE = {
	"title": "Rain at night",
	"sections": [
		{"heading": "Wet streets", "key_points": ["puddles", "reflections"]},
		{"heading": "Quiet été \U0001f327", "key_points": ["few cars"]},
	],
}
SECTION_TEXT_PIECES = ["The street ", "is wet ", "and bright."]
SECTION_TEXT = "".join(SECTION_TEXT_PIECES)


# Create a planner model that answers with the article outline
def create_planner_model(**overrides: Any) -> FakeChatModel:
	return FakeChatModel(structured_output_text=json.dumps(ARTICLE_OUTLINE), **overrides)


# Create a writer model that answers every section with the same text
def create_writer_model() -> FakeChatModel:
	return FakeChatModel(text_pieces=SECTION_TEXT_PIECES)


# Build the article graph on the given fake models and a fake web search
def build_fake_article_graph_definition(
	planner_model: FakeChatModel,
	writer_model: FakeChatModel,
	checkpointer: BaseCheckpointSaver,
	tavily_client: FakeTavilyClient | None = None,
) -> GraphDefinition:
	return build_article_graph_definition(
		planner_model=planner_model,
		writer_model=writer_model,
		checkpointer=checkpointer,
		search_web_tool=create_fake_search_web_tool(tavily_client),
	)


def create_client(
	planner_model: FakeChatModel,
	writer_model: FakeChatModel,
	tavily_client: FakeTavilyClient | None = None,
	run_history: RunHistory | None = None,
) -> TestClient:
	"""Create a client of a server that keeps its checkpoints and its run history in memory.

	Args:
		planner_model: The fake model of the planner agent.
		writer_model: The fake model of the writer agent.
		tavily_client: The fake the planner searches the web through. A new one when omitted.
		run_history: Where the server saves threads and runs. A new fake when omitted.

	Returns:
		The client, whose server starts when the client is entered as a context manager.
	"""
	checkpointer = InMemorySaver()
	article_graph_definition = build_fake_article_graph_definition(
		planner_model, writer_model, checkpointer, tavily_client
	)
	server_dependencies = ServerDependencies(
		graph_definitions={article_graph_definition.graph_name: article_graph_definition},
		run_history=run_history or FakeRunHistory(),
		checkpointer=checkpointer,
	)

	@asynccontextmanager
	async def open_server_dependencies() -> AsyncGenerator[ServerDependencies]:
		yield server_dependencies

	return TestClient(create_app(open_server_dependencies))


# Send the client event that starts a run of the article graph
def create_run(
	websocket: WebSocketTestSession,
	run_id: str = RUN_ID,
	topic: str = "rain",
	thread_id: str = THREAD_ID,
) -> None:
	websocket.send_json(
		{
			"type": "run-create",
			"run_id": run_id,
			"data": {
				"graph_name": "article",
				"thread_id": thread_id,
				"graph_input": {"topic": topic},
			},
		}
	)


# Receive server events until the run ends, returning all of them
def receive_run_events(websocket: WebSocketTestSession) -> list[dict[str, Any]]:
	server_events: list[dict[str, Any]] = []
	while not server_events or server_events[-1]["type"] not in ("run-finish", "run-error"):
		server_events.append(websocket.receive_json())
	return server_events
