"""Put, get, link and delete the bytes of files in the local file bucket."""

import httpx
import pytest

from app.database.file_bucket import (
	FILE_BUCKET_URL_NAME,
	FileBucket,
	MissingFileBucketSettingError,
	read_file_bucket_settings,
)
from app.database.tables.table_row import create_row_id

FILE_BYTES = b"\x89PNG not a real image"


# Return a file key no other test uses
def create_file_key() -> str:
	return f"{create_row_id()}/{create_row_id()}"


async def test_gets_the_bytes_it_was_given(file_bucket: FileBucket) -> None:
	file_key = create_file_key()

	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	assert await file_bucket.get_file(file_key) == FILE_BYTES


async def test_gets_nothing_for_a_file_key_it_does_not_hold(file_bucket: FileBucket) -> None:
	assert await file_bucket.get_file(create_file_key()) is None


async def test_deletes_a_file_and_accepts_a_file_key_it_does_not_hold(
	file_bucket: FileBucket,
) -> None:
	file_key = create_file_key()
	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	await file_bucket.delete_file(file_key)
	await file_bucket.delete_file(file_key)

	assert await file_bucket.get_file(file_key) is None


async def test_a_file_link_loads_the_file_with_its_content_type(file_bucket: FileBucket) -> None:
	file_key = create_file_key()
	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	file_link = file_bucket.create_file_link(file_key, link_seconds=60)
	async with httpx.AsyncClient() as http_client:
		response = await http_client.get(file_link)

	assert response.status_code == 200
	assert response.content == FILE_BYTES
	assert response.headers["content-type"] == "image/png"


async def test_a_link_without_its_signature_loads_nothing(file_bucket: FileBucket) -> None:
	file_key = create_file_key()
	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	unsigned_link = file_bucket.create_file_link(file_key, link_seconds=60).split("?")[0]
	async with httpx.AsyncClient() as http_client:
		response = await http_client.get(unsigned_link)

	assert response.status_code == 403


async def test_creating_a_bucket_that_exists_changes_nothing(file_bucket: FileBucket) -> None:
	file_key = create_file_key()
	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	await file_bucket.create_bucket()

	assert await file_bucket.get_file(file_key) == FILE_BYTES


async def test_deletes_every_file_under_a_prefix_and_no_other(file_bucket: FileBucket) -> None:
	file_key_prefix = f"{create_row_id()}/"
	prefixed_file_keys = [f"{file_key_prefix}{create_row_id()}" for _ in range(3)]
	other_file_key = create_file_key()
	for file_key in [*prefixed_file_keys, other_file_key]:
		await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	await file_bucket.delete_files_under_prefix(file_key_prefix)

	assert [await file_bucket.get_file(file_key) for file_key in prefixed_file_keys] == [None] * 3
	assert await file_bucket.get_file(other_file_key) == FILE_BYTES


async def test_refuses_to_delete_under_an_empty_prefix(file_bucket: FileBucket) -> None:
	file_key = create_file_key()
	await file_bucket.put_file(file_key, FILE_BYTES, "image/png")

	with pytest.raises(ValueError, match="must not be empty"):
		await file_bucket.delete_files_under_prefix("")

	assert await file_bucket.get_file(file_key) == FILE_BYTES


def test_refuses_a_missing_file_bucket_setting(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv(FILE_BUCKET_URL_NAME, raising=False)

	with pytest.raises(MissingFileBucketSettingError, match=FILE_BUCKET_URL_NAME):
		read_file_bucket_settings()
