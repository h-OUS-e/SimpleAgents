"""Provide a diary kept in memory, the stored data the diary graphs and their run trigger reach."""

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID, uuid4


@dataclass(frozen=True)
class DiaryEntry:
	entry_id: UUID
	owner_id: UUID
	thread_id: UUID
	entry_text: str


class FakeDiary:
	"""Keep the entries of each owner, which of them were reviewed, and who shares their files.

	An app would keep these in tables of its own, behind an interface in the server dependencies.
	"""

	def __init__(self) -> None:
		# Holds every entry of every owner, the oldest first
		self._entries: list[DiaryEntry] = []
		self._reviewed_entry_ids: set[UUID] = set()

		# Holds each pair of the owner who shares their files and the owner who may read them
		self._file_shares: set[tuple[UUID, UUID]] = set()

	# ------------------------------------------------------------------
	# Entries
	# ------------------------------------------------------------------

	# Add an entry to the end of a thread of this owner
	async def save_entry(self, owner_id: UUID, thread_id: UUID, entry_text: str) -> None:
		self._entries.append(DiaryEntry(uuid4(), owner_id, thread_id, entry_text))

	# Return the entry texts of a thread of this owner, the oldest first
	async def list_entries(self, owner_id: UUID, thread_id: UUID) -> list[str]:
		return [
			entry.entry_text
			for entry in self._entries
			if entry.owner_id == owner_id and entry.thread_id == thread_id
		]

	# ------------------------------------------------------------------
	# Reviews
	# ------------------------------------------------------------------

	# Return the entries of every thread of this owner that no review has covered, the oldest first
	async def list_unreviewed_entries(self, owner_id: UUID) -> list[DiaryEntry]:
		return [
			entry
			for entry in self._entries
			if entry.owner_id == owner_id and entry.entry_id not in self._reviewed_entry_ids
		]

	# Return every owner with at least this many unreviewed entries, as a backend transaction reads
	async def list_owner_ids_with_unreviewed_entries(self, min_entry_count: int) -> list[UUID]:
		unreviewed_entry_counts: dict[UUID, int] = {}
		for entry in self._entries:
			if entry.entry_id not in self._reviewed_entry_ids:
				unreviewed_entry_counts[entry.owner_id] = (
					unreviewed_entry_counts.get(entry.owner_id, 0) + 1
				)
		return [
			owner_id
			for owner_id, unreviewed_entry_count in unreviewed_entry_counts.items()
			if unreviewed_entry_count >= min_entry_count
		]

	# Mark these entries of this owner as reviewed
	async def mark_entries_reviewed(self, owner_id: UUID, entry_ids: Collection[UUID]) -> None:
		self._reviewed_entry_ids.update(
			entry.entry_id
			for entry in self._entries
			if entry.owner_id == owner_id and entry.entry_id in entry_ids
		)

	# ------------------------------------------------------------------
	# File shares
	# ------------------------------------------------------------------

	# Let one owner read the files of another
	def share_files(self, sharing_owner_id: UUID, reading_owner_id: UUID) -> None:
		self._file_shares.add((sharing_owner_id, reading_owner_id))

	# Return whether one owner lets another read their files
	async def has_shared_files(self, sharing_owner_id: UUID, reading_owner_id: UUID) -> bool:
		return (sharing_owner_id, reading_owner_id) in self._file_shares
