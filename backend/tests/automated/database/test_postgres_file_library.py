"""Save, read, link and delete files in the local Postgres and file bucket through the library."""

from uuid import UUID

import httpx
import pytest

from app.database.database import Database
from app.database.file_bucket import FileBucket
from app.database.file_library import FileLibraryError
from app.database.postgres_file_library import PostgresFileLibrary, build_file_key
from app.database.postgres_run_history import PostgresRunHistory
from app.database.tables.table_row import create_row_id
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_file_embedder import FakeFileEmbedder, build_embedding

FILE_BYTES = b"\x89PNG not a real image"

# Scripts the embedding of each test image, so night and dusk are close and noon is far
EMBEDDINGS_BY_FILE_BYTES = {
	b"night": build_embedding(1.0, 0.0),
	b"dusk": build_embedding(0.9, 0.1),
	b"noon": build_embedding(0.0, 1.0),
}


@pytest.fixture
def file_embedder() -> FakeFileEmbedder:
	return FakeFileEmbedder(EMBEDDINGS_BY_FILE_BYTES)


@pytest.fixture
def file_library(
	database: Database, file_bucket: FileBucket, file_embedder: FakeFileEmbedder
) -> PostgresFileLibrary:
	return PostgresFileLibrary(database, file_bucket, file_embedder, DEFAULT_SETTINGS.files)


# Save a file of an owner, wait for its embedding, and return its id
async def save_file(
	file_library: PostgresFileLibrary,
	owner_id: UUID,
	run_id: UUID | None = None,
	file_bytes: bytes = FILE_BYTES,
	content_type: str = "image/png",
) -> UUID:
	file_id = create_row_id()
	await file_library.save_file(
		owner_id, file_id, file_bytes, content_type, "rain.png", run_id=run_id
	)
	await file_library.wait_for_embeddings()
	return file_id


# ------------------------------------------------------------------
# Saving and reading
# ------------------------------------------------------------------


async def test_saves_a_file_and_reads_its_bytes(
	file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id)

	files = await file_library.list_files(owner_id)
	file_content = await file_library.read_file(owner_id, file_id)

	assert [file.file_id for file in files] == [file_id]
	assert files[0].content_type == "image/png"
	assert files[0].byte_size == len(FILE_BYTES)
	assert files[0].file_name == "rain.png"
	assert files[0].run_id is None
	assert file_content is not None
	assert file_content.file_bytes == FILE_BYTES
	assert file_content.content_type == "image/png"


async def test_a_repeated_save_keeps_the_file_saved_the_first_time(
	file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id)

	repeated_file = await file_library.save_file(owner_id, file_id, b"other bytes", "image/gif")
	file_content = await file_library.read_file(owner_id, file_id)

	assert repeated_file.content_type == "image/png"
	assert file_content is not None
	assert file_content.file_bytes == FILE_BYTES


async def test_refuses_the_file_id_of_another_owner_and_keeps_none_of_its_bytes(
	file_library: PostgresFileLibrary,
	file_bucket: FileBucket,
	owner_id: UUID,
	other_owner_id: UUID,
) -> None:
	file_id = await save_file(file_library, other_owner_id)

	with pytest.raises(FileLibraryError, match="already in use"):
		await file_library.save_file(owner_id, file_id, b"other bytes", "image/gif")

	assert await file_bucket.get_file(build_file_key(owner_id, file_id)) is None
	other_file_content = await file_library.read_file(other_owner_id, file_id)
	assert other_file_content is not None
	assert other_file_content.file_bytes == FILE_BYTES


async def test_lists_files_newest_first(file_library: PostgresFileLibrary, owner_id: UUID) -> None:
	first_file_id = await save_file(file_library, owner_id)
	second_file_id = await save_file(file_library, owner_id)

	files = await file_library.list_files(owner_id)

	assert [file.file_id for file in files] == [second_file_id, first_file_id]


async def test_a_file_link_loads_the_bytes_of_the_file(
	file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id)

	file_link = await file_library.create_file_link(owner_id, file_id)
	assert file_link is not None
	async with httpx.AsyncClient() as http_client:
		response = await http_client.get(file_link)

	assert response.content == FILE_BYTES


# ------------------------------------------------------------------
# Owners and deletion
# ------------------------------------------------------------------


async def test_another_owner_reaches_none_of_the_files(
	file_library: PostgresFileLibrary, owner_id: UUID, other_owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id)

	assert await file_library.list_files(other_owner_id) == []
	assert await file_library.read_file(other_owner_id, file_id) is None
	assert await file_library.create_file_link(other_owner_id, file_id) is None
	assert await file_library.delete_file(other_owner_id, file_id) is False


async def test_deletes_a_file_with_its_bytes(
	file_library: PostgresFileLibrary, file_bucket: FileBucket, owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id)

	was_deleted = await file_library.delete_file(owner_id, file_id)

	assert was_deleted is True
	assert await file_library.list_files(owner_id) == []
	assert await file_bucket.get_file(build_file_key(owner_id, file_id)) is None
	assert await file_library.delete_file(owner_id, file_id) is False


async def test_a_file_outlives_the_thread_of_the_run_that_made_it(
	database: Database, file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	run_history = PostgresRunHistory(database, DEFAULT_SETTINGS.runs)
	thread_id = create_row_id()
	run_id = create_row_id()
	await run_history.save_run_start(owner_id, run_id, thread_id, "article", {"topic": "rain"})
	file_id = await save_file(file_library, owner_id, run_id=run_id)
	files_of_the_run = await file_library.list_files(owner_id)

	await run_history.save_run_finish(owner_id, run_id, "completed")
	await run_history.delete_thread(owner_id, thread_id)
	files_after_the_thread = await file_library.list_files(owner_id)

	assert files_of_the_run[0].run_id == run_id
	assert [file.file_id for file in files_after_the_thread] == [file_id]
	assert files_after_the_thread[0].run_id is None


# ------------------------------------------------------------------
# Embeddings and similar files
# ------------------------------------------------------------------


async def test_finds_the_most_similar_files_of_the_owner_first(
	file_library: PostgresFileLibrary, owner_id: UUID, other_owner_id: UUID
) -> None:
	night_file_id = await save_file(file_library, owner_id, file_bytes=b"night")
	noon_file_id = await save_file(file_library, owner_id, file_bytes=b"noon")
	dusk_file_id = await save_file(file_library, owner_id, file_bytes=b"dusk")
	await save_file(file_library, other_owner_id, file_bytes=b"night")

	similar_files = await file_library.search_similar_files(owner_id, night_file_id)

	assert similar_files is not None
	assert [similar_file.saved_file.file_id for similar_file in similar_files] == [
		dusk_file_id,
		noon_file_id,
	]
	assert similar_files[0].similarity > 0.99
	assert similar_files[1].similarity == pytest.approx(0.0, abs=1e-6)


async def test_does_not_embed_a_content_type_the_settings_do_not_list(
	file_library: PostgresFileLibrary, file_embedder: FakeFileEmbedder, owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id, content_type="application/pdf")

	with pytest.raises(FileLibraryError, match="has no embedding"):
		await file_library.search_similar_files(owner_id, file_id)
	assert file_embedder.embedded_file_bytes == []


async def test_a_failed_embedding_leaves_the_file_saved_and_is_made_up_later(
	file_library: PostgresFileLibrary, file_embedder: FakeFileEmbedder, owner_id: UUID
) -> None:
	night_file_id = await save_file(file_library, owner_id, file_bytes=b"night")
	file_embedder.error = RuntimeError("the embedding model did not answer")
	dusk_file_id = await save_file(file_library, owner_id, file_bytes=b"dusk")

	# The file is saved, but nothing can be compared with it yet
	files = await file_library.list_files(owner_id)
	assert [file.file_id for file in files] == [dusk_file_id, night_file_id]
	with pytest.raises(FileLibraryError, match="has no embedding"):
		await file_library.search_similar_files(owner_id, dusk_file_id)

	# A later pass embeds the file that was left without an embedding, and only that one
	file_embedder.error = None
	embedded_file_count = await file_library.embed_missing_files(owner_id)
	similar_files = await file_library.search_similar_files(owner_id, dusk_file_id)

	assert embedded_file_count == 1
	assert similar_files is not None
	assert [similar_file.saved_file.file_id for similar_file in similar_files] == [night_file_id]


async def test_embeds_every_file_again_after_the_model_changes(
	database: Database, file_bucket: FileBucket, file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	night_file_id = await save_file(file_library, owner_id, file_bytes=b"night")
	dusk_file_id = await save_file(file_library, owner_id, file_bytes=b"dusk")

	# Embed with a second model, which scripts the opposite of the first for dusk
	other_file_embedder = FakeFileEmbedder(
		{b"night": build_embedding(1.0, 0.0), b"dusk": build_embedding(0.0, 1.0)},
		embedding_model="other-fake-embedding-model",
	)
	other_file_library = PostgresFileLibrary(
		database, file_bucket, other_file_embedder, DEFAULT_SETTINGS.files
	)
	embedded_file_count = await other_file_library.embed_missing_files(owner_id)
	similar_files = await other_file_library.search_similar_files(owner_id, night_file_id)

	assert embedded_file_count == 2
	assert similar_files is not None
	assert [similar_file.saved_file.file_id for similar_file in similar_files] == [dusk_file_id]
	assert similar_files[0].similarity == pytest.approx(0.0, abs=1e-6)


async def test_a_deleted_file_is_no_longer_found_as_similar(
	file_library: PostgresFileLibrary, owner_id: UUID
) -> None:
	night_file_id = await save_file(file_library, owner_id, file_bytes=b"night")
	dusk_file_id = await save_file(file_library, owner_id, file_bytes=b"dusk")

	await file_library.delete_file(owner_id, dusk_file_id)

	assert await file_library.search_similar_files(owner_id, night_file_id) == []


async def test_another_owner_cannot_compare_a_file(
	file_library: PostgresFileLibrary, owner_id: UUID, other_owner_id: UUID
) -> None:
	file_id = await save_file(file_library, owner_id, file_bytes=b"night")

	assert await file_library.search_similar_files(other_owner_id, file_id) is None
