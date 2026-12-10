"""Upload, list, link and delete files through the HTTP routes, on a file library in memory."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.server.routes.route_dependencies import read_owner_id
from tests.automated.default_settings import DEFAULT_SETTINGS, replace_section_settings
from tests.automated.fake_file_embedder import FakeFileEmbedder, build_embedding
from tests.automated.fake_file_library import FAKE_FILE_LINK_PREFIX, FakeFileLibrary
from tests.automated.server_client import create_server_client

FILE_ID = str(UUID(int=301))
SECOND_FILE_ID = str(UUID(int=302))
THIRD_FILE_ID = str(UUID(int=303))
OTHER_OWNER_ID = UUID(int=202)
IMAGE_BYTES = b"\x89PNG not a real image"

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


@pytest.fixture
def client() -> TestClient:
	return create_server_client([], InMemorySaver())


# Upload bytes as a file of the given content type and return the response
def upload_file(
	client: TestClient,
	file_id: str = FILE_ID,
	file_bytes: bytes = IMAGE_BYTES,
	content_type: str = "image/png",
	file_name: str | None = "rain.png",
):
	return client.put(
		f"/files/{file_id}",
		content=file_bytes,
		headers={"content-type": content_type},
		params={} if file_name is None else {"file_name": file_name},
	)


# ------------------------------------------------------------------
# Uploads
# ------------------------------------------------------------------


def test_uploads_a_file_and_lists_it(client: TestClient):
	with client:
		upload_response = upload_file(client)
		files = client.get("/files").json()

	assert upload_response.status_code == 200
	assert upload_response.json() == files[0]
	assert files[0]["file_id"] == FILE_ID
	assert files[0]["content_type"] == "image/png"
	assert files[0]["byte_size"] == len(IMAGE_BYTES)
	assert files[0]["file_name"] == "rain.png"
	assert files[0]["run_id"] is None


def test_a_repeated_upload_returns_the_file_saved_the_first_time(client: TestClient):
	with client:
		first_response = upload_file(client)
		repeated_response = upload_file(client, file_bytes=b"other bytes")
		files = client.get("/files").json()

	assert repeated_response.status_code == 200
	assert repeated_response.json() == first_response.json()
	assert len(files) == 1


def test_refuses_a_file_larger_than_the_limit():
	settings = replace_section_settings("files", max_uploaded_file_bytes=2 * 1024 * 1024)
	client = create_server_client([], InMemorySaver(), settings=settings)

	with client:
		upload_response = upload_file(client, file_bytes=b"x" * (2 * 1024 * 1024 + 1))
		files = client.get("/files").json()

	assert upload_response.status_code == 413
	assert upload_response.json()["detail"] == "the file is larger than 2 MB"
	assert files == []


def test_refuses_a_content_type_it_does_not_accept(client: TestClient):
	with client:
		upload_response = upload_file(client, content_type="application/x-msdownload")

	assert upload_response.status_code == 415
	assert "application/x-msdownload" in upload_response.json()["detail"]


def test_accepts_a_content_type_that_carries_a_parameter(client: TestClient):
	with client:
		upload_response = upload_file(client, content_type="image/svg+xml; charset=utf-8")

	assert upload_response.status_code == 200
	assert upload_response.json()["content_type"] == "image/svg+xml"


def test_refuses_an_empty_file(client: TestClient):
	with client:
		upload_response = upload_file(client, file_bytes=b"")

	assert upload_response.status_code == 400


# ------------------------------------------------------------------
# Links and deletion
# ------------------------------------------------------------------


def test_exchanges_a_file_id_for_a_file_link(client: TestClient):
	with client:
		upload_file(client)
		file_link = client.get(f"/files/{FILE_ID}/link").json()

	assert file_link["file_id"] == FILE_ID
	assert file_link["file_link"].startswith(FAKE_FILE_LINK_PREFIX)
	assert file_link["link_seconds"] == DEFAULT_SETTINGS.files.file_link_seconds


def test_deletes_a_file(client: TestClient):
	with client:
		upload_file(client)
		delete_response = client.delete(f"/files/{FILE_ID}")
		files = client.get("/files").json()
		link_response = client.get(f"/files/{FILE_ID}/link")

	assert delete_response.status_code == 204
	assert files == []
	assert link_response.status_code == 404


def test_reports_no_file_for_an_unknown_file_id(client: TestClient):
	with client:
		link_response = client.get(f"/files/{FILE_ID}/link")
		delete_response = client.delete(f"/files/{FILE_ID}")

	assert link_response.status_code == 404
	assert delete_response.status_code == 404


# ------------------------------------------------------------------
# Owners
# ------------------------------------------------------------------


def test_another_user_reaches_none_of_the_files(client: TestClient):
	with client:
		upload_file(client)
		client.app.dependency_overrides[read_owner_id] = lambda: OTHER_OWNER_ID

		files = client.get("/files").json()
		link_response = client.get(f"/files/{FILE_ID}/link")
		delete_response = client.delete(f"/files/{FILE_ID}")
		upload_response = upload_file(client)

	assert files == []
	assert link_response.status_code == 404
	assert delete_response.status_code == 404
	assert upload_response.status_code == 409
	assert "already in use" in upload_response.json()["detail"]


# ------------------------------------------------------------------
# Similar files
# ------------------------------------------------------------------


def test_finds_the_files_most_similar_to_one_the_most_similar_first():
	file_library = FakeFileLibrary(
		FakeFileEmbedder(
			{
				b"night": build_embedding(1.0, 0.0),
				b"dusk": build_embedding(0.9, 0.1),
				b"noon": build_embedding(0.0, 1.0),
			}
		)
	)

	with create_server_client([], InMemorySaver(), file_library=file_library) as client:
		upload_file(client, FILE_ID, b"night")
		upload_file(client, SECOND_FILE_ID, b"noon")
		upload_file(client, THIRD_FILE_ID, b"dusk")
		similar_files = client.get(f"/files/{FILE_ID}/similar").json()

	assert [similar_file["saved_file"]["file_id"] for similar_file in similar_files] == [
		THIRD_FILE_ID,
		SECOND_FILE_ID,
	]
	assert similar_files[0]["similarity"] > 0.99
	assert similar_files[1]["similarity"] == 0.0


def test_refuses_to_compare_a_file_that_has_no_embedding(client: TestClient):
	with client:
		upload_file(client, content_type="application/pdf")
		similar_response = client.get(f"/files/{FILE_ID}/similar")

	assert similar_response.status_code == 409
	assert "has no embedding" in similar_response.json()["detail"]


def test_reports_no_file_to_compare_for_an_unknown_file_id(client: TestClient):
	with client:
		similar_response = client.get(f"/files/{FILE_ID}/similar")

	assert similar_response.status_code == 404


def test_another_user_is_compared_with_none_of_the_files(client: TestClient):
	with client:
		upload_file(client, FILE_ID)
		client.app.dependency_overrides[read_owner_id] = lambda: OTHER_OWNER_ID
		upload_file(client, SECOND_FILE_ID)

		similar_files = client.get(f"/files/{SECOND_FILE_ID}/similar").json()
		similar_response = client.get(f"/files/{FILE_ID}/similar")

	assert similar_files == []
	assert similar_response.status_code == 404
