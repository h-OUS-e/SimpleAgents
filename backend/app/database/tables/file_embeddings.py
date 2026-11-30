"""Read and write the file_embeddings table, and find the files whose embeddings are close."""

import json
from collections.abc import Sequence
from typing import Any, ClassVar
from uuid import UUID

from psycopg.rows import class_row
from pydantic import field_validator

from app.database.database import DatabaseConnection
from app.database.tables.files import FileRow
from app.database.tables.table_row import OwnedTableRow

# Holds how many numbers each embedding has, which the vector column of the table fixes
FILE_EMBEDDING_SIZE = 768


class FileEmbeddingRow(OwnedTableRow):
	table_name: ClassVar[str] = "file_embeddings"

	file_id: UUID
	embedding_model: str
	embedding: list[float]

	# Read the text Postgres returns for a vector, which is written like a JSON list
	@field_validator("embedding", mode="before")
	@classmethod
	def parse_embedding(cls, embedding: Any) -> Any:
		return json.loads(embedding) if isinstance(embedding, str) else embedding


# Write an embedding the way Postgres reads a vector
def format_embedding(embedding: Sequence[float]) -> str:
	return "[" + ",".join(str(value) for value in embedding) + "]"


# Save the embedding of a file, replacing the one an earlier model made
async def save_file_embedding(
	database_connection: DatabaseConnection,
	file_embedding_id: UUID,
	owner_id: UUID,
	file_id: UUID,
	embedding_model: str,
	embedding: Sequence[float],
) -> None:
	await database_connection.execute(
		"insert into file_embeddings (id, owner_id, file_id, embedding_model, embedding) "
		"values (%s, %s, %s, %s, %s::extensions.vector) "
		"on conflict (file_id) do update "
		"set embedding_model = excluded.embedding_model, embedding = excluded.embedding",
		(file_embedding_id, owner_id, file_id, embedding_model, format_embedding(embedding)),
	)


# Return the embedding row of a file, or None when the file has none the transaction may read
async def get_file_embedding(
	database_connection: DatabaseConnection, file_id: UUID
) -> FileEmbeddingRow | None:
	async with database_connection.cursor(row_factory=class_row(FileEmbeddingRow)) as cursor:
		await cursor.execute("select * from file_embeddings where file_id = %s", (file_id,))
		return await cursor.fetchone()


async def search_similar_files(
	database_connection: DatabaseConnection, file_id: UUID, max_files: int
) -> list[tuple[FileRow, float]]:
	"""Find the files whose embeddings are closest to the embedding of one file.

	Args:
		database_connection: The transaction to search in, which sees the files of one owner.
		file_id: The file to compare every other file with.
		max_files: The most files to return.

	Returns:
		Each similar file with its similarity, the most similar first. The similarity is the
		cosine similarity of the two embeddings, where 1 means they point the same way. Only
		embeddings of the model that embedded the file itself are compared.
	"""
	cursor = await database_connection.execute(
		"select files.*, "
		"1 - (other_embedding.embedding operator(extensions.<=>) file_embedding.embedding) "
		"as similarity "
		"from file_embeddings as file_embedding "
		"join file_embeddings as other_embedding "
		"on other_embedding.file_id <> file_embedding.file_id "
		"and other_embedding.embedding_model = file_embedding.embedding_model "
		"join files on files.id = other_embedding.file_id "
		"where file_embedding.file_id = %s "
		"order by other_embedding.embedding operator(extensions.<=>) file_embedding.embedding "
		"limit %s",
		(file_id, max_files),
	)

	similar_files: list[tuple[FileRow, float]] = []
	for similar_file in await cursor.fetchall():
		similarity = similar_file.pop("similarity")
		similar_files.append((FileRow(**similar_file), similarity))
	return similar_files


# Return the files of these content types that this model has not embedded, the oldest first
async def list_files_without_embedding(
	database_connection: DatabaseConnection,
	content_types: Sequence[str],
	embedding_model: str,
	max_files: int,
) -> list[FileRow]:
	async with database_connection.cursor(row_factory=class_row(FileRow)) as cursor:
		await cursor.execute(
			"select files.* from files "
			"left join file_embeddings on file_embeddings.file_id = files.id "
			"and file_embeddings.embedding_model = %s "
			"where files.content_type = any(%s) and file_embeddings.id is null "
			"order by files.created_at limit %s",
			(embedding_model, list(content_types), max_files),
		)
		return await cursor.fetchall()
