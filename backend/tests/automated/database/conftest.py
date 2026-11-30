"""Give the database tests the local Postgres and file bucket, or skip them when either is down."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Generator, Mapping
from uuid import UUID

import boto3
import httpx
import psycopg
import pytest

from app.database.checkpointer import open_checkpointer
from app.database.database import Database
from app.database.file_bucket import FileBucket, FileBucketSettings
from app.database.tables.table_row import create_row_id
from app.database.tables.users import create_user
from tests.automated.default_settings import DEFAULT_SETTINGS

# Names the database of `supabase start`, so a test can never write to a hosted database
LOCAL_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

# Give up on the local Postgres after this long, since it answers at once when it is running
POSTGRES_CONNECT_TIMEOUT_SECONDS = 3

# Names the file bucket of `supabase start`, with the keys every local Supabase stack shares
LOCAL_FILE_BUCKET_SETTINGS = FileBucketSettings(
	bucket_url="http://127.0.0.1:54321/storage/v1/s3",
	region="local",
	access_key_id="625729a08b95bf1b7ff351a663f3a23c",
	secret_access_key="850181e4652dd023b7a98c58ae0d2d34bd487ee0cc3254aed6eda37307425907",
)

# Names a bucket of its own for the tests, so they never touch the files of the backend
TEST_FILE_BUCKET_NAME = "test-files"

# Give up on the local file bucket after this long, since it answers at once when it is running
FILE_BUCKET_CONNECT_TIMEOUT_SECONDS = 3


# Run the database tests on a selector event loop, which psycopg requires on Windows
def pytest_asyncio_loop_factories(
	config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
	return {"selector": asyncio.SelectorEventLoop}


# ------------------------------------------------------------------
# Database
# ------------------------------------------------------------------


# Report whether the local Postgres answers, asking it once for the whole test session
@pytest.fixture(scope="session")
def is_postgres_running() -> bool:
	try:
		psycopg.connect(
			LOCAL_DATABASE_URL, connect_timeout=POSTGRES_CONNECT_TIMEOUT_SECONDS
		).close()
	except psycopg.OperationalError:
		return False
	return True


# Open a database on the local Postgres, or skip the test when Postgres is not running
@pytest.fixture
async def database(is_postgres_running: bool) -> AsyncGenerator[Database]:
	if not is_postgres_running:
		pytest.skip("Postgres is not running. Start it with `supabase start` in the repo root.")

	database = Database(LOCAL_DATABASE_URL, DEFAULT_SETTINGS.database)
	await database.open()
	yield database
	await database.close()


# ------------------------------------------------------------------
# File bucket
# ------------------------------------------------------------------


# Create the file bucket the tests use on the local Supabase stack
def create_test_file_bucket() -> FileBucket:
	return FileBucket(
		LOCAL_FILE_BUCKET_SETTINGS, TEST_FILE_BUCKET_NAME, FILE_BUCKET_CONNECT_TIMEOUT_SECONDS
	)


# Report whether the local file bucket answers, asking it once for the whole test session
@pytest.fixture(scope="session")
def is_file_bucket_running() -> bool:
	try:
		httpx.get(
			LOCAL_FILE_BUCKET_SETTINGS.bucket_url, timeout=FILE_BUCKET_CONNECT_TIMEOUT_SECONDS
		)
	except httpx.TransportError:
		return False
	return True


# Delete every file the tests left in their bucket once the test session ends
@pytest.fixture(scope="session")
def emptied_test_file_bucket(is_file_bucket_running: bool) -> Generator[None]:
	yield
	if not is_file_bucket_running:
		return

	s3_client = boto3.client(
		"s3",
		endpoint_url=LOCAL_FILE_BUCKET_SETTINGS.bucket_url,
		region_name=LOCAL_FILE_BUCKET_SETTINGS.region,
		aws_access_key_id=LOCAL_FILE_BUCKET_SETTINGS.access_key_id,
		aws_secret_access_key=LOCAL_FILE_BUCKET_SETTINGS.secret_access_key,
	)
	for page in s3_client.get_paginator("list_objects_v2").paginate(Bucket=TEST_FILE_BUCKET_NAME):
		for s3_object in page.get("Contents", []):
			s3_client.delete_object(Bucket=TEST_FILE_BUCKET_NAME, Key=s3_object["Key"])


# Open the file bucket of the tests, or skip the test when the local file bucket is not running
@pytest.fixture
async def file_bucket(is_file_bucket_running: bool, emptied_test_file_bucket: None) -> FileBucket:
	if not is_file_bucket_running:
		pytest.skip("The file bucket is not running. Start it with `supabase start`.")

	file_bucket = create_test_file_bucket()
	await file_bucket.create_bucket()
	return file_bucket


# ------------------------------------------------------------------
# Users
# ------------------------------------------------------------------


# Create a user that exists only for the length of one test
async def create_test_user(database: Database) -> UUID:
	user_id = create_row_id()
	async with database.open_backend_transaction() as database_connection:
		await create_user(database_connection, user_id)
	return user_id


# Delete a test user, which also deletes every row it owns
async def delete_test_user(database: Database, user_id: UUID) -> None:
	async with database.open_backend_transaction() as database_connection:
		await database_connection.execute("delete from users where id = %s", (user_id,))


@pytest.fixture
async def owner_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = await create_test_user(database)
	yield user_id
	await delete_test_user(database, user_id)


@pytest.fixture
async def other_owner_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = await create_test_user(database)
	yield user_id
	await delete_test_user(database, user_id)


# ------------------------------------------------------------------
# Threads
# ------------------------------------------------------------------


# Name a thread for the test, and delete the checkpoints LangGraph kept for it afterwards
@pytest.fixture
async def thread_id(database: Database) -> AsyncGenerator[UUID]:
	thread_id = create_row_id()
	yield thread_id
	checkpointer = await open_checkpointer(database)
	await checkpointer.adelete_thread(str(thread_id))
