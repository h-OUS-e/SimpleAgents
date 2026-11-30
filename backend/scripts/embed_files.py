"""Embed every saved file that should have an embedding and has none.

Run from the `backend/` folder with `uv run python -m scripts.embed_files`. Run it after an
embedding failed, after `file_embedding_model` changed, or after a content type was added to
`embedded_file_content_types` in `config.toml`. It calls the embedding model once per file,
which is billed. The settings are read from `config.toml` unless `--settings-path` names
another file.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

from app.database.database import create_database
from app.database.file_bucket import create_file_bucket
from app.database.file_embedder import create_file_embedder
from app.database.postgres_file_library import PostgresFileLibrary
from app.settings import DEFAULT_SETTINGS_PATH, Settings, load_settings


# Embed the files without an embedding pass by pass, and return how many were embedded
async def embed_files(settings: Settings) -> int:
	file_embedder = create_file_embedder(settings.files)
	if file_embedder is None:
		sys.exit(
			"No file can be embedded. Set GOOGLE_API_KEY in backend/.env, and list at least one "
			"content type in embedded_file_content_types in config.toml."
		)

	database = create_database(settings.database)
	await database.open()
	try:
		file_library = PostgresFileLibrary(
			database, create_file_bucket(settings.files), file_embedder, settings.files
		)

		# Stop at the first pass that embeds nothing, so a file that keeps failing ends the loop
		embedded_file_count = 0
		while (pass_file_count := await file_library.embed_missing_files()) > 0:
			embedded_file_count += pass_file_count
			print(f"embedded {embedded_file_count} files so far", flush=True)
		return embedded_file_count
	finally:
		await database.close()


# Read the optional settings path from the command line
def parse_arguments() -> argparse.Namespace:
	argument_parser = argparse.ArgumentParser(
		description="Embed every saved file that should have an embedding and has none."
	)
	argument_parser.add_argument(
		"--settings-path",
		type=Path,
		default=DEFAULT_SETTINGS_PATH,
		help="The TOML file holding the settings. Defaults to backend/config.toml.",
	)
	return argument_parser.parse_args()


if __name__ == "__main__":
	arguments = parse_arguments()

	# Load the addresses and the API key from `.env`, and the settings, as the server does
	load_dotenv()
	settings = load_settings(arguments.settings_path)

	# Run on a selector event loop, which psycopg requires on Windows
	embedded_file_count = asyncio.run(embed_files(settings), loop_factory=asyncio.SelectorEventLoop)
	print(f"embedded {embedded_file_count} files")
