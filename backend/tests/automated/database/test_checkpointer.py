"""Keep the checkpoints of the article graph in the local Postgres, with fake models."""

from collections.abc import Callable
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from app.database.checkpointer import open_checkpointer
from app.database.database import CHECKPOINT_SCHEMA_NAME, Database
from app.database.tables.table_row import create_row_id
from app.graphs.article.graph import ARTICLE_GRAPH_NAME
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import build_graph_definitions
from app.graphs.run_context import RunContext
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.events import RunEvent
from app.server.runs.run import Run
from app.server.server_dependencies import ServerDependencies
from app.server.sign_in.authenticator import LOCAL_USER_ID, LocalUserAuthenticator
from app.server.sign_in.sign_in_settings import SignInSettings
from app.settings import CheckpointPolicy, GraphSettings, Settings
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	SECTION_TEXT_PIECES,
	build_fake_article_graph_definition,
	create_planner_model,
	create_writer_model,
)
from tests.automated.database.conftest import LOCAL_DATABASE_URL
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_file_library import FakeFileLibrary
from tests.automated.fake_run_history import FakeRunHistory
from tests.automated.fake_user_deleter import FakeUserDeleter

# Names the tables in which LangGraph keeps the checkpoints of every thread
CHECKPOINT_TABLE_NAMES = ("checkpoints", "checkpoint_writes", "checkpoint_blobs")

# Counts the rows of each checkpoint table, keyed by table name, then by checkpoint namespace
CheckpointRowCounts = dict[str, dict[str, int]]

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Build the article graph on fake models, keeping its checkpoints in the given database
async def build_article_graph(database: Database) -> CompiledStateGraph:
	checkpointer = await open_checkpointer(database)
	return build_fake_article_graph_definition(
		create_planner_model(), create_writer_model(), checkpointer
	).graph


# Build the article graph on fake models under this checkpoint policy, as the server builds it
async def build_article_graph_definition(
	database: Database,
	checkpoint_policy: CheckpointPolicy,
	writer_model: FakeChatModel | None = None,
) -> GraphDefinition:
	settings = DEFAULT_SETTINGS.model_copy(
		update={"graphs": {ARTICLE_GRAPH_NAME: GraphSettings(checkpoints=checkpoint_policy)}}
	)

	def build_graph_definition(
		graph_name: str, settings: Settings, checkpointer: BaseCheckpointSaver | None
	) -> GraphDefinition:
		return build_fake_article_graph_definition(
			create_planner_model(), writer_model or create_writer_model(), checkpointer, settings
		)

	checkpointer = await open_checkpointer(database)
	graph_definitions = build_graph_definitions(
		[ARTICLE_GRAPH_NAME], settings, checkpointer, build_graph_definition
	)
	return graph_definitions[ARTICLE_GRAPH_NAME]


async def execute_run(
	database: Database,
	graph_definition: GraphDefinition,
	thread_id: UUID,
	topic: str,
	is_cancel_point: Callable[[RunEvent], bool] | None = None,
) -> list[RunEvent]:
	"""Execute one run of the article graph on a thread, as the server does, and wait for its end.

	Args:
		database: The database whose checkpointer the server holds.
		graph_definition: The article graph, built under the checkpoint policy of the test.
		thread_id: The thread the run continues.
		topic: The topic of the article.
		is_cancel_point: Tells which run event the run is cancelled at, or None to complete it.

	Returns:
		Every run event of the run.
	"""
	run_history = FakeRunHistory()
	file_library = FakeFileLibrary()
	checkpointer = await open_checkpointer(database)
	server_dependencies = ServerDependencies(
		graph_definitions={ARTICLE_GRAPH_NAME: graph_definition},
		graph_adapters={ARTICLE_GRAPH_NAME: GraphAdapter()},
		run_triggers=[],
		run_history=run_history,
		file_library=file_library,
		checkpointer=checkpointer,
		user_deleter=FakeUserDeleter(run_history, file_library, checkpointer),
		authenticator=LocalUserAuthenticator(),
		sign_in_settings=SignInSettings(is_sign_in_required=False),
	)
	run = Run(
		create_row_id(),
		graph_definition,
		GraphAdapter(),
		thread_id,
		{"topic": topic},
		LOCAL_USER_ID,
		server_dependencies,
	)

	# Keep every run event, cancelling the run at the cancel point
	run_events: list[RunEvent] = []

	def receive_run_event(run_event: RunEvent) -> None:
		run_events.append(run_event)
		if is_cancel_point is not None and is_cancel_point(run_event):
			run.cancel()

	run.subscribe(receive_run_event)
	run.start()
	await run.wait_until_finished()
	return run_events


# Return how many rows each checkpoint table holds for a thread, by checkpoint namespace
async def count_checkpoint_rows(database: Database, thread_id: UUID) -> CheckpointRowCounts:
	checkpoint_row_counts: CheckpointRowCounts = {}
	async with database.open_backend_transaction() as database_connection:
		for table_name in CHECKPOINT_TABLE_NAMES:
			cursor = await database_connection.execute(
				"select checkpoint_ns, count(*) as row_count "
				f"from {CHECKPOINT_SCHEMA_NAME}.{table_name} "
				"where thread_id = %s group by checkpoint_ns",
				(str(thread_id),),
			)
			checkpoint_row_counts[table_name] = {
				row["checkpoint_ns"]: row["row_count"] for row in await cursor.fetchall()
			}
	return checkpoint_row_counts


# Execute three completed runs of the article graph on one thread
async def execute_three_runs(
	database: Database, graph_definition: GraphDefinition, thread_id: UUID
) -> None:
	for run_number in range(1, 4):
		run_events = await execute_run(database, graph_definition, thread_id, f"rain {run_number}")
		assert run_events[-1].type == "run-finish"


# Return whether a run event is the first text a writer streams
def is_message_delta(run_event: RunEvent) -> bool:
	return run_event.type == "message-delta"


# Return the checkpoint tables of a thread that holds no row
def build_empty_checkpoint_row_counts() -> CheckpointRowCounts:
	return {table_name: {} for table_name in CHECKPOINT_TABLE_NAMES}


# ------------------------------------------------------------------
# Checkpoint tables
# ------------------------------------------------------------------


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


# ------------------------------------------------------------------
# Checkpoint policies
# ------------------------------------------------------------------


async def test_off_leaves_no_row_after_three_runs(database: Database, thread_id: UUID) -> None:
	graph_definition = await build_article_graph_definition(database, "off")

	await execute_three_runs(database, graph_definition, thread_id)

	assert await count_checkpoint_rows(database, thread_id) == build_empty_checkpoint_row_counts()


async def test_delete_leaves_no_row_after_three_runs(database: Database, thread_id: UUID) -> None:
	graph_definition = await build_article_graph_definition(database, "delete")

	await execute_three_runs(database, graph_definition, thread_id)

	assert await count_checkpoint_rows(database, thread_id) == build_empty_checkpoint_row_counts()


async def test_keep_latest_leaves_one_checkpoint_after_three_runs(
	database: Database, thread_id: UUID
) -> None:
	graph_definition = await build_article_graph_definition(database, "keep_latest")

	await execute_three_runs(database, graph_definition, thread_id)
	checkpoint_row_counts = await count_checkpoint_rows(database, thread_id)
	thread_state = await graph_definition.graph.aget_state(
		{"configurable": {"thread_id": str(thread_id)}}
	)

	# Only the root namespace keeps rows, and it keeps the state the last run ended with
	assert checkpoint_row_counts["checkpoints"] == {"": 1}
	assert set(checkpoint_row_counts["checkpoint_writes"]) <= {""}
	assert set(checkpoint_row_counts["checkpoint_blobs"]) <= {""}
	assert thread_state.values["topic"] == "rain 3"
	assert thread_state.values["outline"] == ARTICLE_OUTLINE


async def test_keep_all_keeps_every_checkpoint_of_three_runs(
	database: Database, thread_id: UUID
) -> None:
	graph_definition = await build_article_graph_definition(database, "keep_all")

	# Count what one run leaves, then what three runs leave
	await execute_run(database, graph_definition, thread_id, "rain 1")
	one_run_checkpoint_count = sum(
		(await count_checkpoint_rows(database, thread_id))["checkpoints"].values()
	)
	await execute_run(database, graph_definition, thread_id, "rain 2")
	await execute_run(database, graph_definition, thread_id, "rain 3")
	checkpoint_row_counts = await count_checkpoint_rows(database, thread_id)

	# Every run adds the same checkpoints, in the root namespace and in one per agent call
	assert sum(checkpoint_row_counts["checkpoints"].values()) == 3 * one_run_checkpoint_count
	assert checkpoint_row_counts["checkpoints"][""] > 3
	assert len(checkpoint_row_counts["checkpoints"]) > 1


# ------------------------------------------------------------------
# Cancelled runs
# ------------------------------------------------------------------


async def test_keep_latest_leaves_one_checkpoint_after_a_cancelled_run(
	database: Database, thread_id: UUID
) -> None:
	writer_model = FakeChatModel(text_pieces=SECTION_TEXT_PIECES, piece_delay_seconds=0.05)
	graph_definition = await build_article_graph_definition(database, "keep_latest", writer_model)

	# Cancel the run while the writer agents stream, which saves the agent calls it stopped in
	run_events = await execute_run(database, graph_definition, thread_id, "rain", is_message_delta)
	checkpoint_row_counts = await count_checkpoint_rows(database, thread_id)

	assert run_events[-1].type == "run-finish"
	assert run_events[-1].data.run_status == "cancelled"
	assert checkpoint_row_counts["checkpoints"] == {"": 1}
	assert set(checkpoint_row_counts["checkpoint_writes"]) <= {""}
	assert set(checkpoint_row_counts["checkpoint_blobs"]) <= {""}


async def test_delete_leaves_no_row_after_a_cancelled_run(
	database: Database, thread_id: UUID
) -> None:
	writer_model = FakeChatModel(text_pieces=SECTION_TEXT_PIECES, piece_delay_seconds=0.05)
	graph_definition = await build_article_graph_definition(database, "delete", writer_model)

	run_events = await execute_run(database, graph_definition, thread_id, "rain", is_message_delta)

	assert run_events[-1].data.run_status == "cancelled"
	assert await count_checkpoint_rows(database, thread_id) == build_empty_checkpoint_row_counts()
