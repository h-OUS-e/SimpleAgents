"""Turn a file into an embedding, so files that look alike get embeddings that are close."""

import logging
import os
from typing import Protocol

from google import genai
from google.genai import types

from app.database.tables.file_embeddings import FILE_EMBEDDING_SIZE
from app.settings import FileSettings

logger = logging.getLogger(__name__)

GOOGLE_API_KEY_NAME = "GOOGLE_API_KEY"


class FileEmbedder(Protocol):
	# Names the model that makes the embeddings, so embeddings of two models are never compared
	embedding_model: str

	# Return the embedding of a file, as many numbers as the file_embeddings table holds per row
	async def embed_file(self, file_bytes: bytes, content_type: str) -> list[float]: ...


class GoogleFileEmbedder:
	"""Embed files with a Google embedding model, which places images and text in one space."""

	def __init__(self, google_api_key: str, embedding_model: str) -> None:
		self.embedding_model = embedding_model
		self._google_client = genai.Client(api_key=google_api_key)

	async def embed_file(self, file_bytes: bytes, content_type: str) -> list[float]:
		embedding_response = await self._google_client.aio.models.embed_content(
			model=self.embedding_model,
			contents=[types.Part.from_bytes(data=file_bytes, mime_type=content_type)],
			config=types.EmbedContentConfig(output_dimensionality=FILE_EMBEDDING_SIZE),
		)
		return list(embedding_response.embeddings[0].values)


def create_file_embedder(file_settings: FileSettings) -> FileEmbedder | None:
	"""Create the embedder of the model the settings name.

	Args:
		file_settings: The settings that name the embedding model and the content types
			to embed.

	Returns:
		The embedder, or None when the settings embed no content type or the environment
		holds no API key. Files are then saved without an embedding, and
		`scripts.embed_files` embeds them once a key is set.
	"""
	if not file_settings.embedded_file_content_types:
		return None

	# Start without the key, since only similar file search needs the embeddings
	google_api_key = os.getenv(GOOGLE_API_KEY_NAME)
	if not google_api_key:
		logger.warning(
			"%s is not set, so files are saved without an embedding and cannot be compared. "
			"Add it to backend/.env, then run `uv run python -m scripts.embed_files`.",
			GOOGLE_API_KEY_NAME,
		)
		return None

	return GoogleFileEmbedder(google_api_key, file_settings.file_embedding_model)
