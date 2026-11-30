"""Check access tokens signed with a key pair made for the test, without any sign-in service."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.server.sign_in.token_verifier import (
	SIGNED_IN_AUDIENCE,
	InvalidTokenError,
	SupabaseTokenVerifier,
)

SUPABASE_URL = "https://project.example"
ISSUER = f"{SUPABASE_URL}/auth/v1"
USER_ID = UUID(int=201)

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


class FakeSigningKey:
	def __init__(self, key: Any) -> None:
		self.key = key


class FakeJwkClient:
	"""Return one public key for every access token, as a sign-in service with one key does."""

	def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
		self._public_key = public_key

	def get_signing_key_from_jwt(self, access_token: str) -> FakeSigningKey:
		return FakeSigningKey(self._public_key)


@pytest.fixture
def private_key() -> ec.EllipticCurvePrivateKey:
	return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def token_verifier(private_key: ec.EllipticCurvePrivateKey) -> SupabaseTokenVerifier:
	return SupabaseTokenVerifier(SUPABASE_URL, FakeJwkClient(private_key.public_key()))


# Sign an access token the way Supabase does, with any claim replaced by the caller
def sign_access_token(private_key: Any, algorithm: str = "ES256", **replaced_claims: Any) -> str:
	token_claims = {
		"iss": ISSUER,
		"aud": SIGNED_IN_AUDIENCE,
		"sub": str(USER_ID),
		"exp": datetime.now(UTC) + timedelta(hours=1),
		**replaced_claims,
	}
	token_claims = {name: claim for name, claim in token_claims.items() if claim is not None}
	return jwt.encode(token_claims, private_key, algorithm=algorithm)


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


async def test_names_the_user_and_the_expiry_of_a_valid_access_token(
	token_verifier: SupabaseTokenVerifier, private_key: ec.EllipticCurvePrivateKey
) -> None:
	expires_at = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=30)

	verified_token = await token_verifier.verify_token(
		sign_access_token(private_key, exp=expires_at)
	)

	assert verified_token.user_id == USER_ID
	assert verified_token.expires_at == expires_at


@pytest.mark.parametrize(
	"replaced_claims",
	[
		{"exp": datetime.now(UTC) - timedelta(seconds=5)},
		{"aud": "anon"},
		{"iss": "https://other-project.example/auth/v1"},
		{"sub": "not-a-user-id"},
		{"sub": None},
		{"exp": None},
	],
	ids=["expired", "wrong audience", "wrong issuer", "no user id", "no subject", "no expiry"],
)
async def test_refuses_an_access_token_with_a_wrong_claim(
	token_verifier: SupabaseTokenVerifier,
	private_key: ec.EllipticCurvePrivateKey,
	replaced_claims: dict[str, Any],
) -> None:
	with pytest.raises(InvalidTokenError):
		await token_verifier.verify_token(sign_access_token(private_key, **replaced_claims))


async def test_refuses_an_access_token_signed_with_another_key(
	token_verifier: SupabaseTokenVerifier,
) -> None:
	other_private_key = ec.generate_private_key(ec.SECP256R1())

	with pytest.raises(InvalidTokenError):
		await token_verifier.verify_token(sign_access_token(other_private_key))


async def test_refuses_an_access_token_signed_with_a_shared_secret(
	token_verifier: SupabaseTokenVerifier,
) -> None:
	access_token = sign_access_token("a-shared-secret-of-at-least-32-characters", "HS256")

	with pytest.raises(InvalidTokenError):
		await token_verifier.verify_token(access_token)


async def test_refuses_text_that_is_no_access_token(token_verifier: SupabaseTokenVerifier) -> None:
	with pytest.raises(InvalidTokenError):
		await token_verifier.verify_token("not-an-access-token")
