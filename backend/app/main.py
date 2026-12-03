"""Create the FastAPI application."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.database.checkpointer import open_checkpointer
from app.database.database import Database, create_database
from app.database.file_bucket import FileBucket, create_file_bucket
from app.database.file_embedder import FileEmbedder, create_file_embedder
from app.database.postgres_file_library import PostgresFileLibrary
from app.database.postgres_run_history import PostgresRunHistory
from app.database.tables.users import create_user
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import GRAPH_NAMES, build_graph_definition
from app.server.adapters.graphs.registry import read_graph_adapter
from app.server.file_routes import file_router
from app.server.routes import router
from app.server.run_triggers.registry import RUN_TRIGGERS
from app.server.run_triggers.run_trigger import RunTrigger
from app.server.run_triggers.run_trigger_checker import RunTriggerChecker
from app.server.runs.run_registry import RunRegistry
from app.server.server_dependencies import ServerDependencies, ServerDependenciesOpener
from app.server.sign_in.authenticator import LOCAL_USER_ID, Authenticator, LocalUserAuthenticator
from app.server.sign_in.postgres_authenticator import PostgresAuthenticator
from app.server.sign_in.sign_in_settings import SignInSettings, read_sign_in_settings
from app.server.sign_in.token_verifier import SupabaseTokenVerifier
from app.settings import DatabaseSettings, FileSettings, Settings, load_settings

# Read API keys and the database address from `.env` before anything that needs them is created
load_dotenv()


# Create the authenticator the sign-in settings ask for
def create_authenticator(database: Database, sign_in_settings: SignInSettings) -> Authenticator:
	if not sign_in_settings.is_sign_in_required or sign_in_settings.supabase_url is None:
		return LocalUserAuthenticator()
	return PostgresAuthenticator(database, SupabaseTokenVerifier(sign_in_settings.supabase_url))


GraphDefinitionBuilder = Callable[[str, Settings, BaseCheckpointSaver | None], GraphDefinition]


def build_graph_definitions(
	graph_names: Sequence[str],
	settings: Settings,
	checkpointer: BaseCheckpointSaver,
	graph_definition_builder: GraphDefinitionBuilder = build_graph_definition,
) -> dict[str, GraphDefinition]:
	"""Build every graph under the checkpoint policy its settings name.

	Args:
		graph_names: The graphs to build.
		settings: The settings every graph is built with, which name its checkpoint policy.
		checkpointer: Where every graph whose checkpoints are not off keeps them.
		graph_definition_builder: Builds the graph definition with a given name from the
			settings, keeping its checkpoints in the given checkpointer, or none when it is None.

	Returns:
		The graph definition of each graph, keyed by graph name, holding its checkpoint policy.
		A graph whose checkpoints are off is compiled without a checkpointer.
	"""
	graph_definitions: dict[str, GraphDefinition] = {}
	for graph_name in graph_names:
		checkpoint_policy = settings.read_checkpoint_policy(graph_name)
		graph_checkpointer = None if checkpoint_policy == "off" else checkpointer
		graph_definition = graph_definition_builder(graph_name, settings, graph_checkpointer)
		graph_definitions[graph_name] = replace(
			graph_definition, checkpoint_policy=checkpoint_policy
		)
	return graph_definitions


@asynccontextmanager
async def open_server_dependencies(
	settings: Settings,
	database_creator: Callable[[DatabaseSettings], Database] = create_database,
	file_bucket_creator: Callable[[FileSettings], FileBucket] = create_file_bucket,
	file_embedder_creator: Callable[[FileSettings], FileEmbedder | None] = create_file_embedder,
	sign_in_settings_reader: Callable[[], SignInSettings] = read_sign_in_settings,
	authenticator_creator: Callable[
		[Database, SignInSettings], Authenticator
	] = create_authenticator,
	graph_definition_builder: GraphDefinitionBuilder = build_graph_definition,
	graph_names: Sequence[str] = GRAPH_NAMES,
	run_triggers: Sequence[RunTrigger] = RUN_TRIGGERS,
) -> AsyncGenerator[ServerDependencies]:
	"""Open the database and the file bucket, and build on them what the server needs.

	Args:
		settings: The settings every part of the server is created with.
		database_creator: Creates the database to open, from the database settings.
		file_bucket_creator: Creates the file bucket that holds the bytes of files, from the
			file settings.
		file_embedder_creator: Creates the embedder of saved files, or None to embed none,
			from the file settings.
		sign_in_settings_reader: Reads whether sign-in is required, and where users sign in.
		authenticator_creator: Creates what names the user of each request, from the
			database and the sign-in settings.
		graph_definition_builder: Builds the graph definition with a given name from the
			settings, which keeps its checkpoints in the given checkpointer, or keeps none
			when it is None.
		graph_names: The graphs to build. The settings may override no other graph.
		run_triggers: The run triggers of the graphs that start by themselves, each of which
			may name only graphs in `graph_names`.

	Yields:
		The server dependencies, which stay usable until the database closes.
	"""
	# Refuse settings for a graph the server cannot run, before anything is opened
	settings.check_graph_names(graph_names)

	database = database_creator(settings.database)
	file_bucket = file_bucket_creator(settings.files)
	file_embedder = file_embedder_creator(settings.files)
	sign_in_settings = sign_in_settings_reader()
	await database.open()

	try:
		# Create the local user, who owns every row when the backend runs without sign-in
		if not sign_in_settings.is_sign_in_required:
			async with database.open_backend_transaction() as database_connection:
				await create_user(database_connection, LOCAL_USER_ID)
		authenticator = authenticator_creator(database, sign_in_settings)

		# Fail the runs an earlier server left in progress, since no run outlives its server
		run_history = PostgresRunHistory(database, settings.runs)
		await run_history.fail_runs_in_progress()

		# Create the file bucket on its first use, so a new environment needs no manual setup
		await file_bucket.create_bucket()
		file_library = PostgresFileLibrary(database, file_bucket, file_embedder, settings.files)

		# Build every graph before the first connection, so a missing API key stops the server here
		checkpointer = await open_checkpointer(database)
		graph_definitions = build_graph_definitions(
			graph_names, settings, checkpointer, graph_definition_builder
		)

		try:
			yield ServerDependencies(
				graph_definitions=graph_definitions,
				graph_adapters={
					graph_name: read_graph_adapter(graph_name) for graph_name in graph_names
				},
				run_triggers=run_triggers,
				run_history=run_history,
				file_library=file_library,
				checkpointer=checkpointer,
				authenticator=authenticator,
				sign_in_settings=sign_in_settings,
			)
		finally:
			# Let every embedding in progress save its result before the database closes
			await file_library.wait_for_embeddings()
	finally:
		await database.close()


# Open the server dependencies when the server starts, and release them when it stops
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
	settings: Settings = application.state.settings
	async with application.state.server_dependencies_opener(settings) as server_dependencies:
		run_registry = RunRegistry(server_dependencies, settings.runs)
		run_trigger_checker = RunTriggerChecker(run_registry, server_dependencies, settings.runs)
		application.state.server_dependencies = server_dependencies
		application.state.run_registry = run_registry
		run_trigger_checker.start()

		yield

		# Stop the run triggers first, so a run cancelled below starts no other run
		await run_trigger_checker.stop()

		# Stop the runs in progress and let each save how it ended, before the database closes
		await run_registry.cancel_all_runs()


def create_app(
	settings: Settings,
	server_dependencies_opener: ServerDependenciesOpener = open_server_dependencies,
) -> FastAPI:
	"""Create the application.

	Args:
		settings: The settings the server runs with, which the HTTP routes read too.
		server_dependencies_opener: Opens what the server needs from the settings when it
			starts. The default opens the Postgres database and the file bucket that `.env`
			names.

	Returns:
		The application, which opens its server dependencies once its lifespan begins.
	"""
	application = FastAPI(title="SimpleAgents", lifespan=lifespan)
	application.state.settings = settings
	application.state.server_dependencies_opener = server_dependencies_opener

	# Let the pages of the frontend call the HTTP routes from their own origin
	application.add_middleware(
		CORSMiddleware,
		allow_origins=settings.frontend.frontend_origins,
		allow_methods=["*"],
		allow_headers=["*"],
	)

	application.include_router(router)
	application.include_router(file_router)
	return application


# Create the application uvicorn serves, refusing to start on a missing or mistyped setting
app = create_app(load_settings())
