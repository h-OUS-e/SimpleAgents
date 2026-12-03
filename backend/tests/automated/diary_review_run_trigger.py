"""Give the diary review graph a run trigger, which starts a review once an owner wrote enough."""

from uuid import UUID

from app.server.run_triggers.run_trigger import RunTrigger
from app.server.server_dependencies import ServerDependencies
from tests.automated.diary_graph import DIARY_GRAPH_NAME
from tests.automated.diary_graph_adapter import read_diary
from tests.automated.diary_review_graph import DIARY_REVIEW_GRAPH_NAME

# Names how many unreviewed entries an owner has before a review is due, two per diary run
MIN_UNREVIEWED_ENTRY_COUNT = 4


class DiaryReviewRunTrigger(RunTrigger):
	"""Start a review of the diary of an owner once they have enough unreviewed entries."""

	graph_name = DIARY_REVIEW_GRAPH_NAME
	checked_after_graph_name = DIARY_GRAPH_NAME

	async def is_run_due(self, owner_id: UUID, *, server_dependencies: ServerDependencies) -> bool:
		unreviewed_entries = await read_diary(server_dependencies).list_unreviewed_entries(owner_id)
		return len(unreviewed_entries) >= MIN_UNREVIEWED_ENTRY_COUNT

	async def list_due_owner_ids(self, *, server_dependencies: ServerDependencies) -> list[UUID]:
		return await read_diary(server_dependencies).list_owner_ids_with_unreviewed_entries(
			MIN_UNREVIEWED_ENTRY_COUNT
		)
