"""Define what lets the server start a run of one graph by itself, for an owner whose run is due."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar, Literal
from uuid import UUID

# Import for annotations only, since the server dependencies hold every run trigger
if TYPE_CHECKING:
	from app.server.server_dependencies import ServerDependencies


# Names the moment of a run of `checked_after_graph_name` at which the server checks a run trigger
RunTriggerCheckMoment = Literal["graph_input_adapted", "run_finished"]


class RunTrigger(ABC):
	"""Answer from stored data whether a run of one graph is due, for one owner or for all of them.

	A graph that starts by itself gets a subclass in
	`backend/app/server/run_triggers/<graph_name>.py`, listed in `RUN_TRIGGERS` in
	`backend/app/server/run_triggers/registry.py`. The server checks it for the owner of every run
	of `checked_after_graph_name` at the moment `checked_when` names, and for every owner each
	time its timer ticks. It then starts a run of `graph_name` for each owner who has a run due
	and no run of this run trigger in progress.

	`checked_when` names one of two moments. `"graph_input_adapted"` is once the run has adapted
	its graph input, so what `adapt_graph_input` saved exists and the triggered run starts while
	that run is still in progress. `"run_finished"` is once the run has finished.

	A triggered run is an ordinary run. It continues the thread of `graph_name` that the owner
	used last, or a new one on the first run, and starts from an empty graph input that the graph
	adapter fills. A run trigger reaches stored data through the interfaces in the server
	dependencies, like a graph adapter, so a test runs it on fakes.
	"""

	# Names the graph the run trigger starts, whose graph input schema must accept an empty input
	graph_name: ClassVar[str]
	# Names the graph whose runs make the server check the run trigger
	checked_after_graph_name: ClassVar[str]
	# Names the moment of such a run at which the server checks the run trigger
	checked_when: ClassVar[RunTriggerCheckMoment] = "run_finished"

	@abstractmethod
	async def is_run_due(self, owner_id: UUID, *, server_dependencies: ServerDependencies) -> bool:
		"""Return whether a run of the graph is due for one owner.

		The server calls this at the moment `checked_when` names of a run of
		`checked_after_graph_name`. At `"graph_input_adapted"` that is once `adapt_graph_input`
		has returned, and never for a run it refused or failed. At `"run_finished"` that is once
		the run has finished, in any status, since a cancelled or failed run may still have
		saved data. The server also calls this once a triggered run of this run trigger has
		finished, when it skipped a check for the owner while that run was in progress.

		Args:
			owner_id: The owner of the checked run, whose stored data this may read.
			server_dependencies: The interfaces of the stored data this may reach.

		Returns:
			Whether to start a run for the owner. Answer from stored data alone, since nothing
			the server holds in memory outlives it.
		"""

	@abstractmethod
	async def list_due_owner_ids(self, *, server_dependencies: ServerDependencies) -> list[UUID]:
		"""Return every owner for whom a run of the graph is due.

		The server calls this each time its timer ticks, which catches a run that falls due
		while no run is ending, such as one due once the oldest message has waited ten minutes.

		Args:
			server_dependencies: The interfaces of the stored data this may reach. The query
				belongs to no owner, so the interface reads it in a backend transaction.

		Returns:
			The owners for whom a run is due, answered from stored data alone.
		"""
