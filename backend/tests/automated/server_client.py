"""Create a test client of a server that keeps everything in memory."""

from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager

from fastapi.testclient import TestClient
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.database.file_library import FileLibrary
from app.database.run_history import RunHistory
from app.graphs.graph_definition import GraphDefinition
from app.main import create_app
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.adapters.graphs.registry import read_graph_adapter
from app.server.server_dependencies import ServerDependencies
from app.server.sign_in.authenticator import Authenticator, LocalUserAuthenticator
from app.server.sign_in.sign_in_settings import SignInSettings
from app.settings import Settings
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_file_library import FakeFileLibrary
from tests.automated.fake_run_history import FakeRunHistory


def create_server_client(
	graph_definitions: Sequence[GraphDefinition],
	checkpointer: BaseCheckpointSaver,
	run_history: RunHistory | None = None,
	file_library: FileLibrary | None = None,
	authenticator: Authenticator | None = None,
	settings: Settings = DEFAULT_SETTINGS,
	graph_adapters: Mapping[str, GraphAdapter] | None = None,
	server_dependencies_type: type[ServerDependencies] = ServerDependencies,
) -> TestClient:
	"""Create a client of a server that runs the given graphs and needs no Postgres or bucket.

	Args:
		graph_definitions: The graphs the server can run.
		checkpointer: The checkpointer those graphs were built with, such as `InMemorySaver`.
		run_history: Where the server saves threads and runs. A new fake when omitted.
		file_library: Where the server keeps files. A new fake when omitted.
		authenticator: What names the user of each request. Every request acts for the
			local user when omitted, as on a server without sign-in.
		settings: The settings of the server. Those of `config.toml` when omitted.
		graph_adapters: The graph adapter of each graph that has one, keyed by graph name.
			Every other graph gets the one the registry of graph adapters gives it.
		server_dependencies_type: The class of the server dependencies, which a test
			subclasses to add the fake of the stored data its graph adapter reaches.

	Returns:
		The client, whose server starts when the client is entered as a context manager.
	"""
	authenticator = authenticator or LocalUserAuthenticator()
	graph_adapters = graph_adapters or {}

	server_dependencies = server_dependencies_type(
		graph_definitions={
			graph_definition.graph_name: graph_definition for graph_definition in graph_definitions
		},
		graph_adapters={
			graph_definition.graph_name: graph_adapters.get(
				graph_definition.graph_name, read_graph_adapter(graph_definition.graph_name)
			)
			for graph_definition in graph_definitions
		},
		run_history=run_history or FakeRunHistory(),
		file_library=file_library or FakeFileLibrary(file_settings=settings.files),
		checkpointer=checkpointer,
		authenticator=authenticator,
		sign_in_settings=SignInSettings(is_sign_in_required=authenticator.is_sign_in_required),
	)

	@asynccontextmanager
	async def open_server_dependencies(settings: Settings) -> AsyncGenerator[ServerDependencies]:
		yield server_dependencies

	return TestClient(create_app(settings, open_server_dependencies))
