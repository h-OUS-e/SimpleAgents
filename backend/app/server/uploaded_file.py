"""Read the file a request uploads, refusing one the backend does not accept."""

from fastapi import HTTPException, Request, status

from app.settings import FileSettings


# Return the content type of an upload, refusing one the backend does not accept
def read_uploaded_content_type(request: Request, file_settings: FileSettings) -> str:
	content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
	if content_type not in file_settings.uploaded_file_content_types:
		raise HTTPException(
			status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
			f"files of type '{content_type or 'unknown'}' cannot be uploaded",
		)
	return content_type


# Read the bytes of an upload, refusing it as soon as it holds more bytes than allowed
async def read_uploaded_bytes(request: Request, file_settings: FileSettings) -> bytes:
	max_uploaded_file_bytes = file_settings.max_uploaded_file_bytes
	max_megabytes = max_uploaded_file_bytes // (1024 * 1024)
	too_large_error = HTTPException(
		status.HTTP_413_CONTENT_TOO_LARGE, f"the file is larger than {max_megabytes} MB"
	)

	# Refuse by the size the browser declares, before reading anything
	declared_byte_size = request.headers.get("content-length", "")
	if declared_byte_size.isdigit() and int(declared_byte_size) > max_uploaded_file_bytes:
		raise too_large_error

	# Count the bytes as they arrive, since the declared size can be missing or wrong
	file_bytes = bytearray()
	async for body_bytes in request.stream():
		file_bytes.extend(body_bytes)
		if len(file_bytes) > max_uploaded_file_bytes:
			raise too_large_error

	if not file_bytes:
		raise HTTPException(status.HTTP_400_BAD_REQUEST, "the file is empty")
	return bytes(file_bytes)
