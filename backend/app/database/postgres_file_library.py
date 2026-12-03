"""Keep files as rows in Postgres and bytes in the file bucket, and embed them in the background."""

import asyncio
import logging
from uuid import UUID

from app.database.database import Database
from app.database.file_bucket import FileBucket
from app.database.file_embedder import FileEmbedder
from app.database.file_library import FileLibraryError, SavedFile, SimilarFile
from app.database.tables import file_embeddings, files
from app.database.tables.files import FileRow
from app.database.tables.table_row import create_row_id
from app.ports.file_storage import FileContent
from app.settings import FileSettings

logger = logging.getLogger(__name__)


# Describe a file row the way the server reports a saved file
def build_saved_file(file: FileRow) -> SavedFile:
	return SavedFile(
		file_id=file.id,
		content_type=file.content_type,
		byte_size=file.byte_size,
		file_name=file.file_name,
		run_id=file.run_id,
		created_at=file.created_at,
		updated_at=file.updated_at,
	)


# Return the prefix every file key of an owner starts with
def build_owner_file_key_prefix(owner_id: UUID) -> str:
	return f"{owner_id}/"


# Return the file key of a file, which keeps the files of each owner under a prefix of their own
def build_file_key(owner_id: UUID, file_id: UUID) -> str:
	return f"{build_owner_file_key_prefix(owner_id)}{file_id}"


class PostgresFileLibrary:
	"""Keep the row of each file in the files table and its bytes in the file bucket.

	A saved file whose content type is embedded gets its embedding in a background task, so
	saving never waits for the embedding model. A failed embedding leaves the file saved,
	and `embed_missing_files` embeds it later.
	"""

	def __init__(
		self,
		database: Database,
		file_bucket: FileBucket,
		file_embedder: FileEmbedder | None,
		file_settings: FileSettings,
	) -> None:
		self._database = database
		self._file_bucket = file_bucket
		self._file_embedder = file_embedder
		self._file_settings = file_settings

		# Hold every embedding in progress, so none is dropped before it has finished
		self._embedding_tasks: set[asyncio.Task[None]] = set()

	# ------------------------------------------------------------------
	# Files
	# ------------------------------------------------------------------

	async def save_file(
		self,
		owner_id: UUID,
		file_id: UUID,
		file_bytes: bytes,
		content_type: str,
		file_name: str | None = None,
		run_id: UUID | None = None,
	) -> SavedFile:
		# Return a file this owner already saved as it is, which is what a repeated upload asks for
		saved_file = await self._get_file(owner_id, file_id)
		if saved_file is not None:
			return build_saved_file(saved_file)

		# Put the bytes in the bucket before the row exists, so no row is ever without its bytes
		file_key = build_file_key(owner_id, file_id)
		await self._file_bucket.put_file(file_key, file_bytes, content_type)

		# Create the row, then read it the way its owner sees it
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			await files.create_file(
				database_connection,
				file_id,
				owner_id,
				content_type,
				len(file_bytes),
				file_name,
				run_id,
			)
			saved_file = await files.get_file(database_connection, file_id)

		# Refuse a file the owner cannot read, which is one another user saved under this id
		if saved_file is None:
			await self._file_bucket.delete_file(file_key)
			raise FileLibraryError(f"file_id '{file_id}' is already in use")

		self._start_embedding(owner_id, file_id, file_bytes, content_type)
		return build_saved_file(saved_file)

	async def read_file(self, owner_id: UUID, file_id: UUID) -> FileContent | None:
		saved_file = await self._get_file(owner_id, file_id)
		if saved_file is None:
			return None

		file_bytes = await self._file_bucket.get_file(build_file_key(owner_id, file_id))
		if file_bytes is None:
			return None
		return FileContent(file_bytes=file_bytes, content_type=saved_file.content_type)

	async def create_file_link(self, owner_id: UUID, file_id: UUID) -> str | None:
		if await self._get_file(owner_id, file_id) is None:
			return None
		return self._file_bucket.create_file_link(
			build_file_key(owner_id, file_id), self._file_settings.file_link_seconds
		)

	async def list_files(self, owner_id: UUID) -> list[SavedFile]:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			listed_files = await files.list_files(
				database_connection, self._file_settings.max_listed_files
			)
		return [build_saved_file(file) for file in listed_files]

	async def delete_file(self, owner_id: UUID, file_id: UUID) -> bool:
		# Delete the row first, so a failure leaves bytes nobody refers to and never a broken file
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			was_deleted = await files.delete_file(database_connection, file_id)

		if was_deleted:
			await self._file_bucket.delete_file(build_file_key(owner_id, file_id))
		return was_deleted

	# ------------------------------------------------------------------
	# Similar files
	# ------------------------------------------------------------------

	async def search_similar_files(self, owner_id: UUID, file_id: UUID) -> list[SimilarFile] | None:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			if await files.get_file(database_connection, file_id) is None:
				return None

			# Refuse a file without an embedding, since no other file can be compared with it
			if await file_embeddings.get_file_embedding(database_connection, file_id) is None:
				raise FileLibraryError(f"file '{file_id}' has no embedding to compare with")

			similar_files = await file_embeddings.search_similar_files(
				database_connection, file_id, self._file_settings.max_similar_files
			)

		return [
			SimilarFile(saved_file=build_saved_file(file), similarity=similarity)
			for file, similarity in similar_files
		]

	# ------------------------------------------------------------------
	# Embeddings
	# ------------------------------------------------------------------

	# Wait until every embedding that was started has finished or failed
	async def wait_for_embeddings(self) -> None:
		while self._embedding_tasks:
			await asyncio.wait(tuple(self._embedding_tasks))

	async def embed_missing_files(self, owner_id: UUID | None = None) -> int:
		"""Embed the files that should have an embedding and have none.

		Args:
			owner_id: The user whose files to embed. The files of every user when omitted.

		Returns:
			How many files were embedded in this pass, which covers at most
			`max_files_embedded_per_pass` files.
		"""
		if self._file_embedder is None:
			return 0

		# Find the files to embed as their owner, or as the backend when they belong to many
		open_transaction = (
			self._database.open_backend_transaction()
			if owner_id is None
			else self._database.open_owner_transaction(owner_id)
		)
		async with open_transaction as database_connection:
			missing_files = await file_embeddings.list_files_without_embedding(
				database_connection,
				self._file_settings.embedded_file_content_types,
				self._file_embedder.embedding_model,
				self._file_settings.max_files_embedded_per_pass,
			)

		# Embed one file at a time, and count the ones whose embedding was saved
		embedded_file_count = 0
		for file in missing_files:
			file_bytes = await self._file_bucket.get_file(build_file_key(file.owner_id, file.id))
			if file_bytes is None:
				logger.warning("file %s has no bytes in the file bucket", file.id)
				continue
			if await self._embed_file(file.owner_id, file.id, file_bytes, file.content_type):
				embedded_file_count += 1
		return embedded_file_count

	# Embed a saved file in the background when its content type is one the settings embed
	def _start_embedding(
		self, owner_id: UUID, file_id: UUID, file_bytes: bytes, content_type: str
	) -> None:
		if (
			self._file_embedder is None
			or content_type not in self._file_settings.embedded_file_content_types
		):
			return

		embedding_task = asyncio.create_task(
			self._embed_file(owner_id, file_id, file_bytes, content_type),
			name=f"embed-file-{file_id}",
		)
		self._embedding_tasks.add(embedding_task)
		embedding_task.add_done_callback(self._embedding_tasks.discard)

	# Embed a file and save its embedding, returning whether both succeeded
	async def _embed_file(
		self, owner_id: UUID, file_id: UUID, file_bytes: bytes, content_type: str
	) -> bool:
		assert self._file_embedder is not None

		try:
			embedding = await self._file_embedder.embed_file(file_bytes, content_type)
			async with self._database.open_owner_transaction(owner_id) as database_connection:
				await file_embeddings.save_file_embedding(
					database_connection,
					create_row_id(),
					owner_id,
					file_id,
					self._file_embedder.embedding_model,
					embedding,
				)
		except Exception:
			# Leave the file saved without an embedding, which `embed_missing_files` adds later
			logger.exception("file %s could not be embedded", file_id)
			return False
		return True

	# ------------------------------------------------------------------
	# Helpers
	# ------------------------------------------------------------------

	# Return the row of a file of this owner, or None when the owner has no such file
	async def _get_file(self, owner_id: UUID, file_id: UUID) -> FileRow | None:
		async with self._database.open_owner_transaction(owner_id) as database_connection:
			return await files.get_file(database_connection, file_id)
