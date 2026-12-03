"""Define what every row model shares, so each one states only the columns of its own table.

A row model extends the base of its table kind, which the table tests read to know the policies
the table needs. `backend/app/database/AGENTS.md` describes the three table kinds.
"""

from datetime import datetime
from typing import ClassVar
from uuid import UUID, uuid7

from pydantic import BaseModel, ConfigDict


# Return a new row id, which sorts after every row id created before it
def create_row_id() -> UUID:
	return uuid7()


class TableRow(BaseModel):
	"""Hold one row of a table, with one field per column and no other field."""

	model_config = ConfigDict(extra="forbid", frozen=True)

	# Names the table whose rows this row model holds
	table_name: ClassVar[str]

	id: UUID
	created_at: datetime
	updated_at: datetime


class OwnedTableRow(TableRow):
	"""Hold one row of an owned table, which only its owner reads and writes."""

	owner_id: UUID


class SharedTableRow(OwnedTableRow):
	"""Hold one row of a shared table, which its owner writes and the users its owner named read."""


class ShareTableRow(OwnedTableRow):
	"""Hold one share, a row of a `<table>_shares` table that lets one user read one shared row."""

	shared_with_user_id: UUID


class PublicTableRow(TableRow):
	"""Hold one row of a public table, which every user reads and only the backend writes."""
