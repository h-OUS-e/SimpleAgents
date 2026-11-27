# WebSocket transport between frontend and backend

The frontend and backend talk over one WebSocket connection per browser tab, carrying many runs told apart by `run_id`. Server-sent events are the usual choice for streaming model output, but this repo exists for prototyping experiences where the frontend steers a run while it is generating, and where live audio models may be added later. Both need the frontend to send at any moment on a connection that outlives a single run.

## Considered Options

- **Server-sent events**: plain HTTP, so status codes, authentication headers and proxies work unchanged, and FastAPI has built-in support since 0.135.0. Rejected because steering or cancelling needs a second request per action, and it cannot carry live audio.
- **LangGraph Agent Server with `useStream`**: gives threads, persistence and a ready frontend client. Rejected because it fixes the transport and the event shapes to the library's own.

## Consequences

- We own the client event and server event shapes, reconnection, and keep-alive.
- FastAPI's generated API description does not cover WebSocket endpoints, so frontend types are generated from the Pydantic event models directly.
- Browsers cannot send authentication headers when opening a WebSocket, so any future authentication must use another mechanism.
