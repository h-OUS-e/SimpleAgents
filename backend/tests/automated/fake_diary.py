"""Provide a diary kept in memory, the stored data the graph adapter of the diary graph reaches."""

from uuid import UUID


class FakeDiary:
	"""Keep the entries of each thread of each owner, and which owners let others read their files.

	An app would keep these in tables of its own, behind an interface in the server dependencies.
	"""

	def __init__(self) -> None:
		self._entry_texts: dict[tuple[UUID, UUID], list[str]] = {}

		# Holds each pair of the owner who shares their files and the owner who may read them
		self._file_shares: set[tuple[UUID, UUID]] = set()

	# Add an entry to the end of a thread of this owner
	async def save_entry(self, owner_id: UUID, thread_id: UUID, entry_text: str) -> None:
		self._entry_texts.setdefault((owner_id, thread_id), []).append(entry_text)

	# Return the entries of a thread of this owner, the oldest first
	async def list_entries(self, owner_id: UUID, thread_id: UUID) -> list[str]:
		return list(self._entry_texts.get((owner_id, thread_id), []))

	# Let one owner read the files of another
	def share_files(self, sharing_owner_id: UUID, reading_owner_id: UUID) -> None:
		self._file_shares.add((sharing_owner_id, reading_owner_id))

	# Return whether one owner lets another read their files
	async def has_shared_files(self, sharing_owner_id: UUID, reading_owner_id: UUID) -> bool:
		return (sharing_owner_id, reading_owner_id) in self._file_shares
