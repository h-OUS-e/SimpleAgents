"""Provide a file embedder that returns scripted embeddings, so tests call no embedding model."""

from app.database.tables.file_embeddings import FILE_EMBEDDING_SIZE

FAKE_EMBEDDING_MODEL = "fake-embedding-model"


# Return an embedding of the size the table holds, from its first values and zeros after them
def build_embedding(*first_values: float) -> list[float]:
	return [*first_values, *([0.0] * (FILE_EMBEDDING_SIZE - len(first_values)))]


class FakeFileEmbedder:
	"""Return the embedding scripted for the bytes of a file, or raise the scripted error."""

	def __init__(
		self,
		embeddings_by_file_bytes: dict[bytes, list[float]] | None = None,
		embedding_model: str = FAKE_EMBEDDING_MODEL,
	) -> None:
		self.embedding_model = embedding_model
		self.embedded_file_bytes: list[bytes] = []

		# Set an error here to make every embedding fail until it is set back to None
		self.error: Exception | None = None

		self._embeddings_by_file_bytes = embeddings_by_file_bytes or {}

	async def embed_file(self, file_bytes: bytes, content_type: str) -> list[float]:
		self.embedded_file_bytes.append(file_bytes)
		if self.error is not None:
			raise self.error

		# Give bytes that have no scripted embedding the same one, so they compare as identical
		return self._embeddings_by_file_bytes.get(file_bytes, build_embedding(1.0))
