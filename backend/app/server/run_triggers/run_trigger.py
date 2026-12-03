"""Define what lets the server start a run of one graph by itself, for an owner whose run is due."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar
from uuid import UUID

# Import for annotations only, since the server dependencies hold every run trigger
if TYPE_CHECKING:
	from app.server.server_dependencies import ServerDependencies


class RunTrigger(ABC):
	"""Answer from stored data whether a run of one graph is due, for one owner or for all of them.

	A graph that starts by itself gets a subclass in
	`backend/app/server/run_triggers/<graph_name>.py`, listed in `RUN_TRIGGERS` in
	`backend/app/server/run_triggers/registry.py`. The server checks it for the owner of every run
	of `checked_after_graph_name` once that run ends, and for every owner each time its timer
	ticks. It then starts a run of `graph_name` for each owner who has a run due and no run of
	this run trigger in progress.

	A triggered run is an ordinary run. It continues the thread of `graph_name` that the owner
	used last, or a new one on the first run, and starts from an empty graph input that the graph
	adapter fills. A run trigger reaches stored data through the interfaces in the server
	dependencies, like a graph adapter, so a test runs it on fakes.
	"""

	# Names the graph the run trigger starts, whose graph input schema must accept an empty input
	graph_name: ClassVar[str]
	# Names the graph whose runs make the server check the run trigger once they end
	checked_after_graph_name: ClassVar[str]

	@abstractmethod
	async def is_run_due(self, owner_id: UUID, *, server_dependencies: ServerDependencies) -> bool:
		"""Return whether a run of the graph is due for one owner.

		The server calls this after a run of `checked_after_graph_name` ends, in any status,
		since a cancelled or failed run may still have saved data.

		Args:
			owner_id: The owner of the run that ended, whose stored data this may read.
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
