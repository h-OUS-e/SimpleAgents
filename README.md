# SimpleAgents

A small, reusable structure for building multi-agent systems with LangGraph. Agents return structured output that streams to the browser field by field, over a WebSocket connection that survives drops. Threads, runs and checkpoints are kept in Postgres, so a thread is still there after the server restarts.

The example graph, `article`, plans an outline with one agent that can search the web, writes every section in parallel with a second agent, and joins the sections in a node that calls no model.

## Run it

Put your API keys in `backend/.env` (copy `backend/.env.example`). `GOOGLE_API_KEY` is for the model that embeds saved images. The server starts without it and logs a warning, and images are then saved without an embedding, so the Similar action on the image page finds nothing until a key is set. The planner searches through [Tavily](https://tavily.com), so the server refuses to start without `TAVILY_API_KEY`.

The backend keeps its data in Postgres, which runs on your machine through Supabase. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and the [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started), then start Postgres from the repo root. The first start downloads several Docker images.

```
supabase start
```

`DATABASE_URL` and the `FILE_BUCKET_` settings in `backend/.env.example` already point at this local Postgres and at the local file bucket, whose keys are the same on every machine. The server refuses to start when a setting is missing or Postgres does not answer, and it creates the bucket the first time it starts. You can browse the tables at http://127.0.0.1:54323.

Then start each side in its own terminal.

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

The tests run whole graphs through a real WebSocket connection against a fake chat model and a fake Tavily client, so they call no model and never search the web.

The tests in `backend/tests/automated/database/` run against the local Postgres and are skipped when it is not running. They always use the address of `supabase start`, never `DATABASE_URL`, so they cannot write to a hosted database.

## Run one node

```
cd backend
uv run python -m scripts.run_node article planner
```

This runs the node without the rest of its graph. It prints each run event as it arrives, as the JSON text the frontend would receive, and then the graph state after the node. The node input is read from `backend/scripts/node_inputs/<graph_name>/<node_name>.json`, or from the file you pass with `--node-input-path`. An agent node calls its real model and its real tools, so it needs their API keys or the ChatGPT login of that model, and it spends tokens and search credits.

## Turn on sign-in

`SIGN_IN=off` in `backend/.env` lets one local user own everything, which suits work on your own machine. To require a signed-in user, set these three and restart the backend:

```
SIGN_IN=supabase
SUPABASE_URL=http://127.0.0.1:54321
SUPABASE_PUBLISHABLE_KEY=<the publishable key that `supabase status` prints>
```

The frontend needs no setting of its own. It asks the backend whether to sign the person in, and shows a sign-in form when it must. The person enters an email address and opens the link they are sent. Locally no email leaves your machine: every sign-in link lands in the inbox at http://127.0.0.1:54324.

The backend refuses to start without `SIGN_IN`, so a server never runs without sign-in by accident.

Two things need setup of their own on a hosted project:

- Email. Supabase's built-in sender is meant for testing, so give the project an email provider under Authentication in its dashboard, and add the address of your frontend to its redirect URLs.
- Google. Create OAuth credentials in the Google Cloud console and enter them under Authentication, Providers. The sign-in form shows a "Continue with Google" button as soon as the project offers Google, with no change to the code.

## Embed files

```
cd backend
uv run python -m scripts.embed_files
```

A saved image is embedded in the background, so this is only needed to catch up: after an embedding failed, after `FILE_EMBEDDING_MODEL` changed, or after a content type was added to `EMBEDDED_FILE_CONTENT_TYPES`. It embeds every file that has no embedding from the current model, and it calls the model once per file, which is billed.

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
| `backend/app/streaming/` | The three transformers that read LangGraph's stream |
| `backend/app/adapters/` | Client events to graph input, graph events to server events |
| `backend/app/api/` | The connection endpoint, the HTTP routes for saved threads, runs and files, and the runs in progress |
| `backend/app/run_history.py` | What is saved about threads and runs, and the interface the api layer saves through |
| `backend/app/file_library.py` | What is saved about files, and the interface the api layer reaches them through |
| `backend/app/file_bucket.py` | The S3 bucket that holds the bytes of files, and the file links it signs |
| `backend/app/file_embedder.py` | The model that turns a file into an embedding, which similar file search compares |
| `backend/app/authenticator.py` | The interface that names the user a request acts for, and the one for a backend without sign-in |
| `backend/app/token_verifier.py` | The check of an access token against the public keys of Supabase Auth |
| `backend/app/sign_in.py` | The sign-in settings read from `.env`, which the frontend asks the backend for |
| `backend/app/ports/` | The interfaces a graph receives in its run context, such as the file storage |
| `backend/app/database/` | The pools of database connections, owner transactions, one module per table, the Postgres run history, and the checkpointer |
| `supabase/migrations/` | The SQL files that create and change the tables, applied in the order of their names |
| `backend/app/tools/` | The tools any graph can use, and the tool call caption |
| `backend/app/middleware/` | Steering, the tool call limit, and what happens when a tool fails |
| `backend/app/graphs/article/` | The example graph, its agents and their prompts |
| `frontend/src/lib/connection/` | The WebSocket connection, with reconnection |
| `frontend/src/lib/run_state/` | What the page shows for a run, built from server events |
| `frontend/src/lib/run_history/` | The saved threads and runs, read over the HTTP routes |
| `frontend/src/lib/file_library/` | The saved files, and uploads that show at once and send in the background |
| `frontend/src/lib/sign_in/` | The sign-in of the person, and the access token every request and the connection carry |
| `frontend/src/lib/tools/` | What each tool returns for the frontend |
| `frontend/src/routes/` | The article page and the image page |

`CONTEXT.md` defines the vocabulary. `docs/adr/` records why the transport is WebSocket, why the field parser is our own, and why tool input streams as field events.

One tool call produces these server events, in this order:

```
field-start / field-delta / field-finish   the model writes the tool input
tool-start                                 the tool begins executing
tool-finish  or  tool-error
```

## Add a graph

1. Create `backend/app/graphs/<graph_name>/` with `graph.py`, `state.py`, `nodes.py`, and one folder per agent under `agents/`.
2. Have `graph.py` return a `GraphDefinition`, and pass every agent that has a structured output schema to `create_stream_transformers`. Take a `checkpointer` argument and pass it to `compile`, since the server hands every graph the Postgres checkpointer.
3. Add the graph to `backend/app/graphs/registry.py`.
4. Add a node input file for every node under `backend/scripts/node_inputs/<graph_name>/`, and update it whenever the input of that node changes.

The frontend needs no new plumbing: start a run with `run_state_registry.create_run(graph_name, thread_id, graph_input)` and read `run_state.tasks`. Every run is saved with its graph input and graph output. Read them back with `list_threads(graph_name)` and `list_runs(thread_id)` from `frontend/src/lib/run_history/`, and show the threads with the `ThreadList` component.

A saved run can only show what `build_graph_output` reported, so put in the graph output everything a page needs to show the run again.

## Add a tool

1. Create `backend/app/tools/<tool_name>.py` when any graph can use the tool, or `backend/app/graphs/<graph_name>/tools/<tool_name>.py` when only one graph does.
2. Write a `create_<tool_name>_tool` function that takes whatever the tool reaches outside the server, such as an API client, so a test can pass a fake.
3. Return a tool artifact with `response_format="content_and_artifact"` when the frontend should show what the tool found. The tool artifact must be a dict that can be sent as JSON.
4. Call `set_tool_call_captions` with the captions a tool call picks from. Add a `tool_call_caption: ToolCallCaption | None = None` argument when the model may write a caption of its own, which costs a few output tokens on every call.
5. Give the tool to its agent together with `tool_error_middleware` and `create_tool_call_limit_middlewares`, and pass every tool of the graph to `create_stream_transformers`.
6. Set how often the agent may call each of its tools in `AGENT_MAX_TOOL_CALLS` in `backend/app/config.py`.

`backend/app/tools/search_web.py` and the planner agent show all six steps. On the frontend, the tool calls of a task are in `task.tool_calls`. `RunActivity` lists them with their captions, and its `tool_artifact` snippet shows what a finished tool call returned.

## Change an event

Edit `backend/app/events.py`, then regenerate the frontend types:

```
cd backend
uv run python -m scripts.export_event_schema
cd ../frontend
npm run generate:events
```

## Change a table

Every change to the database is a migration, a SQL file in `supabase/migrations/`.

```
supabase migration new <what_the_migration_does>
supabase migration up
```

The first command creates an empty file to write the SQL in. The second applies every migration the local Postgres has not seen, and is also what to run after pulling someone else's migrations. `supabase db reset` rebuilds the local database from the migration files alone and deletes its data.

A table's columns are also stated by its row model in `backend/app/database/<table_name>.py`. Change both together: the tests in `backend/tests/automated/database/test_table_row.py` fail when they differ.

## Known limits

- LangGraph marks `stream_events(version="v3")` as experimental. Only the three transformers in `streaming/` and `adapters/graph_event_adapter.py` depend on it.
- Steering reaches an agent before its next model call. It does not interrupt a model call that is already generating.
- The tool call limit counts each tool of an agent separately. LangChain's limit across all tools would also count the structured output, which is a tool call under the tool strategy.
- A tool cannot report progress while it executes. LangGraph emits `tool-output-delta` for that, and no server event carries it yet.
- Kept run events live in memory and are lost when the server restarts. A saved run shows its graph output, but its streaming cannot be replayed.
- A run still in progress when the server stops is saved as cancelled. If the server is killed instead, the run is saved as failed the next time it starts.
- Run the backend as one instance. Runs live in its memory, and a starting instance fails every run it finds in progress.
- The lists of threads and of files return the newest `MAX_LISTED_THREADS` and `MAX_LISTED_FILES` and have no paging.
- Only PNG and JPEG images are embedded, since those are the image types the embedding model takes through a Gemini API key. A file of any other type is saved but cannot be compared.
- A similarity is the cosine similarity of two embeddings, and the model gives unrelated images around 70%. Read the order and the gap between results, as `backend/tests/records/261129_similar_image_search/` shows.
- Similar file search compares one embedding with every other embedding of the same user, without a vector index. That is exact and fast for some thousands of files per user.
- An upload is checked by the content type the browser names, not by its bytes. A file link serves the file from the bucket's own address, so an uploaded SVG cannot run scripts on the pages of the app.
- The image page asks the backend for one file link per image, and a link stops working after `FILE_LINK_SECONDS`. An image already on the page stays, and reloading the page asks for new links.
- No graph takes a file id in its graph input yet, so nothing checks such ids before a run starts.
- Checkpoints are deleted only with their thread. LangGraph adds several for every run, and nothing trims them.
- On Windows, start uvicorn with `--reload` or with `--loop asyncio:SelectorEventLoop`. Without either, uvicorn picks an event loop on which psycopg cannot open a database connection, and the server stops with an error that says so.
- With `SIGN_IN=off`, one fixed local user, `LOCAL_USER_ID` in `backend/app/config.py`, owns every row, and anyone who can reach the backend acts as that user.
- An access token works until it expires, about an hour after it was issued, even when the person has signed out in the meantime. The backend checks the token's signature and expiry and does not ask Supabase whether the session still exists.
- The local Supabase stack limits how many sign-in emails it sends per hour (`auth.rate_limit.email_sent` in the Supabase config), so signing in many times in a row stops working for a while.
- A user is never deleted. Deleting one would have to remove their rows, the bytes of their files in the bucket, and their checkpoints.
