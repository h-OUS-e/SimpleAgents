"""Define what the server needs for as long as it runs."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver

from app.database.file_library import FileLibrary
from app.database.run_history import RunHistory
from app.database.user_deleter import UserDeleter
from app.graphs.graph_definition import GraphDefinition
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.run_triggers.run_trigger import RunTrigger
from app.server.sign_in.authenticator import Authenticator
from app.server.sign_in.sign_in_settings import SignInSettings
from app.settings import Settings


@dataclass(frozen=True)
class ServerDependencies:
	# Holds every graph the server can run, keyed by graph name
	graph_definitions: Mapping[str, GraphDefinition]
	# Holds the graph adapter of every graph the server can run, keyed by graph name
	graph_adapters: Mapping[str, GraphAdapter]
	# Holds the run trigger of every graph that starts by itself
	run_triggers: Sequence[RunTrigger]
	run_history: RunHistory
	file_library: FileLibrary
	# Keeps the checkpoints of every graph that has them, so a deleted thread loses them too
	checkpointer: BaseCheckpointSaver
	# Deletes a user with everything the backend keeps for them
	user_deleter: UserDeleter
	# Names the user each request and each connection acts for
	authenticator: Authenticator
	# Tells the frontend whether to sign the user in, and where
	sign_in_settings: SignInSettings


# Opens the server dependencies from the settings on start and releases them when the server stops
ServerDependenciesOpener = Callable[[Settings], AbstractAsyncContextManager[ServerDependencies]]
