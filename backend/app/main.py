"""Create the FastAPI application."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

from app.api.routes import router
from app.api.runs import RunRegistry
from app.config import LOCAL_USER_ID
from app.database.database import Database, create_database
from app.database.users import create_user
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import GRAPH_NAMES, get_graph_definition

# Read API keys and the database address from `.env` before anything that needs them is created
load_dotenv()


# Open the database and create the local user, who owns every row while there is no sign-in
async def open_database(database: Database) -> None:
	await database.open()
	async with database.open_backend_transaction() as database_connection:
		await create_user(database_connection, LOCAL_USER_ID)


# Build every graph and open the database when the server starts, and release both when it stops
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
	# Build the graphs before the first connection, so a missing API key stops the server here
	for graph_name in application.state.graph_names:
		application.state.get_graph_definition(graph_name)

	# Open the database before the first connection, so a wrong address stops the server here
	database_creator = application.state.database_creator
	database = database_creator() if database_creator is not None else None
	if database is not None:
		await open_database(database)
	application.state.database = database

	yield

	# Stop the runs still in progress before closing the database they may be using
	application.state.run_registry.cancel_all_runs()
	if database is not None:
		await database.close()


def create_app(
	graph_definition_getter: Callable[[str], GraphDefinition] = get_graph_definition,
	graph_names: Sequence[str] = GRAPH_NAMES,
	database_creator: Callable[[], Database] | None = None,
) -> FastAPI:
	"""Create the application.

	Args:
		graph_definition_getter: Returns the graph definition with a given name.
		graph_names: The graphs to build when the server starts.
		database_creator: Creates the database to open when the server starts. The server
			runs without a database when omitted.

	Returns:
		The application, which builds its graphs and opens its database once its lifespan begins.
	"""
	application = FastAPI(title="SimpleAgents", lifespan=lifespan)
	application.state.run_registry = RunRegistry()
	application.state.get_graph_definition = graph_definition_getter
	application.state.graph_names = graph_names
	application.state.database_creator = database_creator
	application.include_router(router)
	return application


app = create_app(database_creator=create_database)
