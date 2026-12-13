"""Build the article graph: a planner that can search, a writer per section, then assembly."""

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.graphs.article.agents.planner.agent import (
	PLANNER_AGENT_NAME,
	ArticleOutline,
	create_planner_node,
)
from app.graphs.article.agents.writer.agent import (
	WRITER_AGENT_NAME,
	WriterInput,
	create_writer_node,
)
from app.graphs.article.nodes.assemble.node import ASSEMBLE_NODE_NAME, assemble_article
from app.graphs.article.state import ArticleGraphInput, ArticleState
from app.graphs.graph_definition import GraphDefinition
from app.graphs.run_context import RunContext
from app.settings import Settings
from app.streaming.stream_transformers import create_stream_transformers
from app.tools.search_web import create_search_web_tool
from app.utils.models import load_agent_model

ARTICLE_GRAPH_NAME = "article"


# Start one writer task per section of the outline, all in parallel
def start_section_writers(state: ArticleState) -> list[Send]:
	outline = state["outline"]
	section_headings = [section["heading"] for section in outline["sections"]]

	return [
		Send(
			WRITER_AGENT_NAME,
			WriterInput(
				article_title=outline["title"],
				section_headings=section_headings,
				section_index=section_index,
				section_heading=section["heading"],
				section_key_points=section["key_points"],
			),
		)
		for section_index, section in enumerate(outline["sections"])
	]


# Report the finished article, its outline, and the text of each section when a run ends
def build_article_graph_output(final_state: dict[str, Any]) -> dict[str, Any]:
	outline = final_state.get("outline")
	section_texts = final_state.get("section_texts", {})
	section_count = len(outline["sections"]) if outline else 0

	return {
		"article_text": final_state.get("article_text", ""),
		"outline": outline,
		# List the section texts in outline order, since JSON cannot key them by position
		"section_texts": [
			section_texts.get(section_index, "") for section_index in range(section_count)
		],
	}


def build_article_graph_definition(
	settings: Settings,
	checkpointer: BaseCheckpointSaver | None = None,
	planner_model: BaseChatModel | None = None,
	writer_model: BaseChatModel | None = None,
	search_web_tool: BaseTool | None = None,
) -> GraphDefinition:
	"""Build and compile the article graph.

	Args:
		settings: The settings that name the model and the tool call limit of each agent,
			and how the search_web tool searches.
		checkpointer: Where checkpoints are kept. The graph keeps none when omitted.
		planner_model: The chat model of the planner agent. Loaded from the settings when omitted.
		writer_model: The chat model of the writer agent. Loaded from the settings when omitted.
		search_web_tool: The tool the planner searches the web with. Created when omitted.

	Returns:
		The graph definition the server uses to run the article graph.
	"""
	# Read the model and the tool call limit of each agent from the settings
	planner_settings = settings.read_agent_settings(ARTICLE_GRAPH_NAME, PLANNER_AGENT_NAME)
	writer_settings = settings.read_agent_settings(ARTICLE_GRAPH_NAME, WRITER_AGENT_NAME)

	# Load the models the settings name unless the caller supplies its own
	planner_model = planner_model or load_agent_model(planner_settings.model)
	writer_model = writer_model or load_agent_model(writer_settings.model)

	# Give the planner its tools and the limit on how often it may call each one
	planner_tools = [search_web_tool or create_search_web_tool(settings.tools.search_web)]
	planner_max_tool_calls = planner_settings.max_tool_calls

	# Add the nodes
	graph_builder = StateGraph(ArticleState, context_schema=RunContext)
	graph_builder.add_node(
		PLANNER_AGENT_NAME,
		create_planner_node(planner_model, planner_tools, planner_max_tool_calls),
	)
	graph_builder.add_node(WRITER_AGENT_NAME, create_writer_node(writer_model))
	graph_builder.add_node(ASSEMBLE_NODE_NAME, assemble_article)

	# Connect the planner to one writer per section, then join the sections
	graph_builder.add_edge(START, PLANNER_AGENT_NAME)
	graph_builder.add_conditional_edges(
		PLANNER_AGENT_NAME, start_section_writers, [WRITER_AGENT_NAME]
	)
	graph_builder.add_edge(WRITER_AGENT_NAME, ASSEMBLE_NODE_NAME)
	graph_builder.add_edge(ASSEMBLE_NODE_NAME, END)

	# Compile with the transformers that publish node, field, and tool events
	graph = graph_builder.compile(
		checkpointer=checkpointer,
		transformers=create_stream_transformers(
			{PLANNER_AGENT_NAME: ArticleOutline}, planner_tools
		),
		name=ARTICLE_GRAPH_NAME,
	)

	return GraphDefinition(
		graph_name=ARTICLE_GRAPH_NAME,
		graph=graph,
		graph_input_schema=ArticleGraphInput,
		build_graph_output=build_article_graph_output,
	)
