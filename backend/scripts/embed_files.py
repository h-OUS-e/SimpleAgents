"""Embed every saved file that should have an embedding and has none.

Run from the `backend/` folder with `uv run python -m scripts.embed_files`. Run it after an
embedding failed, after `FILE_EMBEDDING_MODEL` changed, or after a content type was added to
`EMBEDDED_FILE_CONTENT_TYPES`. It calls the embedding model once per file, which is billed.
"""

import asyncio
import sys

from dotenv import load_dotenv

from app.database.database import create_database
from app.database.file_bucket import create_file_bucket
from app.database.file_embedder import create_file_embedder
from app.database.postgres_file_library import PostgresFileLibrary


# Embed the files without an embedding pass by pass, and return how many were embedded
async def embed_files() -> int:
	file_embedder = create_file_embedder()
	if file_embedder is None:
		sys.exit(
			"No file can be embedded. Set GOOGLE_API_KEY in backend/.env, and list at least one "
			"content type in EMBEDDED_FILE_CONTENT_TYPES in config.py."
		)

	database = create_database()
	await database.open()
	try:
		file_library = PostgresFileLibrary(database, create_file_bucket(), file_embedder)

		# Stop at the first pass that embeds nothing, so a file that keeps failing ends the loop
		embedded_file_count = 0
		while (pass_file_count := await file_library.embed_missing_files()) > 0:
			embedded_file_count += pass_file_count
			print(f"embedded {embedded_file_count} files so far", flush=True)
		return embedded_file_count
	finally:
		await database.close()


if __name__ == "__main__":
	# Load the database address, the file bucket settings and the API key, as the server does
	load_dotenv()

	# Run on a selector event loop, which psycopg requires on Windows
	embedded_file_count = asyncio.run(embed_files(), loop_factory=asyncio.SelectorEventLoop)
	print(f"embedded {embedded_file_count} files")
