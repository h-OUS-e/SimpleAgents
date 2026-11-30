"""Declare the HTTP routes that upload, list, link, compare and delete the files of an owner."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.config import FILE_LINK_SECONDS, MAX_UPLOADED_FILE_BYTES, UPLOADED_FILE_CONTENT_TYPES
from app.database.file_library import FileLibraryError, SavedFile, SimilarFile
from app.server.routes import OpenServerDependencies, OwnerId

file_router = APIRouter()


class FileLink(BaseModel):
	file_id: UUID
	# Holds a link that loads the file without a sign-in token until it expires
	file_link: str
	link_seconds: int


# ------------------------------------------------------------------
# Upload checks
# ------------------------------------------------------------------


# Return the content type of an upload, refusing one the backend does not accept
def read_uploaded_content_type(request: Request) -> str:
	content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
	if content_type not in UPLOADED_FILE_CONTENT_TYPES:
		raise HTTPException(
			status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
			f"files of type '{content_type or 'unknown'}' cannot be uploaded",
		)
	return content_type


# Read the bytes of an upload, refusing it as soon as it holds more bytes than allowed
async def read_uploaded_bytes(request: Request) -> bytes:
	max_megabytes = MAX_UPLOADED_FILE_BYTES // (1024 * 1024)
	too_large_error = HTTPException(
		status.HTTP_413_CONTENT_TOO_LARGE, f"the file is larger than {max_megabytes} MB"
	)

	# Refuse by the size the browser declares, before reading anything
	declared_byte_size = request.headers.get("content-length", "")
	if declared_byte_size.isdigit() and int(declared_byte_size) > MAX_UPLOADED_FILE_BYTES:
		raise too_large_error

	# Count the bytes as they arrive, since the declared size can be missing or wrong
	file_bytes = bytearray()
	async for body_bytes in request.stream():
		file_bytes.extend(body_bytes)
		if len(file_bytes) > MAX_UPLOADED_FILE_BYTES:
			raise too_large_error

	if not file_bytes:
		raise HTTPException(status.HTTP_400_BAD_REQUEST, "the file is empty")
	return bytes(file_bytes)


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------


@file_router.put("/files/{file_id}")
async def upload_file(
	file_id: UUID,
	request: Request,
	server_dependencies: OpenServerDependencies,
	owner_id: OwnerId,
	file_name: str | None = None,
) -> SavedFile:
	"""Save the request body as a file of the owner, under the id the frontend chose.

	Uploading the same id again returns the file saved the first time, so the frontend
	can repeat an upload whose answer it never received.
	"""
	content_type = read_uploaded_content_type(request)
	file_bytes = await read_uploaded_bytes(request)

	try:
		return await server_dependencies.file_library.save_file(
			owner_id, file_id, file_bytes, content_type, file_name
		)
	except FileLibraryError as file_library_error:
		raise HTTPException(
			status.HTTP_409_CONFLICT, str(file_library_error)
		) from file_library_error


# List the files of the owner, the newest first
@file_router.get("/files")
async def list_files(
	server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> list[SavedFile]:
	return await server_dependencies.file_library.list_files(owner_id)


# Exchange the id of a file of the owner for a link that loads it for a short time
@file_router.get("/files/{file_id}/link")
async def create_file_link(
	file_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> FileLink:
	file_link = await server_dependencies.file_library.create_file_link(owner_id, file_id)
	if file_link is None:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no file with file_id '{file_id}'")
	return FileLink(file_id=file_id, file_link=file_link, link_seconds=FILE_LINK_SECONDS)


# Delete one file of the owner, together with its bytes
@file_router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
	file_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> Response:
	if not await server_dependencies.file_library.delete_file(owner_id, file_id):
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no file with file_id '{file_id}'")
	return Response(status_code=status.HTTP_204_NO_CONTENT)


# Find the files of the owner that are most similar to one of its files
@file_router.get("/files/{file_id}/similar")
async def search_similar_files(
	file_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> list[SimilarFile]:
	try:
		similar_files = await server_dependencies.file_library.search_similar_files(
			owner_id, file_id
		)
	except FileLibraryError as file_library_error:
		raise HTTPException(
			status.HTTP_409_CONFLICT, str(file_library_error)
		) from file_library_error

	if similar_files is None:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no file with file_id '{file_id}'")
	return similar_files
