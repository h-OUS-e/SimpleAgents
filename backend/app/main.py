"""Create the FastAPI application."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

from app.api.routes import router
from app.api.runs import RunRegistry
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import get_graph_definition

# Read API keys from `.env` before any model is loaded
load_dotenv()


# Cancel runs that are still in progress when the server stops
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
	yield
	application.state.run_registry.cancel_all_runs()


# Create the application, optionally with a different source of graph definitions
def create_app(
	graph_definition_getter: Callable[[str], GraphDefinition] = get_graph_definition,
) -> FastAPI:
	application = FastAPI(title="SimpleAgents", lifespan=lifespan)
	application.state.run_registry = RunRegistry()
	application.state.get_graph_definition = graph_definition_getter
	application.include_router(router)
	return application


app = create_app()
