"""Run the diary graph through a real connection, with a graph adapter that reaches a fake diary."""

import asyncio
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import WebSocketTestSession

from app.graphs.article.graph import ARTICLE_GRAPH_NAME
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.adapters.graphs.registry import DEFAULT_GRAPH_ADAPTER, read_graph_adapter
from app.server.sign_in.authenticator import LOCAL_USER_ID
from tests.automated.article_client import RUN_ID, THREAD_ID, receive_run_events
from tests.automated.diary_graph import DIARY_GRAPH_NAME, build_diary_graph_definition
from tests.automated.diary_graph_adapter import (
	FILE_NOT_SHARED_ERROR_MESSAGE,
	DiaryGraphAdapter,
	DiaryServerDependencies,
	read_diary,
)
from tests.automated.fake_diary import FakeDiary
from tests.automated.fake_file_library import FakeFileLibrary
from tests.automated.fake_run_history import FakeRunHistory
from tests.automated.server_client import create_server_client

OTHER_OWNER_ID = UUID(int=202)
SHARED_FILE_ID = UUID(int=301)
ENTRY_TEXT = "Rain at night"

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Create a client of a server that runs the diary graph with its graph adapter, all in memory
def create_diary_client(
	run_history: FakeRunHistory | None = None, file_library: FakeFileLibrary | None = None
) -> TestClient:
	checkpointer = InMemorySaver()
	return create_server_client(
		[build_diary_graph_definition(checkpointer)],
		checkpointer,
		run_history=run_history,
		file_library=file_library,
		graph_adapters={DIARY_GRAPH_NAME: DiaryGraphAdapter()},
		server_dependencies_type=DiaryServerDependencies,
	)


# Return the diary of a client whose server has started
def read_client_diary(client: TestClient) -> FakeDiary:
	return read_diary(client.app.state.server_dependencies)


# Start a run of the diary graph with this graph input and return its run events
def write_entry(
	websocket: WebSocketTestSession, entry_text: str = ENTRY_TEXT, **other_graph_input: Any
) -> list[dict[str, Any]]:
	websocket.send_json(
		{
			"type": "run-create",
			"run_id": RUN_ID,
			"data": {
				"graph_name": DIARY_GRAPH_NAME,
				"thread_id": THREAD_ID,
				"graph_input": {"entry_text": entry_text, **other_graph_input},
			},
		}
	)
	return receive_run_events(websocket)


# ------------------------------------------------------------------
# Graph input
# ------------------------------------------------------------------


def test_the_graph_receives_the_adapted_graph_input():
	with create_diary_client() as client:
		diary = read_client_diary(client)
		asyncio.run(diary.save_entry(LOCAL_USER_ID, UUID(THREAD_ID), "Fog"))
		asyncio.run(diary.save_entry(LOCAL_USER_ID, UUID(THREAD_ID), "Wind"))

		with client.websocket_connect("/connection") as websocket:
			run_events = write_entry(websocket)

	assert run_events[-1]["type"] == "run-finish"
	assert run_events[-1]["data"]["graph_output"]["summary_text"] == (
		f"2 earlier entries, today: {ENTRY_TEXT}"
	)


def test_the_saved_run_keeps_the_graph_input_the_frontend_sent():
	run_history = FakeRunHistory()

	with create_diary_client(run_history=run_history) as client:
		with client.websocket_connect("/connection") as websocket:
			write_entry(websocket)

	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].graph_input == {
		"entry_text": ENTRY_TEXT,
		"shared_file_id": None,
		"sharing_owner_id": None,
	}


def test_a_refused_run_ends_with_a_run_error_that_carries_the_refusal():
	run_history = FakeRunHistory()

	with create_diary_client(run_history=run_history) as client:
		with client.websocket_connect("/connection") as websocket:
			run_events = write_entry(
				websocket,
				shared_file_id=str(SHARED_FILE_ID),
				sharing_owner_id=str(OTHER_OWNER_ID),
			)
		entry_texts = asyncio.run(
			read_client_diary(client).list_entries(LOCAL_USER_ID, UUID(THREAD_ID))
		)

	# The run ends before its graph executes, and saves nothing to the diary
	assert [run_event["type"] for run_event in run_events] == ["run-start", "run-error"]
	assert run_events[-1]["data"]["error_message"] == FILE_NOT_SHARED_ERROR_MESSAGE
	assert entry_texts == []

	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].run_status == "failed"
	assert runs[0].error_message == FILE_NOT_SHARED_ERROR_MESSAGE


# ------------------------------------------------------------------
# Graph output
# ------------------------------------------------------------------


def test_run_finish_reports_the_graph_output_the_graph_adapter_returned():
	run_history = FakeRunHistory()

	with create_diary_client(run_history=run_history) as client:
		with client.websocket_connect("/connection") as websocket:
			run_events = write_entry(websocket)
		entry_texts = asyncio.run(
			read_client_diary(client).list_entries(LOCAL_USER_ID, UUID(THREAD_ID))
		)

	summary_text = f"0 earlier entries, today: {ENTRY_TEXT}"
	adapted_graph_output = {"summary_text": summary_text, "entry_count": 2}
	assert run_events[-1]["data"]["graph_output"] == adapted_graph_output
	assert entry_texts == [ENTRY_TEXT, summary_text]

	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].graph_output == adapted_graph_output


# ------------------------------------------------------------------
# Run context
# ------------------------------------------------------------------


def test_a_run_reads_the_file_of_another_owner_who_shared_it():
	file_library = FakeFileLibrary()
	asyncio.run(
		file_library.save_file(OTHER_OWNER_ID, SHARED_FILE_ID, b"Sun at dawn", "text/plain")
	)

	with create_diary_client(file_library=file_library) as client:
		read_client_diary(client).share_files(OTHER_OWNER_ID, LOCAL_USER_ID)

		with client.websocket_connect("/connection") as websocket:
			run_events = write_entry(
				websocket,
				shared_file_id=str(SHARED_FILE_ID),
				sharing_owner_id=str(OTHER_OWNER_ID),
			)

	assert run_events[-1]["type"] == "run-finish"
	assert run_events[-1]["data"]["graph_output"]["summary_text"].endswith("shared: Sun at dawn")


def test_a_graph_without_a_graph_adapter_gets_the_default_one():
	graph_adapter = read_graph_adapter(ARTICLE_GRAPH_NAME)

	assert graph_adapter is DEFAULT_GRAPH_ADAPTER
	assert type(graph_adapter) is GraphAdapter
