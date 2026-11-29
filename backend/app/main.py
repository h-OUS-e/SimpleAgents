"""Create the FastAPI application."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.api.routes import router
from app.api.runs import RunRegistry
from app.api.server_dependencies import ServerDependencies, ServerDependenciesOpener
from app.config import FRONTEND_ORIGINS, LOCAL_USER_ID
from app.database.checkpointer import open_checkpointer
from app.database.database import Database, create_database
from app.database.run_history import PostgresRunHistory
from app.database.users import create_user
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import GRAPH_NAMES, build_graph_definition

# Read API keys and the database address from `.env` before anything that needs them is created
load_dotenv()


@asynccontextmanager
async def open_server_dependencies(
	database_creator: Callable[[], Database] = create_database,
	graph_definition_builder: Callable[
		[str, BaseCheckpointSaver], GraphDefinition
	] = build_graph_definition,
	graph_names: Sequence[str] = GRAPH_NAMES,
) -> AsyncGenerator[ServerDependencies]:
	"""Open the database and build on it everything the api layer needs.

	Args:
		database_creator: Creates the database to open.
		graph_definition_builder: Builds the graph definition with a given name, which keeps
			its checkpoints in the given checkpointer.
		graph_names: The graphs to build.

	Yields:
		The server dependencies, which stay usable until the database closes.
	"""
	database = database_creator()
	await database.open()

	try:
		# Create the local user, who owns every row while the backend has no sign-in
		async with database.open_backend_transaction() as database_connection:
			await create_user(database_connection, LOCAL_USER_ID)

		# Fail the runs an earlier server left in progress, since no run outlives its server
		run_history = PostgresRunHistory(database)
		await run_history.fail_runs_in_progress()

		# Build every graph before the first connection, so a missing API key stops the server here
		checkpointer = await open_checkpointer(database)
		graph_definitions = {
			graph_name: graph_definition_builder(graph_name, checkpointer)
			for graph_name in graph_names
		}

		yield ServerDependencies(graph_definitions, run_history, checkpointer)
	finally:
		await database.close()


# Open the server dependencies when the server starts, and release them when it stops
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
	async with application.state.server_dependencies_opener() as server_dependencies:
		run_registry = RunRegistry(server_dependencies.run_history)
		application.state.server_dependencies = server_dependencies
		application.state.run_registry = run_registry

		yield

		# Stop the runs in progress and let each save how it ended, before the database closes
		await run_registry.cancel_all_runs()


def create_app(
	server_dependencies_opener: ServerDependenciesOpener = open_server_dependencies,
) -> FastAPI:
	"""Create the application.

	Args:
		server_dependencies_opener: Opens what the api layer needs when the server starts.
			The default opens the Postgres database that `.env` names.

	Returns:
		The application, which opens its server dependencies once its lifespan begins.
	"""
	application = FastAPI(title="SimpleAgents", lifespan=lifespan)
	application.state.server_dependencies_opener = server_dependencies_opener

	# Let the pages of the frontend call the HTTP routes from their own origin
	application.add_middleware(
		CORSMiddleware,
		allow_origins=FRONTEND_ORIGINS,
		allow_methods=["*"],
		allow_headers=["*"],
	)

	application.include_router(router)
	return application


app = create_app()
