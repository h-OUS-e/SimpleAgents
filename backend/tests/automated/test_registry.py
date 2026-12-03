"""Build the graphs of the server by name, under the checkpoint policy their settings name."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.article.graph import ARTICLE_GRAPH_NAME
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import build_graph_definitions
from app.settings import GraphSettings, Settings
from tests.automated.article_client import (
	build_fake_article_graph_definition,
	create_planner_model,
	create_writer_model,
)
from tests.automated.default_settings import DEFAULT_SETTINGS

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Build the article graph on fake models, keeping its checkpoints in the given checkpointer
def build_graph_definition(
	graph_name: str, settings: Settings, checkpointer: BaseCheckpointSaver | None
) -> GraphDefinition:
	return build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), checkpointer, settings=settings
	)


# ------------------------------------------------------------------
# Checkpoint policies
# ------------------------------------------------------------------


def test_a_graph_whose_checkpoints_are_off_is_compiled_without_a_checkpointer():
	settings = DEFAULT_SETTINGS.model_copy(
		update={"graphs": {ARTICLE_GRAPH_NAME: GraphSettings(checkpoints="off")}}
	)

	graph_definitions = build_graph_definitions(
		[ARTICLE_GRAPH_NAME], settings, InMemorySaver(), build_graph_definition
	)

	assert graph_definitions[ARTICLE_GRAPH_NAME].checkpoint_policy == "off"
	assert graph_definitions[ARTICLE_GRAPH_NAME].graph.checkpointer is None


def test_a_graph_with_checkpoints_keeps_them_in_the_checkpointer_of_the_server():
	checkpointer = InMemorySaver()
	settings = DEFAULT_SETTINGS.model_copy(update={"default_checkpoints": "delete", "graphs": {}})

	graph_definitions = build_graph_definitions(
		[ARTICLE_GRAPH_NAME], settings, checkpointer, build_graph_definition
	)

	assert graph_definitions[ARTICLE_GRAPH_NAME].checkpoint_policy == "delete"
	assert graph_definitions[ARTICLE_GRAPH_NAME].graph.checkpointer is checkpointer


def test_the_article_graph_keeps_the_latest_checkpoint():
	assert DEFAULT_SETTINGS.read_checkpoint_policy(ARTICLE_GRAPH_NAME) == "keep_latest"
