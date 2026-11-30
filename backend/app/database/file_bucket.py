"""Keep the bytes of files in an S3 bucket, such as the one Supabase Storage provides."""

import asyncio
import os
from dataclasses import dataclass

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.settings import FileSettings

FILE_BUCKET_URL_NAME = "FILE_BUCKET_URL"
FILE_BUCKET_REGION_NAME = "FILE_BUCKET_REGION"
FILE_BUCKET_ACCESS_KEY_ID_NAME = "FILE_BUCKET_ACCESS_KEY_ID"
FILE_BUCKET_SECRET_ACCESS_KEY_NAME = "FILE_BUCKET_SECRET_ACCESS_KEY"

# Lists the error codes S3 answers with when a bucket or an object does not exist
_MISSING_ERROR_CODES = ("404", "NoSuchBucket", "NoSuchKey")


@dataclass(frozen=True)
class FileBucketSettings:
	bucket_url: str
	region: str
	access_key_id: str
	secret_access_key: str


class MissingFileBucketSettingError(RuntimeError):
	"""Report a file bucket setting that the environment does not hold."""


# Return the value of an environment variable the file bucket needs, refusing a missing one
def _read_setting(setting_name: str) -> str:
	setting = os.getenv(setting_name)
	if not setting:
		raise MissingFileBucketSettingError(
			f"{setting_name} is not set. Add it to backend/.env, "
			"since the backend keeps the bytes of files in an S3 bucket."
		)
	return setting


# Return the address and the keys of the file bucket from the environment
def read_file_bucket_settings() -> FileBucketSettings:
	return FileBucketSettings(
		bucket_url=_read_setting(FILE_BUCKET_URL_NAME),
		region=_read_setting(FILE_BUCKET_REGION_NAME),
		access_key_id=_read_setting(FILE_BUCKET_ACCESS_KEY_ID_NAME),
		secret_access_key=_read_setting(FILE_BUCKET_SECRET_ACCESS_KEY_NAME),
	)


# Return whether S3 refused a request because the bucket or the object does not exist
def _is_missing_error(client_error: ClientError) -> bool:
	return client_error.response["Error"]["Code"] in _MISSING_ERROR_CODES


class FileBucket:
	"""Put, get and delete the bytes of files in one S3 bucket, and sign links to them.

	Each file is stored under a file key. The S3 client blocks while it waits for the
	bucket, so every request runs in a thread of its own.
	"""

	def __init__(
		self, settings: FileBucketSettings, bucket_name: str, connect_timeout_seconds: float
	) -> None:
		self._bucket_name = bucket_name
		self._s3_client = boto3.client(
			"s3",
			endpoint_url=settings.bucket_url,
			region_name=settings.region,
			aws_access_key_id=settings.access_key_id,
			aws_secret_access_key=settings.secret_access_key,
			config=Config(
				# Put the bucket name in the path, since Supabase serves no address per bucket
				s3={"addressing_style": "path"},
				connect_timeout=connect_timeout_seconds,
			),
		)

	# Create the bucket unless it exists, so a new environment needs no manual setup
	async def create_bucket(self) -> None:
		try:
			await asyncio.to_thread(self._s3_client.head_bucket, Bucket=self._bucket_name)
		except ClientError as client_error:
			if not _is_missing_error(client_error):
				raise
			await asyncio.to_thread(self._s3_client.create_bucket, Bucket=self._bucket_name)

	# Store the bytes of a file under its file key, replacing any bytes already there
	async def put_file(self, file_key: str, file_bytes: bytes, content_type: str) -> None:
		await asyncio.to_thread(
			self._s3_client.put_object,
			Bucket=self._bucket_name,
			Key=file_key,
			Body=file_bytes,
			ContentType=content_type,
		)

	# Return the bytes stored under a file key, or None when the bucket holds none
	async def get_file(self, file_key: str) -> bytes | None:
		try:
			s3_object = await asyncio.to_thread(
				self._s3_client.get_object, Bucket=self._bucket_name, Key=file_key
			)
		except ClientError as client_error:
			if _is_missing_error(client_error):
				return None
			raise
		return await asyncio.to_thread(s3_object["Body"].read)

	# Delete the bytes stored under a file key, which succeeds when the bucket holds none
	async def delete_file(self, file_key: str) -> None:
		await asyncio.to_thread(
			self._s3_client.delete_object, Bucket=self._bucket_name, Key=file_key
		)

	# Return a link that loads the file for the given time, signed without asking the bucket
	def create_file_link(self, file_key: str, link_seconds: int) -> str:
		return self._s3_client.generate_presigned_url(
			"get_object",
			Params={"Bucket": self._bucket_name, "Key": file_key},
			ExpiresIn=link_seconds,
		)


# Create the file bucket at the address the environment names, under the name the settings give
def create_file_bucket(file_settings: FileSettings) -> FileBucket:
	return FileBucket(
		read_file_bucket_settings(),
		file_settings.file_bucket_name,
		file_settings.file_bucket_connect_timeout_seconds,
	)
