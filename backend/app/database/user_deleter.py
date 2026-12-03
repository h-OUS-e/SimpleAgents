"""Define the interface the server deletes a user through, with everything kept for them."""

from typing import Protocol
from uuid import UUID


class UserDeleter(Protocol):
	"""Delete a user with their rows, the checkpoints of their threads, and their file bytes."""

	async def delete_user(self, user_id: UUID, *, is_user_created_again: bool) -> None:
		"""Delete a user with everything the backend keeps for them.

		Call it only once no run of the user is in progress, since a run writes rows and
		checkpoints of its own. A failure partway leaves either the users row or only bytes no
		row refers to, so calling it again finishes the deletion.

		Args:
			user_id: The user to delete.
			is_user_created_again: Whether to create the users row again in the transaction
				that deletes it, which keeps the local user of a backend without sign-in.
		"""
		...
