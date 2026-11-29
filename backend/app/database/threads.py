"""Define the row model of the threads table."""

from typing import ClassVar

from app.database.table_row import OwnedTableRow


class ThreadRow(OwnedTableRow):
	table_name: ClassVar[str] = "threads"

	graph_name: str
