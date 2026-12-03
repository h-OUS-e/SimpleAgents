"""Define how the server learns which user a request acts for."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

# Own every row with this user while the backend has no sign-in
LOCAL_USER_ID = UUID("00000000-0000-7000-8000-000000000001")


@dataclass(frozen=True)
class AuthenticatedUser:
	user_id: UUID
	# Holds when the access token stops being valid, or None when the user needs no token
	expires_at: datetime | None

	# Return whether the access token has stopped being valid
	def has_expired(self) -> bool:
		return self.expires_at is not None and self.expires_at <= datetime.now(UTC)


class AuthenticationError(Exception):
	"""Report an access token that is missing, invalid or expired."""


class Authenticator(Protocol):
	# Tells whether a request must carry an access token to act for a user
	is_sign_in_required: bool

	async def authenticate(self, access_token: str | None) -> AuthenticatedUser:
		"""Find the user a request acts for.

		Args:
			access_token: The access token the request carries, or None when it carries none.

		Returns:
			The user, who owns every row the request reads and writes.

		Raises:
			AuthenticationError: Sign-in is required and the access token is missing or
				not valid.
		"""
		...

	# Forget a user whose users row was deleted, so the row is created again before they write
	def forget_user(self, user_id: UUID) -> None: ...


class LocalUserAuthenticator:
	"""Let every request act for one fixed user, for a backend that runs without sign-in."""

	is_sign_in_required = False

	def __init__(self, user_id: UUID = LOCAL_USER_ID) -> None:
		self._user_id = user_id

	async def authenticate(self, access_token: str | None) -> AuthenticatedUser:
		return AuthenticatedUser(user_id=self._user_id, expires_at=None)

	# Forget nothing, since deleting the local user creates its users row again at once
	def forget_user(self, user_id: UUID) -> None:
		return None
