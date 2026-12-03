"""Run graphs through a real connection with graph adapters, one of which reaches a fake diary."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import WebSocketTestSession

from app.database.run_history import FinishedRunStatus
from app.graphs.article.agents.planner.agent import PLANNER_AGENT_NAME
from app.graphs.article.agents.writer.agent import WRITER_AGENT_NAME
from app.graphs.article.graph import ARTICLE_GRAPH_NAME
from app.server.adapters.graphs.graph_adapter import GraphAdapter
from app.server.adapters.graphs.registry import DEFAULT_GRAPH_ADAPTER, read_graph_adapter
from app.server.runs.partial_output import PartialOutput
from app.server.server_dependencies import ServerDependencies
from app.server.sign_in.authenticator import LOCAL_USER_ID
from tests.automated.article_client import (
	ARTICLE_OUTLINE,
	RUN_ID,
	SECTION_TEXT,
	SECTION_TEXT_PIECES,
	THREAD_ID,
	build_fake_article_graph_definition,
	create_planner_model,
	create_run,
	create_writer_model,
	receive_run_events,
)
from tests.automated.diary_graph import DIARY_GRAPH_NAME, build_diary_graph_definition
from tests.automated.diary_graph_adapter import (
	FILE_NOT_SHARED_ERROR_MESSAGE,
	DiaryGraphAdapter,
	DiaryServerDependencies,
	read_diary,
)
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_diary import FakeDiary
from tests.automated.fake_file_library import FakeFileLibrary
from tests.automated.fake_run_history import FakeRunHistory
from tests.automated.server_client import create_server_client

OTHER_OWNER_ID = UUID(int=202)
SHARED_FILE_ID = UUID(int=301)
ENTRY_TEXT = "Rain at night"
WRITER_ERROR_MESSAGE = "the writer model stopped"

# ------------------------------------------------------------------
# Graph adapters and models
# ------------------------------------------------------------------


class PartialOutputGraphAdapter(GraphAdapter):
	"""Record the partial output of every run, and return it as the graph output when unfinished."""

	def __init__(self, is_failing: bool = False) -> None:
		self.is_failing = is_failing
		self.received_run_statuses: list[FinishedRunStatus] = []
		self.received_partial_outputs: list[PartialOutput] = []
		self.returned_graph_outputs: list[dict[str, Any] | None] = []

	async def adapt_graph_output(
		self,
		run_status: FinishedRunStatus,
		graph_output: dict[str, Any] | None,
		*,
		partial_output: PartialOutput,
		owner_id: UUID,
		thread_id: UUID,
		run_id: UUID,
		server_dependencies: ServerDependencies,
	) -> dict[str, Any] | None:
		self.received_run_statuses.append(run_status)
		self.received_partial_outputs.append(partial_output)
		if self.is_failing:
			raise RuntimeError("the partial output could not be saved")

		# Report every task output of a run that did not complete, the way a chat app keeps a reply
		if run_status != "completed":
			graph_output = {
				"task_outputs": [asdict(task_output) for task_output in partial_output.task_outputs]
			}
		self.returned_graph_outputs.append(graph_output)
		return graph_output


class FailingChatModel(FakeChatModel):
	"""Stream the first scripted pieces of the output, then fail the model call."""

	streamed_piece_count: int = 2

	async def _astream(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> AsyncIterator[ChatGenerationChunk]:
		streamed_piece_count = 0
		async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
			if streamed_piece_count == self.streamed_piece_count:
				raise RuntimeError(WRITER_ERROR_MESSAGE)
			streamed_piece_count += 1
			yield chunk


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


# Create a client of a server that runs the article graph on fake models with this graph adapter
def create_article_client(
	planner_model: FakeChatModel,
	writer_model: FakeChatModel,
	graph_adapter: GraphAdapter,
	run_history: FakeRunHistory | None = None,
) -> TestClient:
	checkpointer = InMemorySaver()
	return create_server_client(
		[build_fake_article_graph_definition(planner_model, writer_model, checkpointer)],
		checkpointer,
		run_history=run_history,
		graph_adapters={ARTICLE_GRAPH_NAME: graph_adapter},
	)


# Start a run of the article graph, cancel it at the first run event that matches, and return all
def cancel_article_run(
	websocket: WebSocketTestSession, is_cancel_point: Callable[[dict[str, Any]], bool]
) -> list[dict[str, Any]]:
	create_run(websocket)

	# Receive run events until the cancel point, then cancel and receive the rest
	run_events: list[dict[str, Any]] = []
	while not run_events or not is_cancel_point(run_events[-1]):
		run_events.append(websocket.receive_json())
	websocket.send_json({"type": "run-cancel", "run_id": RUN_ID})
	return run_events + receive_run_events(websocket)


# Return the message deltas each task streamed, joined, keyed by task id
def join_message_deltas(run_events: list[dict[str, Any]]) -> dict[str, str]:
	message_texts: dict[str, str] = {}
	for run_event in run_events:
		if run_event["type"] == "message-delta":
			run_event_data = run_event["data"]
			task_id = run_event_data["task_id"]
			message_texts[task_id] = (
				message_texts.get(task_id, "") + run_event_data["message_delta"]
			)
	return message_texts


# Return whether a run event is the first delta of the title of the planner
def is_title_delta(run_event: dict[str, Any]) -> bool:
	return run_event["type"] == "field-delta" and run_event["data"]["field_path"] == ["title"]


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
# Partial output
# ------------------------------------------------------------------


def test_a_cancelled_run_gives_its_graph_adapter_the_fields_and_text_streamed_so_far():
	graph_adapter = PartialOutputGraphAdapter()
	writer_model = FakeChatModel(text_pieces=SECTION_TEXT_PIECES, piece_delay_seconds=0.05)

	# Cancel the run while the writers stream their text, after the planner has finished
	with create_article_client(create_planner_model(), writer_model, graph_adapter) as client:
		with client.websocket_connect("/connection") as websocket:
			run_events = cancel_article_run(
				websocket, lambda run_event: run_event["type"] == "message-delta"
			)

	assert graph_adapter.received_run_statuses == ["cancelled"]
	task_outputs = graph_adapter.received_partial_outputs[0].task_outputs

	# The planner task holds its whole structured output, which finished before the cancel
	assert task_outputs[0].node_name == PLANNER_AGENT_NAME
	assert task_outputs[0].structured_output == ARTICLE_OUTLINE

	# Each writer task holds the text it streamed before the cancel, a part of its section
	streamed_message_texts = join_message_deltas(run_events)
	writer_outputs = [
		task_output for task_output in task_outputs if task_output.node_name == WRITER_AGENT_NAME
	]
	assert writer_outputs
	for writer_output in writer_outputs:
		assert writer_output.message_text == streamed_message_texts.get(writer_output.task_id, "")
		assert len(writer_output.message_text) < len(SECTION_TEXT)
		assert SECTION_TEXT.startswith(writer_output.message_text)
	assert any(writer_output.message_text for writer_output in writer_outputs)

	# run-finish reports what the graph adapter returned
	assert run_events[-1]["type"] == "run-finish"
	assert run_events[-1]["data"] == {
		"run_status": "cancelled",
		"graph_output": graph_adapter.returned_graph_outputs[0],
	}


def test_a_cancelled_run_gives_its_graph_adapter_the_text_of_an_unfinished_string_field():
	graph_adapter = PartialOutputGraphAdapter()
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	# Cancel the run while the planner streams the title of its structured output
	with create_article_client(planner_model, create_writer_model(), graph_adapter) as client:
		with client.websocket_connect("/connection") as websocket:
			run_events = cancel_article_run(websocket, is_title_delta)

	# The title never finished, so it holds the text its deltas carried
	streamed_title = "".join(
		run_event["data"]["field_delta"] for run_event in run_events if is_title_delta(run_event)
	)
	assert not any(
		run_event["type"] == "field-finish" and run_event["data"]["field_path"] == ["title"]
		for run_event in run_events
	)
	planner_output = graph_adapter.received_partial_outputs[0].task_outputs[0]
	assert planner_output.node_name == PLANNER_AGENT_NAME
	assert planner_output.structured_output == {"title": streamed_title}
	assert ARTICLE_OUTLINE["title"].startswith(streamed_title)


def test_a_failing_graph_adapter_still_leaves_a_cancelled_run_saved_as_cancelled():
	run_history = FakeRunHistory()
	graph_adapter = PartialOutputGraphAdapter(is_failing=True)
	planner_model = create_planner_model(piece_delay_seconds=0.05)

	with create_article_client(
		planner_model, create_writer_model(), graph_adapter, run_history
	) as client:
		with client.websocket_connect("/connection") as websocket:
			run_events = cancel_article_run(websocket, is_title_delta)

	assert graph_adapter.received_run_statuses == ["cancelled"]
	assert run_events[-1]["data"] == {"run_status": "cancelled", "graph_output": None}

	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].run_status == "cancelled"
	assert runs[0].graph_output is None


def test_a_failed_run_saves_what_its_graph_adapter_returned_and_reports_the_same_run_error():
	run_history = FakeRunHistory()
	graph_adapter = PartialOutputGraphAdapter()
	writer_model = FailingChatModel(text_pieces=SECTION_TEXT_PIECES)

	with create_article_client(
		create_planner_model(), writer_model, graph_adapter, run_history
	) as client:
		with client.websocket_connect("/connection") as websocket:
			create_run(websocket)
			run_events = receive_run_events(websocket)

	# The graph adapter receives the text each writer streamed before the model call failed
	assert graph_adapter.received_run_statuses == ["failed"]
	streamed_message_texts = join_message_deltas(run_events)
	writer_outputs = [
		task_output
		for task_output in graph_adapter.received_partial_outputs[0].task_outputs
		if task_output.node_name == WRITER_AGENT_NAME
	]
	assert writer_outputs
	for writer_output in writer_outputs:
		assert writer_output.message_text == streamed_message_texts.get(writer_output.task_id, "")
		assert SECTION_TEXT.startswith(writer_output.message_text)
	assert any(writer_output.message_text for writer_output in writer_outputs)

	# run-error carries only the error, and the saved run keeps what the graph adapter returned
	runs = asyncio.run(run_history.list_runs(LOCAL_USER_ID, UUID(THREAD_ID)))
	assert runs is not None
	assert runs[0].run_status == "failed"
	assert runs[0].graph_output == graph_adapter.returned_graph_outputs[0]
	assert run_events[-1]["type"] == "run-error"
	assert run_events[-1]["data"] == {"error_message": runs[0].error_message}
	assert WRITER_ERROR_MESSAGE in run_events[-1]["data"]["error_message"]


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
