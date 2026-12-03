"""Provide a checkpointer that keeps checkpoints in memory and records every prune."""

from collections.abc import Sequence

from langgraph.checkpoint.memory import InMemorySaver


class FakeCheckpointer(InMemorySaver):
	"""Keep checkpoints in memory, record every prune a run asks for, and apply `delete`.

	`InMemorySaver` has no prune. `delete` deletes the thread here, as Postgres does.
	`keep_latest` is only recorded, since what it leaves is proven on the local Postgres in
	`tests/automated/database/test_checkpointer.py`.
	"""

	def __init__(self) -> None:
		super().__init__()
		# Holds the thread ids and the strategy of every prune, in the order they were asked for
		self.prune_requests: list[tuple[list[str], str]] = []

	async def aprune(self, thread_ids: Sequence[str], *, strategy: str = "keep_latest") -> None:
		self.prune_requests.append((list(thread_ids), strategy))
		if strategy == "delete":
			for thread_id in thread_ids:
				await self.adelete_thread(thread_id)

	# Return how many checkpoints each namespace of a thread holds, leaving out empty namespaces
	def count_checkpoints(self, thread_id: str) -> dict[str, int]:
		return {
			checkpoint_namespace: len(checkpoints)
			for checkpoint_namespace, checkpoints in self.storage.get(thread_id, {}).items()
			if checkpoints
		}
