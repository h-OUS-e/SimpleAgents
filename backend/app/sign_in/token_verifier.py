"""Check an access token against the public keys of the sign-in service that issued it."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

import jwt
from jwt import PyJWKClient

# Names the audience Supabase gives the access token of every signed-in user
SIGNED_IN_AUDIENCE = "authenticated"

# Accept only signatures made with a private key, so the backend never holds a secret
ACCEPTED_ALGORITHMS = ["ES256", "RS256"]


@dataclass(frozen=True)
class VerifiedToken:
	user_id: UUID
	expires_at: datetime


class InvalidTokenError(ValueError):
	"""Report an access token that the sign-in service did not issue or that has expired."""


class TokenVerifier(Protocol):
	# Return who an access token belongs to and when it expires, refusing an invalid one
	async def verify_token(self, access_token: str) -> VerifiedToken: ...


class SupabaseTokenVerifier:
	"""Check access tokens against the public keys Supabase Auth publishes.

	The keys are fetched once and kept, and fetched again when a token names a key that
	is not among them, which is how a rotated key is picked up.
	"""

	def __init__(self, supabase_url: str, jwk_client: PyJWKClient | None = None) -> None:
		auth_url = f"{supabase_url.rstrip('/')}/auth/v1"
		self._issuer = auth_url
		self._jwk_client = jwk_client or PyJWKClient(f"{auth_url}/.well-known/jwks.json")

	async def verify_token(self, access_token: str) -> VerifiedToken:
		try:
			# Find the public key the token names, in a thread since fetching the keys blocks
			signing_key = await asyncio.to_thread(
				self._jwk_client.get_signing_key_from_jwt, access_token
			)

			# Check the signature, the expiry, and that Supabase issued the token for a user
			token_claims = jwt.decode(
				access_token,
				signing_key.key,
				algorithms=ACCEPTED_ALGORITHMS,
				audience=SIGNED_IN_AUDIENCE,
				issuer=self._issuer,
				options={"require": ["exp", "sub"]},
			)
			user_id = UUID(token_claims["sub"])
		except (jwt.PyJWTError, ValueError) as error:
			raise InvalidTokenError(str(error)) from error

		return VerifiedToken(
			user_id=user_id, expires_at=datetime.fromtimestamp(token_claims["exp"], UTC)
		)
