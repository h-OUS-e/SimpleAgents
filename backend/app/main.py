"""Create the FastAPI application."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.server.open_server_dependencies import open_server_dependencies
from app.server.routes.file_routes import file_router
from app.server.routes.routes import router
from app.server.run_triggers.run_trigger_checker import RunTriggerChecker
from app.server.runs.run_registry import RunRegistry
from app.server.server_dependencies import ServerDependenciesOpener
from app.settings import Settings, load_settings

# Read API keys and the database address from `.env` before anything that needs them is created
load_dotenv()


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
