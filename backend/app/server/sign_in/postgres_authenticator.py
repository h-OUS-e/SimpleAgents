"""Check the access token of each request and keep a users row for every user who signs in."""

from uuid import UUID

from app.database.database import Database
from app.database.tables.users import create_user
from app.server.sign_in.authenticator import AuthenticatedUser, AuthenticationError
from app.server.sign_in.token_verifier import InvalidTokenError, TokenVerifier


class PostgresAuthenticator:
	"""Require an access token on every request, and create the user it names on first sight."""

	is_sign_in_required = True

	def __init__(self, database: Database, token_verifier: TokenVerifier) -> None:
		self._database = database
		self._token_verifier = token_verifier

		# Remember the users whose row exists, so only the first request of a user writes one
		self._known_user_ids: set[UUID] = set()

	async def authenticate(self, access_token: str | None) -> AuthenticatedUser:
		if not access_token:
			raise AuthenticationError("sign in first, since this request carries no access token")

		try:
			verified_token = await self._token_verifier.verify_token(access_token)
		except InvalidTokenError as invalid_token_error:
			raise AuthenticationError(
				f"the access token is not valid: {invalid_token_error}"
			) from invalid_token_error

		# Create the users row the first time this user is seen, as the backend acting for no owner
		user_id = verified_token.user_id
		if user_id not in self._known_user_ids:
			async with self._database.open_backend_transaction() as database_connection:
				await create_user(database_connection, user_id)
			self._known_user_ids.add(user_id)

		return AuthenticatedUser(user_id=user_id, expires_at=verified_token.expires_at)

	# Forget a user whose users row was deleted, so their next request creates it again
	def forget_user(self, user_id: UUID) -> None:
		self._known_user_ids.discard(user_id)
