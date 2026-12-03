"""Give the diary review graph a graph adapter that loads the unreviewed entries of the diary."""

from typing import Any
from uuid import UUID

from app.database.run_history import FinishedRunStatus
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.runs.partial_output import PartialOutput
from app.server.server_dependencies import ServerDependencies
from tests.automated.diary_graph_adapter import read_diary


class DiaryReviewGraphAdapter(GraphAdapter):
	"""Load the unreviewed entries of the owner before a run, and mark them reviewed after."""

	async def adapt_graph_input(
		self,
		graph_input: dict[str, Any],
		*,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> dict[str, Any]:
		unreviewed_entries = await read_diary(server_dependencies).list_unreviewed_entries(owner_id)
		return {
			**graph_input,
			"entry_ids": [str(entry.entry_id) for entry in unreviewed_entries],
			"entry_texts": [entry.entry_text for entry in unreviewed_entries],
		}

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

		# Mark only the entries the review covered, since more may have arrived during the run
		reviewed_entry_ids = [UUID(entry_id) for entry_id in graph_output["reviewed_entry_ids"]]
		await read_diary(server_dependencies).mark_entries_reviewed(owner_id, reviewed_entry_ids)
		return graph_output
