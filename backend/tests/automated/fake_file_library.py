"""Provide a file library that keeps everything in memory, so tests need no Postgres or bucket."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from app.database.file_embedder import FileEmbedder
from app.database.file_library import FileLibraryError, SavedFile, SimilarFile
from app.ports.file_storage import FileContent
from app.settings import FileSettings
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_file_embedder import FakeFileEmbedder

# Starts every file link the fake creates, so a test can tell a link from any other text
FAKE_FILE_LINK_PREFIX = "memory://files/"


@dataclass(frozen=True)
class _FakeFile:
	owner_id: UUID
	saved_file: SavedFile
	file_bytes: bytes
	# Holds the embedding of the file, or None when its content type is not embedded
	embedding: list[float] | None


# Return the cosine similarity of two embeddings, where 1 means they point the same way
def compute_similarity(embedding: list[float], other_embedding: list[float]) -> float:
	dot_product = sum(
		value * other for value, other in zip(embedding, other_embedding, strict=True)
	)
	length = math.hypot(*embedding) * math.hypot(*other_embedding)
	return dot_product / length


class FakeFileLibrary:
	"""Keep files in memory under the rules the Postgres file library enforces.

	A file whose content type is embedded gets its embedding while it is saved, so a test
	never waits for one.
	"""

	def __init__(
		self,
		file_embedder: FileEmbedder | None = None,
		file_settings: FileSettings = DEFAULT_SETTINGS.files,
	) -> None:
		self._files: dict[UUID, _FakeFile] = {}
		self._file_embedder = file_embedder or FakeFileEmbedder()
		self._file_settings = file_settings

	async def save_file(
		self,
		owner_id: UUID,
		file_id: UUID,
		file_bytes: bytes,
		content_type: str,
		file_name: str | None = None,
		run_id: UUID | None = None,
	) -> SavedFile:
		# Return a file this owner already saved as it is, and refuse the id of another user
		file = self._files.get(file_id)
		if file is not None:
			if file.owner_id != owner_id:
				raise FileLibraryError(f"file_id '{file_id}' is already in use")
			return file.saved_file

		now = datetime.now(UTC)
		saved_file = SavedFile(
			file_id=file_id,
			content_type=content_type,
			byte_size=len(file_bytes),
			file_name=file_name,
			run_id=run_id,
			created_at=now,
			updated_at=now,
		)
		embedding = None
		if content_type in self._file_settings.embedded_file_content_types:
			embedding = await self._file_embedder.embed_file(file_bytes, content_type)

		self._files[file_id] = _FakeFile(owner_id, saved_file, file_bytes, embedding)
		return saved_file

	async def read_file(self, owner_id: UUID, file_id: UUID) -> FileContent | None:
		file = self._get_file(owner_id, file_id)
		if file is None:
			return None
		return FileContent(file_bytes=file.file_bytes, content_type=file.saved_file.content_type)

	async def create_file_link(self, owner_id: UUID, file_id: UUID) -> str | None:
		if self._get_file(owner_id, file_id) is None:
			return None
		return f"{FAKE_FILE_LINK_PREFIX}{owner_id}/{file_id}"

	async def list_files(self, owner_id: UUID) -> list[SavedFile]:
		return [
			file.saved_file for file in reversed(self._files.values()) if file.owner_id == owner_id
		]

	async def delete_file(self, owner_id: UUID, file_id: UUID) -> bool:
		if self._get_file(owner_id, file_id) is None:
			return False
		del self._files[file_id]
		return True

	async def search_similar_files(self, owner_id: UUID, file_id: UUID) -> list[SimilarFile] | None:
		file = self._get_file(owner_id, file_id)
		if file is None:
			return None
		if file.embedding is None:
			raise FileLibraryError(f"file '{file_id}' has no embedding to compare with")

		# Compare the file with every other embedded file of the same owner
		similar_files = [
			SimilarFile(
				saved_file=other_file.saved_file,
				similarity=compute_similarity(file.embedding, other_file.embedding),
			)
			for other_file in self._files.values()
			if other_file.owner_id == owner_id
			and other_file.embedding is not None
			and other_file is not file
		]
		similar_files.sort(key=lambda similar_file: similar_file.similarity, reverse=True)
		return similar_files[: self._file_settings.max_similar_files]

	# Return a file of this owner, or None when the owner has no such file
	def _get_file(self, owner_id: UUID, file_id: UUID) -> _FakeFile | None:
		file = self._files.get(file_id)
		return file if file is not None and file.owner_id == owner_id else None
