"""Define what is saved about files, and the interface the api layer reaches them through."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel

from app.database.tables.table_row import create_row_id
from app.ports.file_storage import FileContent, MissingFileError


class SavedFile(BaseModel):
	file_id: UUID
	content_type: str
	byte_size: int
	file_name: str | None
	# Names the run that made the file, or None for a file a user uploaded
	run_id: UUID | None
	created_at: datetime
	updated_at: datetime


class SimilarFile(BaseModel):
	saved_file: SavedFile
	# Holds how alike the two files are, where 1 means their embeddings point the same way
	similarity: float


class FileLibraryError(ValueError):
	"""Report a file that the file library refuses to save or cannot search with."""


class FileLibrary(Protocol):
	"""Keep the files of every owner, each as bytes in a bucket and a row that describes them."""

	async def save_file(
		self,
		owner_id: UUID,
		file_id: UUID,
		file_bytes: bytes,
		content_type: str,
		file_name: str | None = None,
		run_id: UUID | None = None,
	) -> SavedFile:
		"""Save a file, or return it unchanged when the owner already saved a file with this id.

		Args:
			owner_id: The user the file belongs to.
			file_id: The id of the file, which the frontend chooses for an upload.
			file_bytes: The bytes of the file.
			content_type: The media type of the bytes, such as `image/png`.
			file_name: A name to show for the file.
			run_id: The run that made the file, omitted for an upload.

		Returns:
			The saved file. A repeated upload returns the file saved the first time.

		Raises:
			FileLibraryError: Another user already has a file with this id.
		"""
		...

	# Return the bytes of a file and their content type, or None when the owner has no such file
	async def read_file(self, owner_id: UUID, file_id: UUID) -> FileContent | None: ...

	# Return a link that loads the file for a short time, or None when the owner has no such file
	async def create_file_link(self, owner_id: UUID, file_id: UUID) -> str | None: ...

	# Return the files of an owner, the newest first
	async def list_files(self, owner_id: UUID) -> list[SavedFile]: ...

	# Delete a file and its bytes, and return whether the owner had such a file
	async def delete_file(self, owner_id: UUID, file_id: UUID) -> bool: ...

	async def search_similar_files(self, owner_id: UUID, file_id: UUID) -> list[SimilarFile] | None:
		"""Find the files of an owner that are most similar to one of its files.

		Args:
			owner_id: The user whose files are searched.
			file_id: The file to compare the others with.

		Returns:
			The similar files, the most similar first, or None when the owner has no such file.

		Raises:
			FileLibraryError: The file has no embedding, because its content type is not
				embedded or its embedding has not finished.
		"""
		...


class RunFileStorage:
	"""Give one run the file storage port, saving and reading in the file library as its owner."""

	def __init__(self, file_library: FileLibrary, owner_id: UUID, run_id: UUID) -> None:
		self._file_library = file_library
		self._owner_id = owner_id
		self._run_id = run_id

	async def save_file(
		self, file_bytes: bytes, content_type: str, file_name: str | None = None
	) -> UUID:
		file_id = create_row_id()
		await self._file_library.save_file(
			self._owner_id, file_id, file_bytes, content_type, file_name, self._run_id
		)
		return file_id

	async def read_file(self, file_id: UUID) -> FileContent:
		file_content = await self._file_library.read_file(self._owner_id, file_id)
		if file_content is None:
			raise MissingFileError(f"no file with file_id '{file_id}'")
		return file_content
