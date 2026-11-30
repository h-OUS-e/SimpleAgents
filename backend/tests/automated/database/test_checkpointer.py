"""Keep the checkpoints of the article graph in the local Postgres, with fake models."""

from uuid import UUID

from langgraph.graph.state import CompiledStateGraph

from app.database.checkpointer import open_checkpointer
from app.database.database import CHECKPOINT_SCHEMA_NAME, Database
from app.graphs.run_context import RunContext
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	build_fake_article_graph_definition,
	create_planner_model,
	create_writer_model,
)
from tests.automated.database.conftest import LOCAL_DATABASE_URL
from tests.automated.default_settings import DEFAULT_SETTINGS


# Build the article graph on fake models, keeping its checkpoints in the given database
async def build_article_graph(database: Database) -> CompiledStateGraph:
	checkpointer = await open_checkpointer(database)
	return build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), checkpointer
	).graph


async def test_keeps_its_tables_in_the_checkpoint_schema(database: Database) -> None:
	await open_checkpointer(database)

	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select table_schema from information_schema.tables where table_name = 'checkpoints'"
		)
		table_schemas = [table["table_schema"] for table in await cursor.fetchall()]

	assert table_schemas == [CHECKPOINT_SCHEMA_NAME]


async def test_a_thread_keeps_its_state_after_the_database_is_reopened(
	database: Database, thread_id: UUID
) -> None:
	thread_config = {"configurable": {"thread_id": str(thread_id)}}
	graph = await build_article_graph(database)
	await graph.ainvoke({"topic": "rain"}, thread_config, context=RunContext())

	# Read the thread through a second database, as a restarted server would
	reopened_database = Database(LOCAL_DATABASE_URL, DEFAULT_SETTINGS.database)
	await reopened_database.open()
	try:
		reopened_graph = await build_article_graph(reopened_database)
		thread_state = await reopened_graph.aget_state(thread_config)
	finally:
		await reopened_database.close()

	assert thread_state.values["outline"] == ARTICLE_OUTLINE
	assert thread_state.values["article_text"].startswith("# Rain at night")


async def test_a_deleted_thread_keeps_no_state(database: Database, thread_id: UUID) -> None:
	thread_config = {"configurable": {"thread_id": str(thread_id)}}
	checkpointer = await open_checkpointer(database)
	graph = await build_article_graph(database)
	await graph.ainvoke({"topic": "rain"}, thread_config, context=RunContext())

	await checkpointer.adelete_thread(str(thread_id))
	thread_state = await graph.aget_state(thread_config)

	assert thread_state.values == {}
