"""Save and read files as one run does, through the file storage port a graph receives."""

from uuid import UUID

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.database.file_library import RunFileStorage
from app.ports.file_storage import MissingFileError
from app.server.sign_in.authenticator import LOCAL_USER_ID
from tests.automated.article_client import RUN_ID, THREAD_ID, receive_run_events
from tests.automated.fake_chat_model import FakeChatModel
from tests.automated.fake_file_library import FakeFileLibrary
from tests.automated.file_note_graph import (
	FILE_NOTE_AGENT_GRAPH_NAME,
	FILE_NOTE_GRAPH_NAME,
	NOTE_CONTENT_TYPE,
	NOTE_FILE_NAME,
	SAVE_NOTE_TOOL_NAME,
	build_file_note_agent_graph_definition,
	build_file_note_graph_definition,
)
from tests.automated.server_client import create_server_client

OWNER_ID = UUID(int=201)
OTHER_OWNER_ID = UUID(int=202)
NOTE_TEXT = "Rain at night"

# ------------------------------------------------------------------
# Run file storage
# ------------------------------------------------------------------


async def test_saves_a_file_for_the_owner_of_the_run_and_names_the_run() -> None:
	file_library = FakeFileLibrary()
	file_storage = RunFileStorage(file_library, OWNER_ID, UUID(RUN_ID))

	file_id = await file_storage.save_file(b"bytes", "image/png", "rain.png")
	files = await file_library.list_files(OWNER_ID)

	assert [file.file_id for file in files] == [file_id]
	assert files[0].run_id == UUID(RUN_ID)
	assert files[0].content_type == "image/png"
	assert files[0].file_name == "rain.png"


async def test_reads_a_file_the_owner_of_the_run_saved() -> None:
	file_storage = RunFileStorage(FakeFileLibrary(), OWNER_ID, UUID(RUN_ID))
	file_id = await file_storage.save_file(b"bytes", "image/png")

	file_content = await file_storage.read_file(file_id)

	assert file_content.file_bytes == b"bytes"
	assert file_content.content_type == "image/png"


async def test_refuses_to_read_the_file_of_another_owner() -> None:
	file_library = FakeFileLibrary()
	other_file_storage = RunFileStorage(file_library, OTHER_OWNER_ID, UUID(RUN_ID))
	file_id = await other_file_storage.save_file(b"bytes", "image/png")

	file_storage = RunFileStorage(file_library, OWNER_ID, UUID(RUN_ID))
	with pytest.raises(MissingFileError):
		await file_storage.read_file(file_id)


# ------------------------------------------------------------------
# A graph that uses the port
# ------------------------------------------------------------------


def test_a_node_saves_and_reads_a_file_through_the_run_context():
	checkpointer = InMemorySaver()
	file_note_graph_definition = build_file_note_graph_definition(checkpointer)

	with create_server_client([file_note_graph_definition], checkpointer) as client:
		with client.websocket_connect("/connection") as websocket:
			websocket.send_json(
				{
					"type": "run-create",
					"run_id": RUN_ID,
					"data": {
						"graph_name": FILE_NOTE_GRAPH_NAME,
						"thread_id": THREAD_ID,
						"graph_input": {"note_text": NOTE_TEXT},
					},
				}
			)
			run_finish = receive_run_events(websocket)[-1]
		files = client.get("/files").json()

	# The graph output carries the file id, and the node read back what it saved
	assert run_finish["type"] == "run-finish"
	assert run_finish["data"]["graph_output"]["read_note_text"] == NOTE_TEXT

	# The file belongs to the user who started the run, and names that run
	assert len(files) == 1
	assert files[0]["file_id"] == run_finish["data"]["graph_output"]["file_id"]
	assert files[0]["run_id"] == RUN_ID
	assert files[0]["content_type"] == NOTE_CONTENT_TYPE
	assert files[0]["file_name"] == NOTE_FILE_NAME


async def test_a_tool_saves_a_file_through_the_run_context_of_its_agent():
	checkpointer = InMemorySaver()
	file_library = FakeFileLibrary()
	note_writer_model = FakeChatModel(
		tool_calls_per_model_call=[
			[{"name": SAVE_NOTE_TOOL_NAME, "args": {"note_text": NOTE_TEXT}}]
		],
		text_pieces=["The note ", "is saved."],
	)
	graph_definition = build_file_note_agent_graph_definition(note_writer_model, checkpointer)

	with create_server_client(
		[graph_definition], checkpointer, file_library=file_library
	) as client:
		with client.websocket_connect("/connection") as websocket:
			websocket.send_json(
				{
					"type": "run-create",
					"run_id": RUN_ID,
					"data": {
						"graph_name": FILE_NOTE_AGENT_GRAPH_NAME,
						"thread_id": THREAD_ID,
						"graph_input": {"note_text": NOTE_TEXT},
					},
				}
			)
			server_events = receive_run_events(websocket)
		files = client.get("/files").json()

	# The tool finished without an error, and the agent went on to answer
	tool_event_types = [
		event["type"] for event in server_events if event["type"].startswith("tool-")
	]
	assert tool_event_types == ["tool-start", "tool-finish"]
	assert server_events[-1]["data"]["graph_output"] == {"agent_text": "The note is saved."}

	# The file holds the note, belongs to the user who started the run, and names that run
	assert len(files) == 1
	assert files[0]["run_id"] == RUN_ID
	file_content = await file_library.read_file(LOCAL_USER_ID, UUID(files[0]["file_id"]))
	assert file_content is not None
	assert file_content.file_bytes == NOTE_TEXT.encode()
