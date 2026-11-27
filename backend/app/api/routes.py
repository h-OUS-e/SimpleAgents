"""Declare the endpoints of the server."""

from fastapi import APIRouter, WebSocket

from app.api.connection import Connection

router = APIRouter()


# Serve one connection per browser tab until the frontend closes it
@router.websocket("/connection")
async def serve_connection(websocket: WebSocket) -> None:
	connection = Connection(
		websocket,
		websocket.app.state.run_registry,
		websocket.app.state.get_graph_definition,
	)
	await connection.serve()
