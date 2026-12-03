"""Provide an authenticator that requires an access token and knows a scripted set of them."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from starlette.testclient import WebSocketTestSession

from app.server.sign_in.authenticator import AuthenticatedUser, AuthenticationError


class FakeAuthenticator:
	"""Name the user scripted for an access token, and refuse every other token."""

	is_sign_in_required = True

	def __init__(self, user_ids_by_access_token: dict[str, UUID]) -> None:
		self._user_ids_by_access_token = user_ids_by_access_token

		# Set when an access token expires here, since every token is valid for an hour otherwise
		self.expires_at_by_access_token: dict[str, datetime] = {}

		# Holds every user the server asked this authenticator to forget, in order
		self.forgotten_user_ids: list[UUID] = []

	async def authenticate(self, access_token: str | None) -> AuthenticatedUser:
		if not access_token:
			raise AuthenticationError("sign in first, since this request carries no access token")

		user_id = self._user_ids_by_access_token.get(access_token)
		if user_id is None:
			raise AuthenticationError("the access token is not valid")

		expires_at = self.expires_at_by_access_token.get(
			access_token, datetime.now(UTC) + timedelta(hours=1)
		)
		return AuthenticatedUser(user_id=user_id, expires_at=expires_at)

	# Record the user, since this authenticator keeps no users rows to create again
	def forget_user(self, user_id: UUID) -> None:
		self.forgotten_user_ids.append(user_id)


# Return the header an HTTP request carries its access token in
def build_authorization_header(access_token: str) -> dict[str, str]:
	return {"Authorization": f"Bearer {access_token}"}


# Send the client event that names the user of a connection
def authenticate_connection(websocket: WebSocketTestSession, access_token: str) -> None:
	websocket.send_json({"type": "connection-authenticate", "data": {"access_token": access_token}})
