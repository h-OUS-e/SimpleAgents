"""Run the article graph under each checkpoint policy, and hold a run of a graph that waits."""

import time
from typing import Any

from fastapi.testclient import TestClient
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.article.graph import ARTICLE_GRAPH_NAME
from app.graphs.graph_definition import GraphDefinition
from app.graphs.registry import build_graph_definitions
from app.settings import CheckpointPolicy, GraphSettings, Settings
from tests.automated.article_client import (
	RUN_ID,
	SECTION_TEXT_PIECES,
	THREAD_ID,
	build_fake_article_graph_definition,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_chat_model import FailingChatModel, FakeChatModel
from tests.automated.fake_checkpointer import FakeCheckpointer
from tests.automated.hold_wait_graph import (
	HOLD_WAIT_GRAPH_NAME,
	WAIT_FOR_HOLD_NODE_NAME,
	build_hold_wait_graph_definition,
)
from tests.automated.server_client import create_server_client

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Return the default settings with the checkpoints of the article graph set to this policy
def set_checkpoint_policy(checkpoint_policy: CheckpointPolicy) -> Settings:
	return DEFAULT_SETTINGS.model_copy(
		update={"graphs": {ARTICLE_GRAPH_NAME: GraphSettings(checkpoints=checkpoint_policy)}}
	)


# Create a client of a server that runs the article graph on fake models under this policy
def create_checkpoints_client(
	checkpoint_policy: CheckpointPolicy,
	checkpointer: BaseCheckpointSaver,
	writer_model: FakeChatModel | None = None,
) -> TestClient:
	# Build the graph the way the server does, with the checkpointer the policy allows
	def build_graph_definition(
		graph_name: str, settings: Settings, graph_checkpointer: BaseCheckpointSaver | None
	) -> GraphDefinition:
		return build_fake_article_graph_definition(
			create_planner_model(),
			writer_model or create_writer_model(),
			graph_checkpointer,
			settings=settings,
		)

	graph_definitions = build_graph_definitions(
		[ARTICLE_GRAPH_NAME],
		set_checkpoint_policy(checkpoint_policy),
		checkpointer,
		build_graph_definition,
	)
	return create_server_client(list(graph_definitions.values()), checkpointer)


# Run the article graph to its end on the thread of the tests and return its run events
def complete_run(client: TestClient) -> list[dict[str, Any]]:
	with client.websocket_connect("/connection") as websocket:
		create_run(websocket)
		return receive_run_events(websocket)


# Start a run of the article graph, cancel it at the first message delta, and return its run events
def cancel_run(client: TestClient) -> list[dict[str, Any]]:
	with client.websocket_connect("/connection") as websocket:
		create_run(websocket)
		while websocket.receive_json()["type"] != "message-delta":
			pass
		websocket.send_json({"type": "run-cancel", "run_id": RUN_ID})
		return receive_run_events(websocket)


# ------------------------------------------------------------------
# Checkpoint policies
# ------------------------------------------------------------------


def test_a_graph_whose_checkpoints_are_off_saves_no_checkpoint():
	checkpointer = FakeCheckpointer()

	with create_checkpoints_client("off", checkpointer) as client:
		run_events = complete_run(client)

	assert run_events[-1]["data"]["run_status"] == "completed"
	assert checkpointer.count_checkpoints(THREAD_ID) == {}
	assert checkpointer.prune_requests == []


def test_keep_all_saves_a_checkpoint_after_every_step_and_prunes_nothing():
	checkpointer = FakeCheckpointer()

	with create_checkpoints_client("keep_all", checkpointer) as client:
		complete_run(client)

	# The root namespace and the namespace of every agent call hold checkpoints
	checkpoint_counts = checkpointer.count_checkpoints(THREAD_ID)
	assert checkpoint_counts[""] > 1
	assert len(checkpoint_counts) > 1
	assert checkpointer.prune_requests == []


def test_keep_latest_saves_one_checkpoint_when_the_run_ends_and_prunes_the_thread():
	checkpointer = FakeCheckpointer()

	with create_checkpoints_client("keep_latest", checkpointer) as client:
		complete_run(client)

	assert checkpointer.count_checkpoints(THREAD_ID) == {"": 1}
	assert checkpointer.prune_requests == [([THREAD_ID], "keep_latest")]


def test_delete_leaves_no_checkpoint_once_the_run_ends():
	checkpointer = FakeCheckpointer()

	with create_checkpoints_client("delete", checkpointer) as client:
		complete_run(client)

	assert checkpointer.count_checkpoints(THREAD_ID) == {}
	assert checkpointer.prune_requests == [([THREAD_ID], "delete")]


# ------------------------------------------------------------------
# Runs that do not complete
# ------------------------------------------------------------------


def test_a_cancelled_run_applies_its_checkpoint_policy():
	checkpointer = FakeCheckpointer()
	writer_model = FakeChatModel(text_pieces=SECTION_TEXT_PIECES, piece_delay_seconds=0.05)

	with create_checkpoints_client("delete", checkpointer, writer_model) as client:
		run_events = cancel_run(client)

	assert run_events[-1]["data"]["run_status"] == "cancelled"
	assert checkpointer.count_checkpoints(THREAD_ID) == {}
	assert checkpointer.prune_requests == [([THREAD_ID], "delete")]


def test_a_failed_run_applies_its_checkpoint_policy():
	checkpointer = FakeCheckpointer()
	writer_model = FailingChatModel(text_pieces=SECTION_TEXT_PIECES)

	with create_checkpoints_client("delete", checkpointer, writer_model) as client:
		run_events = complete_run(client)

	assert run_events[-1]["type"] == "run-error"
	assert checkpointer.count_checkpoints(THREAD_ID) == {}
	assert checkpointer.prune_requests == [([THREAD_ID], "delete")]


def test_a_run_whose_checkpoints_cannot_be_pruned_still_completes():
	# InMemorySaver refuses every prune
	with create_checkpoints_client("keep_latest", InMemorySaver()) as client:
		run_events = complete_run(client)

	assert run_events[-1]["data"]["run_status"] == "completed"


# ------------------------------------------------------------------
# Holds
# ------------------------------------------------------------------


def test_a_hold_reaches_the_run_context_of_a_run_in_progress():
	checkpointer = InMemorySaver()
	hold_wait_graph_definition = build_hold_wait_graph_definition(checkpointer)

	with create_server_client([hold_wait_graph_definition], checkpointer) as client:
		with client.websocket_connect("/connection") as websocket:
			websocket.send_json(
				{
					"type": "run-create",
					"run_id": RUN_ID,
					"data": {
						"graph_name": HOLD_WAIT_GRAPH_NAME,
						"thread_id": THREAD_ID,
						"graph_input": {"max_wait_seconds": 5},
					},
				}
			)

			# Hold the run only once its node waits, which is after its run context was built
			node_start = websocket.receive_json()
			while node_start["type"] != "node-start":
				node_start = websocket.receive_json()
			earliest_hold_moment = time.monotonic()
			websocket.send_json({"type": "run-hold", "run_id": RUN_ID, "data": {}})
			run_events = receive_run_events(websocket)
			latest_hold_moment = time.monotonic()

	# The node read the one hold, recorded at the moment the server received it
	assert node_start["data"]["node_name"] == WAIT_FOR_HOLD_NODE_NAME
	assert run_events[-1]["data"]["run_status"] == "completed"
	hold_moments = run_events[-1]["data"]["graph_output"]["hold_moments"]
	assert len(hold_moments) == 1
	assert earliest_hold_moment <= hold_moments[0] <= latest_hold_moment


# ------------------------------------------------------------------
# Deleted threads
# ------------------------------------------------------------------


def test_a_thread_of_a_graph_whose_checkpoints_are_off_can_be_deleted():
	with create_checkpoints_client("off", FakeCheckpointer()) as client:
		complete_run(client)
		delete_response = client.delete(f"/threads/{THREAD_ID}")
		threads_response = client.get("/threads")

	assert delete_response.status_code == 204
	assert threads_response.json() == []
