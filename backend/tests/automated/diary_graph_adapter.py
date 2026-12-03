"""Give the diary graph a graph adapter that reaches a fake diary, as an app reaches its tables."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.database.file_library import RunFileStorage
from app.database.run_history import FinishedRunStatus
from app.graphs.run_context import RunContext
from app.server.adapters.graphs.graph_adapter import GraphAdapter, RunRefusedError
from app.server.runs.partial_output import PartialOutput
from app.server.server_dependencies import ServerDependencies
from tests.automated.fake_diary import FakeDiary

# Explains a run refused because it names the file of an owner who shared nothing with its owner
FILE_NOT_SHARED_ERROR_MESSAGE = "The owner of that file has not shared their files with you."


@dataclass(frozen=True)
class DiaryServerDependencies(ServerDependencies):
	# Holds the diary, the way an app adds the interface of its own stored data
	diary: FakeDiary = field(default_factory=FakeDiary)


# Return the diary the server dependencies hold
def read_diary(server_dependencies: ServerDependencies) -> FakeDiary:
	assert isinstance(server_dependencies, DiaryServerDependencies)
	return server_dependencies.diary


class DiaryGraphAdapter(GraphAdapter):
	"""Load the earlier entries and check a file share before a run, and save the summary after."""

	async def adapt_graph_input(
		self,
		graph_input: dict[str, Any],
		*,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> dict[str, Any]:
		diary = read_diary(server_dependencies)

		# Refuse to read a file of another owner who has not shared their files with this one
		sharing_owner_id = graph_input["sharing_owner_id"]
		if sharing_owner_id is not None and not await diary.has_shared_files(
			UUID(sharing_owner_id), owner_id
		):
			raise RunRefusedError(FILE_NOT_SHARED_ERROR_MESSAGE)

		# Load the earlier entries of the thread, then save the new entry after them
		earlier_entry_texts = await diary.list_entries(owner_id, thread_id)
		await diary.save_entry(owner_id, thread_id, graph_input["entry_text"])
		return {**graph_input, "earlier_entry_texts": earlier_entry_texts}

	def build_run_context(
		self,
		graph_input: dict[str, Any],
		*,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> RunContext:
		# Read files as the sharing owner when one is named, whose share was checked before
		sharing_owner_id = graph_input["sharing_owner_id"]
		file_owner_id = owner_id if sharing_owner_id is None else UUID(sharing_owner_id)
		return RunContext(
			file_storage=RunFileStorage(server_dependencies.file_library, file_owner_id, run_id)
		)

	async def adapt_graph_output(
		self,
		run_status: FinishedRunStatus,
		graph_output: dict[str, Any] | None,
		*,
		partial_output: PartialOutput,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> dict[str, Any] | None:
		if run_status != "completed" or graph_output is None:
			return graph_output

		# Save the summary as an entry of its own, and report how many entries the thread holds
		diary = read_diary(server_dependencies)
		await diary.save_entry(owner_id, thread_id, graph_output["summary_text"])
		entry_count = len(await diary.list_entries(owner_id, thread_id))
		return {**graph_output, "entry_count": entry_count}
