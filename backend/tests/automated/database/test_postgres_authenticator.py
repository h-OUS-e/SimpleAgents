"""Authenticate requests against the local Postgres, and once against the local Supabase Auth."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest

from app.database.database import Database
from app.database.tables.table_row import create_row_id
from app.database.tables.users import get_user
from app.server.sign_in.authenticator import AuthenticationError
from app.server.sign_in.postgres_authenticator import PostgresAuthenticator
from app.server.sign_in.token_verifier import (
	InvalidTokenError,
	SupabaseTokenVerifier,
	VerifiedToken,
)
from tests.automated.database.conftest import delete_test_user

# Names the local Supabase stack, with the publishable key every local stack shares
LOCAL_SUPABASE_URL = "http://127.0.0.1:54321"
LOCAL_PUBLISHABLE_KEY = "sb_publishable_ACJWlzQHlZjBrEguHvfOxg_3BJgxAaH"

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


class FakeTokenVerifier:
	"""Name the user scripted for an access token, and refuse every other token."""

	def __init__(self, user_ids_by_access_token: dict[str, UUID]) -> None:
		self._user_ids_by_access_token = user_ids_by_access_token
		self.verified_access_tokens: list[str] = []

	async def verify_token(self, access_token: str) -> VerifiedToken:
		self.verified_access_tokens.append(access_token)
		user_id = self._user_ids_by_access_token.get(access_token)
		if user_id is None:
			raise InvalidTokenError("signature verification failed")
		return VerifiedToken(user_id=user_id, expires_at=datetime.now(UTC) + timedelta(hours=1))


# Name a user who has never signed in, and delete its row once the test ends
@pytest.fixture
async def new_user_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = create_row_id()
	yield user_id
	await delete_test_user(database, user_id)


# Delete a user of the local Supabase Auth from its own table, which needs no secret key
async def delete_supabase_auth_user(database: Database, user_id: UUID) -> None:
	async with database.open_backend_transaction() as database_connection:
		await database_connection.execute("delete from auth.users where id = %s", (user_id,))


# ------------------------------------------------------------------
# Users
# ------------------------------------------------------------------


async def test_creates_the_user_the_first_time_its_access_token_arrives(
	database: Database, new_user_id: UUID
) -> None:
	authenticator = PostgresAuthenticator(database, FakeTokenVerifier({"token": new_user_id}))

	authenticated_user = await authenticator.authenticate("token")
	await authenticator.authenticate("token")

	async with database.open_owner_transaction(new_user_id) as database_connection:
		user = await get_user(database_connection, new_user_id)
	assert authenticated_user.user_id == new_user_id
	assert authenticated_user.expires_at is not None
	assert user is not None


async def test_creates_a_forgotten_user_again_on_their_next_request(
	database: Database, new_user_id: UUID
) -> None:
	authenticator = PostgresAuthenticator(database, FakeTokenVerifier({"token": new_user_id}))
	await authenticator.authenticate("token")

	# Delete the users row as a deleted user loses it, then forget the user
	await delete_test_user(database, new_user_id)
	authenticator.forget_user(new_user_id)
	await authenticator.authenticate("token")

	async with database.open_owner_transaction(new_user_id) as database_connection:
		assert await get_user(database_connection, new_user_id) is not None


async def test_refuses_a_request_without_an_access_token(database: Database) -> None:
	authenticator = PostgresAuthenticator(database, FakeTokenVerifier({}))

	with pytest.raises(AuthenticationError, match="sign in first"):
		await authenticator.authenticate(None)


async def test_refuses_an_invalid_access_token_and_creates_no_user(
	database: Database, new_user_id: UUID
) -> None:
	authenticator = PostgresAuthenticator(database, FakeTokenVerifier({"token": new_user_id}))

	with pytest.raises(AuthenticationError, match="not valid"):
		await authenticator.authenticate("forged")

	async with database.open_backend_transaction() as database_connection:
		assert await get_user(database_connection, new_user_id) is None


# ------------------------------------------------------------------
# The local Supabase Auth
# ------------------------------------------------------------------


async def test_accepts_an_access_token_the_local_supabase_auth_issued(
	database: Database, is_file_bucket_running: bool
) -> None:
	if not is_file_bucket_running:
		pytest.skip("Supabase Auth is not running. Start it with `supabase start`.")

	email = f"test-{create_row_id()}@example.com"
	auth_url = f"{LOCAL_SUPABASE_URL}/auth/v1"

	async with httpx.AsyncClient() as http_client:
		# Sign a new user up, which the local stack confirms at once and answers with a token
		sign_up_response = await http_client.post(
			f"{auth_url}/signup",
			headers={"apikey": LOCAL_PUBLISHABLE_KEY},
			json={"email": email, "password": f"password-{create_row_id()}"},
		)
		session = sign_up_response.json()
		user_id = UUID(session["user"]["id"])

		try:
			# Check the token against the public keys the local Supabase Auth publishes
			authenticator = PostgresAuthenticator(
				database, SupabaseTokenVerifier(LOCAL_SUPABASE_URL)
			)
			authenticated_user = await authenticator.authenticate(session["access_token"])
			with pytest.raises(AuthenticationError):
				await authenticator.authenticate(session["access_token"] + "x")
		finally:
			await delete_supabase_auth_user(database, user_id)
			await delete_test_user(database, user_id)

	assert authenticated_user.user_id == user_id
	assert authenticated_user.expires_at is not None
	assert authenticated_user.expires_at > datetime.now(UTC)
