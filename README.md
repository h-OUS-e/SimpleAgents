# SimpleAgents

A small, reusable structure for building multi-agent systems with LangGraph. Agents return structured output that streams to the browser field by field, over a WebSocket connection that survives drops.

The example graph, `article`, plans an outline with one agent, writes every section in parallel with a second agent, and joins the sections in a node that calls no model.

## Run it

Put your API key in `backend/.env` (copy `backend/.env.example`), then start each side in its own terminal.

```
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

```
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Models are chosen in `backend/app/config.py`.

## Run on a ChatGPT login

A model named with the `openai_codex` provider runs on your ChatGPT plan and needs no API key. Sign in once:

```
cd backend
uv run python -m scripts.login_chatgpt
```

Then name the model in `backend/app/config.py`, for example `openai_codex:gpt-6.2-sol`. Each agent is configured separately, so some can run on the login while others keep an API key model.

The login goes through `_ChatOpenAICodex`, a private class of `langchain-openai` that is experimental and unofficial. It can change in any release, and it is meant for your own account only. Claude models have no such class and always need the API key.

## Test it

```
cd backend
uv run pytest
```

The tests run whole graphs through a real WebSocket connection against a fake chat model, so they make no model calls.

## Run one node

```
cd backend
uv run python -m scripts.run_node article planner
```

This runs the node without the rest of its graph. It prints each run event as it arrives, as the JSON text the frontend would receive, and then the graph state after the node. The node input is read from `backend/scripts/node_inputs/<graph_name>/<node_name>.json`, or from the file you pass with `--node-input-path`. An agent node calls its real model, so it needs the API key or ChatGPT login of that model and spends tokens.

## How it fits together

```
frontend  --client events-->  connection  -->  run  -->  graph (LangGraph)
frontend  <--server events--  connection  <--  graph event adapter  <--  graph events
```

A run belongs to the server, not to the connection. If the connection drops, the run keeps going, and the frontend asks for the events it missed when it reconnects.

| Where | What |
|---|---|
| `backend/app/events.py` | Every client event and server event, with the rules for adding one |
| `backend/app/streaming/field_parser.py` | The single-pass parser that turns streamed JSON into field events |
| `backend/app/streaming/` | The two transformers that read LangGraph's stream |
| `backend/app/adapters/` | Client events to graph input, graph events to server events |
| `backend/app/api/` | The connection endpoint and the runs in progress |
| `backend/app/graphs/article/` | The example graph, its agents and their prompts |
| `frontend/src/lib/connection/` | The WebSocket connection, with reconnection |
| `frontend/src/lib/run_state/` | What the page shows for a run, built from server events |
| `frontend/src/routes/` | The article page |

`CONTEXT.md` defines the vocabulary. `docs/adr/` records why the transport is WebSocket and why the field parser is our own.

## Add a graph

1. Create `backend/app/graphs/<graph_name>/` with `graph.py`, `state.py`, `nodes.py`, and one folder per agent under `agents/`.
2. Have `graph.py` return a `GraphDefinition`, and pass every agent that has a structured output schema to `create_stream_transformers`.
3. Add the graph to `backend/app/graphs/registry.py`.
4. Add a node input file for every node under `backend/scripts/node_inputs/<graph_name>/`, and update it whenever the input of that node changes.

The frontend needs no new plumbing: start a run with `run_state_registry.create_run(graph_name, thread_id, graph_input)` and read `run_state.tasks`.

## Change an event

Edit `backend/app/events.py`, then regenerate the frontend types:

```
cd backend
uv run python -m scripts.export_event_schema
cd ../frontend
npm run generate:events
```

## Known limits

- LangGraph marks `stream_events(version="v3")` as experimental. Only `streaming/field_transformer.py`, `streaming/task_transformer.py` and `adapters/graph_event_adapter.py` depend on it.
- Steering reaches an agent before its next model call. It does not interrupt a model call that is already generating.
- Checkpoints and kept run events live in memory and are lost when the server restarts.
