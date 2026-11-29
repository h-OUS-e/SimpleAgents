"""Define what every row model shares, so each one states only the columns of its own table."""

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
	"""Hold one row of a table whose rows each belong to one owner."""

	owner_id: UUID
