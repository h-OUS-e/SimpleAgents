"""Create the FastAPI application."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

from app.api.routes import router
from app.api.runs import RunRegistry
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import GRAPH_NAMES, get_graph_definition

# Read API keys from `.env` before any model or tool is created
load_dotenv()


# Build every graph when the server starts, and cancel runs still in progress when it stops
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
	# Build the graphs before the first connection, so a missing API key stops the server here
	for graph_name in application.state.graph_names:
		application.state.get_graph_definition(graph_name)

	yield
	application.state.run_registry.cancel_all_runs()


def create_app(
	graph_definition_getter: Callable[[str], GraphDefinition] = get_graph_definition,
	graph_names: Sequence[str] = GRAPH_NAMES,
) -> FastAPI:
	"""Create the application.

	Args:
		graph_definition_getter: Returns the graph definition with a given name.
		graph_names: The graphs to build when the server starts.

	Returns:
		The application, which builds its graphs once its lifespan begins.
	"""
	application = FastAPI(title="SimpleAgents", lifespan=lifespan)
	application.state.run_registry = RunRegistry()
	application.state.get_graph_definition = graph_definition_getter
	application.state.graph_names = graph_names
	application.include_router(router)
	return application


app = create_app()
