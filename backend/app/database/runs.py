"""Define the row model of the runs table."""

from typing import Any, ClassVar, Literal
from uuid import UUID

from app.database.table_row import OwnedTableRow

RunStatus = Literal["in_progress", "completed", "cancelled", "failed"]


class RunRow(OwnedTableRow):
	table_name: ClassVar[str] = "runs"

	thread_id: UUID
	run_status: RunStatus
	graph_input: dict[str, Any]
	graph_output: dict[str, Any] | None
	error_message: str | None
