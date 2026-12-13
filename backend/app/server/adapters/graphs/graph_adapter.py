"""Define the work around a run of one graph that needs stored data, with defaults for any graph."""

from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.database.file_library import RunFileStorage
from app.database.run_history import FinishedRunStatus
from app.graphs.run_context import RunContext
from app.server.runs.partial_output import PartialOutput

# Import for annotations only, since the server dependencies hold every graph adapter
if TYPE_CHECKING:
	from app.server.server_dependencies import ServerDependencies


class RunRefusedError(Exception):
	"""Refuse a run before its graph executes, with a message the run-error server event carries."""


class GraphAdapter:
	"""Adapt the graph input before a run, build its run context, and adapt its graph output after.

	A graph that needs stored data around its runs gets a subclass in
	`backend/app/server/adapters/graphs/<graph_name>.py` that overrides what it needs. Every
	other graph uses this class, which passes the graph input and the graph output through and
	gives the run a file storage that acts for its owner. A graph adapter reaches stored data
	through the interfaces in the server dependencies, so a test runs it on fakes.
	"""

	async def adapt_graph_input(
		self,
		graph_input: dict[str, Any],
		*,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> dict[str, Any]:
		"""Turn the graph input the run was given into the graph input the graph receives.

		Args:
			graph_input: The graph input the frontend sent, or the empty graph input of a run
				a run trigger started, validated against the graph input schema. The run
				history saves this one, never the adapted one.
			owner_id: The user the run acts for, whose stored data this may read and write.
			thread_id: The thread the run continues.
			run_id: The run being started.
			server_dependencies: The interfaces of the stored data this may reach.

		Returns:
			The graph input the graph receives.

		Raises:
			RunRefusedError: The run must not go ahead. It ends with a run-error that carries
				the message of the error.
		"""
		return graph_input

	def build_run_context(
		self,
		graph_input: dict[str, Any],
		*,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> RunContext:
		"""Build the run context of the run, with its ports.

		Args:
			graph_input: The adapted graph input, which may name another owner whose share
				`adapt_graph_input` has checked.
			owner_id: The user who started the run.
			thread_id: The thread the run continues.
			run_id: The run being started.
			server_dependencies: The interfaces the ports are built on.

		Returns:
			The run context. Its ports may act for another owner than the owner of the run.
			The run fills `steer_texts` and `hold_moments` itself.
		"""
		return RunContext(
			file_storage=RunFileStorage(server_dependencies.file_library, owner_id, run_id)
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
		"""Save the rows the app keeps from a finished run, and return its graph output.

		The run calls this once for every run it saved the start of, however the run ended.
		This default ignores the partial output, so a cancelled or failed run keeps no graph
		output.

		Args:
			run_status: How the run ended.
			graph_output: What `build_graph_output` picked from the final graph state, or None
				when the run did not complete.
			partial_output: What every task streamed before the run ended, which a cancelled
				or failed run has instead of a graph output. It has no task output when the run
				ended before its graph executed.
			owner_id: The user who started the run, whose stored data this may write.
			thread_id: The thread the run continued.
			run_id: The run that finished.
			server_dependencies: The interfaces of the stored data this may reach.

		Returns:
			The graph output that the run history saves. The run-finish server event of a
			completed or cancelled run reports it, and the run-error of a failed run does not.
			An error raised for a cancelled or failed run is logged, and the run is saved
			without a graph output.
		"""
		return graph_output
