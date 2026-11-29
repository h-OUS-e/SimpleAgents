"""Declare the endpoints of the server."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, status

from app.api.connection import Connection
from app.api.server_dependencies import ServerDependencies
from app.config import LOCAL_USER_ID
from app.run_history import RunHistoryError, SavedRun, SavedThread

router = APIRouter()


# Return the user a request acts for, who is the local user while the backend has no sign-in
def read_owner_id() -> UUID:
	return LOCAL_USER_ID


# Return the server dependencies that were opened when the server started
def read_server_dependencies(request: Request) -> ServerDependencies:
	return request.app.state.server_dependencies


OwnerId = Annotated[UUID, Depends(read_owner_id)]
OpenServerDependencies = Annotated[ServerDependencies, Depends(read_server_dependencies)]


# ------------------------------------------------------------------
# Connection
# ------------------------------------------------------------------


# Serve one connection per browser tab until the frontend closes it
@router.websocket("/connection")
async def serve_connection(websocket: WebSocket, owner_id: OwnerId) -> None:
	connection = Connection(
		websocket,
		websocket.app.state.run_registry,
		websocket.app.state.server_dependencies.graph_definitions,
		owner_id,
	)
	await connection.serve()


# ------------------------------------------------------------------
# Saved threads and runs
# ------------------------------------------------------------------


# List the threads of the owner, the one used last first, optionally of one graph only
@router.get("/threads")
async def list_threads(
	server_dependencies: OpenServerDependencies, owner_id: OwnerId, graph_name: str | None = None
) -> list[SavedThread]:
	return await server_dependencies.run_history.list_threads(owner_id, graph_name)


# List the runs of one thread of the owner, the newest first
@router.get("/threads/{thread_id}/runs")
async def list_runs(
	thread_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> list[SavedRun]:
	runs = await server_dependencies.run_history.list_runs(owner_id, thread_id)
	if runs is None:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no thread with thread_id '{thread_id}'")
	return runs


# Delete one thread of the owner, together with its runs and its checkpoints
@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(
	thread_id: UUID, server_dependencies: OpenServerDependencies, owner_id: OwnerId
) -> None:
	# Delete the thread and its runs first, which checks that the owner may delete it
	try:
		was_deleted = await server_dependencies.run_history.delete_thread(owner_id, thread_id)
	except RunHistoryError as run_history_error:
		raise HTTPException(status.HTTP_409_CONFLICT, str(run_history_error)) from run_history_error
	if not was_deleted:
		raise HTTPException(status.HTTP_404_NOT_FOUND, f"no thread with thread_id '{thread_id}'")

	await server_dependencies.checkpointer.adelete_thread(str(thread_id))
