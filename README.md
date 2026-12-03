# SimpleAgents

A small, reusable structure for building multi-agent systems with LangGraph. Agents return structured output that streams to the browser field by field, over a WebSocket connection that survives drops. Threads, runs and checkpoints are kept in Postgres, so a thread is still there after the server restarts.

The example graph, `article`, plans an outline with one agent that can search the web, writes every section in parallel with a second agent, and joins the sections in a node that calls no model.

## Install Docker and Supabase

The backend keeps threads, runs, checkpoints and files in Postgres and a file bucket. The [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started) runs both on your machine, inside [Docker Desktop](https://www.docker.com/products/docker-desktop/).

On Windows, in PowerShell. Docker Desktop runs on WSL 2, so update WSL first, then restart Windows after the install. The Supabase CLI installs through [Scoop](https://scoop.sh); you can also download `supabase.exe` from the [CLI releases](https://github.com/supabase/cli/releases) instead.

```
wsl --update
winget install -e --id Docker.DockerDesktop
scoop bucket add supabase https://github.com/supabase/scoop-bucket.git
scoop install supabase
```

On macOS, with [Homebrew](https://brew.sh):

```
brew install --cask docker-desktop
brew install supabase/tap/supabase
```

Open Docker Desktop once so it finishes its setup.

Without them, the server does not start, so you cannot use the app in the browser. You can still run the tests in [Test it](#test-it), which skip the database tests, and run a single node with [Run one node](#run-one-node), which gives the node fake stored data in memory.

## Run it

Put your API keys in `backend/.env` (copy `backend/.env.example`). `GOOGLE_API_KEY` is for the model that embeds saved images. The server starts without it and logs a warning, and images are then saved without an embedding, so the Similar action on the image page finds nothing until a key is set. The planner searches through [Tavily](https://tavily.com), so the server refuses to start without `TAVILY_API_KEY`.

With Docker Desktop running, start Postgres from the repo root. The first start downloads several Docker images.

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

Open http://localhost:5173. Models are chosen in `backend/config.toml`.

## Run on a ChatGPT login

A model named with the `openai_codex` provider runs on your ChatGPT plan and needs no API key. Sign in once:

```
cd backend
uv run python -m scripts.login_chatgpt
```

Then name the model in `backend/config.toml`, for example `openai_codex:gpt-6.2-sol`. Each agent is configured separately, so some can run on the login while others keep an API key model.

The login goes through `_ChatOpenAICodex`, a private class of `langchain-openai` that is experimental and unofficial. It can change in any release, and it is meant for your own account only. Claude models have no such class and always need the API key.

## Test it

```
cd backend
uv run pytest
uv run lint-imports
```

`lint-imports` checks the import contracts in `backend/pyproject.toml`: no graph, tool, middleware, port, streaming, utility or settings module imports `app.server` or `app.database`, `app.database` does not import `app.server`, and no production code imports the fake ports in `app.ports.fakes`.

The tests run whole graphs through a real WebSocket connection against a fake chat model and a fake Tavily client, so they call no model and never search the web.

The tests in `backend/tests/automated/database/` run against the local Postgres and are skipped when it is not running. They always use the address of `supabase start`, never `DATABASE_URL`, so they cannot write to a hosted database.

## Run one node

```
cd backend
uv run python -m scripts.run_node article planner
```

This runs the node without the rest of its graph. It prints each run event as it arrives, as the JSON text the frontend would receive, and then the graph state after the node. The node input is read from `backend/scripts/node_inputs/<graph_name>/<node_name>.json`, or from the file you pass with `--node-input-path`. An agent node calls its real model and its real tools, so it needs their API keys or the ChatGPT login of that model, and it spends tokens and search credits.

The ports of the node are fakes, so the node reads the same data on every run and needs no database. A node input file gives each port its data under the key `"$ports"`, which the script removes before validating the node input. For file storage, list the files the node starts with, each read from a path relative to the node input file:

```json
{
	"note_text": "Rain at night",
	"$ports": {
		"file_storage": {
			"files": [{"file_id": "01936f4e-0000-7000-8000-000000000001", "content_type": "image/png", "file_path": "files/rain.png"}]
		}
	}
}
```

After the state, the script prints what the node saved through its ports, such as the id, content type and size of every file. A node that reads a port its node input file gives no data for stops with a message that names the port and the file.

## Change a setting

Every setting that is the same on every machine is in `backend/config.toml`, and `backend/.env` keeps the API keys and addresses. Each graph has a table, `[graphs.<graph_name>]`, where an agent can override `default_model` and `default_max_tool_calls`.

The server loads the file once when it starts, and refuses to start on a setting that is missing, unknown or of the wrong type, naming it. `scripts.run_node` and `scripts.embed_files` load the same file, or the one `--settings-path` names.

A graph never opens the file. Its `build_<graph_name>_graph_definition` receives the settings, and passes each tool and middleware the values it needs.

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
| `backend/app/streaming/field_parser.py` | The single-pass parser that turns streamed JSON into field events |
| `backend/app/streaming/` | The three transformers that read LangGraph's stream |
| `backend/config.toml` | Every setting that is the same on every machine, with a table per graph |
| `backend/app/settings.py` | The settings model, and the function that loads and checks a settings file |
| `backend/app/server/` | Everything no graph may import: the connection endpoint and the HTTP routes for saved threads, runs and files |
| `backend/app/server/open_server_dependencies.py` | What the server opens when it starts: the database, the file bucket, the checkpointer, and every graph |
| `backend/app/server/events.py` | Every client event and server event, with the rules for adding one |
| `backend/app/server/runs/` | The run, which executes a graph once, and the run registry, which holds the runs in progress |
| `backend/app/server/adapters/` | Client events to validated graph input, graph events to server events |
| `backend/app/server/adapters/graphs/` | The graph adapters, which load stored data into the graph input before a run, build its run context, and save rows from its graph output after it |
| `backend/app/server/run_triggers/` | The run triggers, which let the server start a run of their graph by itself after a run of another graph ends or when its timer ticks, and the one checker that serves them all |
| `backend/app/ports/` | The interfaces a graph receives in its run context, such as the file storage |
| `backend/app/database/` | The pools of database connections, owner transactions, the checkpointer, and the `postgres_` modules that keep the run history and the file library in Postgres |
| `backend/app/database/tables/` | One module per table, with its row model and its queries |
| `backend/app/database/run_history.py` | What is saved about threads and runs, and the interface the server saves through |
| `backend/app/database/file_library.py` | What is saved about files, and the interface the server reaches them through |
| `backend/app/database/user_deleter.py` | The interface that deletes a user with everything the backend keeps for them, which `postgres_user_deleter.py` implements |
| `backend/app/database/file_bucket.py` | The S3 bucket that holds the bytes of files, and the file links it signs |
| `backend/app/database/file_embedder.py` | The model that turns a file into an embedding, which similar file search compares |
| `backend/app/server/sign_in/authenticator.py` | The interface that names the user a request acts for, and the one for a backend without sign-in |
| `backend/app/server/sign_in/postgres_authenticator.py` | The authenticator for a backend with sign-in, which creates the `users` row of each new user |
| `backend/app/server/sign_in/token_verifier.py` | The check of an access token against the public keys of Supabase Auth |
| `backend/app/server/sign_in/sign_in_settings.py` | The sign-in settings read from `.env`, which the frontend asks the backend for |
| `supabase/migrations/` | The SQL files that create and change the tables, applied in the order of their names |
| `backend/app/tools/` | The tools any graph can use, and the tool call caption |
| `backend/app/middleware/` | Steering, the tool call limit, what happens when a tool fails, and what happens when a model refuses |
| `backend/app/graphs/article/` | The example graph, its agents and their prompts |
| `frontend/src/lib/connection/` | The WebSocket connection, with reconnection |
| `frontend/src/lib/run_state/` | What the page shows for a run, built from server events |
| `frontend/src/lib/run_history/` | The saved threads and runs, read over the HTTP routes |
| `frontend/src/lib/users/` | The deletion of the user the backend acts for |
| `frontend/src/lib/file_library/` | The saved files, and uploads that show at once and send in the background |
| `frontend/src/lib/sign_in/` | The sign-in of the person, and the access token every request and the connection carry |
| `frontend/src/lib/tools/` | What each tool returns for the frontend |
| `frontend/src/routes/` | The article page and the image page |

`CONTEXT.md` defines the vocabulary. `docs/adr/` records why the transport is WebSocket, why the field parser is our own, why tool input streams as field events, why the backend talks to plain Postgres with Supabase behind it, why SQL is written by hand, and why Postgres decides which rows a user sees. `docs/storage-design.md` holds the whole design of the stored data.

One tool call produces these server events, in this order:

```
field-start / field-delta / field-finish   the model writes the tool input
tool-start                                 the tool begins executing
tool-finish  or  tool-error
```

## Add a graph

1. Create `backend/app/graphs/<graph_name>/` with `graph.py`, `state.py`, `nodes.py`, and one folder per agent under `agents/`.
2. Have `graph.py` return a `GraphDefinition`, and pass every agent that has a structured output schema to `create_stream_transformers`. Take the settings and a `checkpointer`, read the model and the tool call limit of each agent with `settings.read_agent_settings`, and pass the checkpointer to `compile`. The server hands every graph the Postgres checkpointer, or None when the checkpoints of the graph are off.
3. Add the graph to `backend/app/graphs/registry.py`, and give it a table `[graphs.<graph_name>]` in `backend/config.toml` with its `checkpoints` setting, described below.
4. Add a node input file for every node under `backend/scripts/node_inputs/<graph_name>/`, and update it whenever the input of that node changes.
5. If the graph needs stored data around its runs, create `backend/app/server/adapters/graphs/<graph_name>.py` with a subclass of `GraphAdapter`, and add it to `GRAPH_ADAPTERS` in `backend/app/server/adapters/graphs/registry.py`. Override only what the graph needs. `adapt_graph_input` loads what the graph reads before the run and can refuse the run with `RunRefusedError`, `build_run_context` gives the run its ports, and `adapt_graph_output` saves the rows the app keeps and returns the graph output. `adapt_graph_output` is also called for a cancelled or failed run, with the partial output of the run: what every task streamed before the run ended. The adapter reaches stored data through an interface in `ServerDependencies`, which `backend/app/database/AGENTS.md` describes. A graph without this file gets `GraphAdapter` itself, as the article graph does. `backend/tests/automated/diary_graph_adapter.py` overrides all three.

A graph reaches stored data only through its graph input, its graph output, or a port, which "Add a port" below describes. The run history saves the graph input the frontend sent, never the adapted one, and the graph output that `adapt_graph_output` returned.

A graph that starts by itself, with no client event asking for it, also gets a run trigger, which "Add a run trigger" below describes.

The frontend needs no new plumbing: start a run with `run_state_registry.create_run(graph_name, thread_id, graph_input)` and read `run_state.tasks`. Every run is saved with its graph input and graph output. Read them back with `list_threads(graph_name)` and `list_runs(thread_id)` from `frontend/src/lib/run_history/`, and show the threads with the `ThreadList` component.

A saved run can only show what `build_graph_output` reported, so put in the graph output everything a page needs to show the run again.

The `checkpoints` setting of a graph says what happens to the checkpoints of a thread, and `default_checkpoints` holds the value of every graph that names none. The server applies it when a run ends, however the run ended.

| `checkpoints` | What stays after a run | When LangGraph saves a checkpoint |
|---|---|---|
| `"off"` | Nothing. The graph is compiled without a checkpointer, so every run starts from its graph input alone. | Never |
| `"delete"` | Nothing. The checkpoints of the thread are removed when the run ends. | When the run ends |
| `"keep_latest"` | The latest state of the thread, which the next run on the thread continues from. | When the run ends |
| `"keep_all"` | Every checkpoint, until the thread is deleted. | After every step |

Pick `"keep_latest"` for a graph whose next run reads what the last one left in the state, and `"off"` for one that gets everything it needs in its graph input. `docs/adr/0007-checkpoint-policy.md` records what each value leaves in Postgres and why.

## Add a tool

1. Create `backend/app/tools/<tool_name>.py` when any graph can use the tool, or `backend/app/graphs/<graph_name>/tools/<tool_name>.py` when only one graph does.
2. Write a `create_<tool_name>_tool` function that takes its settings and whatever the tool reaches outside the server, such as an API client, so a test can pass a fake. Settings of the tool go in a `[tools.<tool_name>]` table of `backend/config.toml` and a section model in `backend/app/settings.py`, as `SearchWebSettings` shows.
3. Return a tool artifact with `response_format="content_and_artifact"` when the frontend should show what the tool found. The tool artifact must be a dict that can be sent as JSON.
4. Call `set_tool_call_captions` with the captions a tool call picks from. Add a `tool_call_caption: ToolCallCaption | None = None` argument when the model may write a caption of its own, which costs a few output tokens on every call.
5. Give the tool to its agent together with `tool_error_middleware` and `create_tool_call_limit_middlewares`, and pass every tool of the graph to `create_stream_transformers`.
6. Set how often the agent may call each of its tools with `max_tool_calls` in its table of `backend/config.toml`, or let it take `default_max_tool_calls`.

`backend/app/tools/search_web.py` and the planner agent show all six steps. On the frontend, the tool calls of a task are in `task.tool_calls`. `RunActivity` lists them with their captions, and its `tool_artifact` snippet shows what a finished tool call returned.

## Change an event

Edit `backend/app/server/events.py`, then regenerate the frontend types:

```
cd backend
uv run python -m scripts.export_event_schema
cd ../frontend
npm run generate:events
```

## Add a table

Every change to the database is a migration, a SQL file in `supabase/migrations/`. `backend/app/database/AGENTS.md` holds the rules a table follows.

1. Pick the table kind, which says who reads and who writes a row. An owned table is read and written by the owner of each row. A shared table is written by the owner and also read by the users the owner named. A public table is read by every user and written only by the backend.
2. Create the migration with `supabase migration new <what_the_migration_does>`. Write an owned table in it as a copy of `threads` in the `core_tables` migration: the four standard columns, the index on `owner_id`, the `set_updated_at` database trigger, row level security, the owner policy, and the grant to `row_owner`. A shared table adds a `<table>_shares` table and one more policy, and a public table leaves out `owner_id` and grants `row_owner` only `select`. "Table kinds" in `backend/app/database/AGENTS.md` holds the SQL of each.
3. Apply it with `supabase migration up`.
4. Create `backend/app/database/tables/<table_name>.py` with a row model that has one field per column and extends the base row model of the table kind, and the query functions the table needs. `files.py` shows both for an owned table. A `<table>_shares` table gets a module and a row model of its own.
5. Run `uv run pytest`. The tests in `backend/tests/automated/database/test_table_row.py` fail while the row model and the columns differ, while the row model extends the base of no table kind, and while the table lacks row level security or a policy of its table kind.

To change a table, add a new migration and change the row model with it. `supabase migration up` is also what to run after pulling someone else's migrations. `supabase db reset` rebuilds the local database from the migration files alone and deletes its data.

## Add a port

A port is an interface a graph receives in its run context. It serves the two things a graph cannot get from its graph input: a read that depends on what happens during the run, and saving a file. `FileStorage` is the one port so far, and a new port follows the same steps.

1. Declare the interface in `backend/app/ports/<port_name>.py` as a `Protocol` marked `@runtime_checkable`. LangChain checks the type of every field of the run context when a tool takes it, and that check fails for a `Protocol` without the mark.
2. Give its methods no owner argument, since a port acts for the owner of one run. Let them only read. Every write except saving a file happens after the run, from the graph output, because a run can fail halfway or repeat a node after it resumes from a checkpoint.
3. Implement the port for one owner. `RunFileStorage` in `backend/app/database/file_library.py` does it for file storage, by calling the file library as the owner of the run it was created for. A port that searches a table gets a class named after what backs it, such as `PostgresImageSearch` in `backend/app/database/postgres_image_search.py`.
4. Add a field for the port to `RunContext` in `backend/app/graphs/run_context.py`. Create the port in `build_run_context`: in `GraphAdapter` in `backend/app/server/adapters/graphs/graph_adapter.py` when every graph gets it, or in the graph adapter of the graph that needs it. A port may act for another owner than the owner of the run, once `adapt_graph_input` has checked that this owner shared the data.
5. Use the port in a node through `runtime.context.<port_name>`. For an agent, write a tool that takes `runtime: ToolRuntime[RunContext]` and reads the port from `runtime.context` when it is called, and have the node of that agent pass `context=runtime.context` to it.
6. Test the graph on a fake of the port. `backend/tests/automated/file_note_graph.py` holds a node and a tool that each save a file, and `test_file_library.py` runs both on `FakeFileLibrary`.
7. Write a fake of the port in `backend/app/ports/fakes/<port_name>.py` that keeps its data in memory, with `load_port`, which builds it from its entry under `"$ports"` in a node input file, and `describe_saved_data`. Add it to `FAKE_PORTS` in `backend/app/ports/fakes/registry.py`, so `scripts.run_node` can give the port to a node. `FakeFileStorage` shows both methods.

A run that works on a row of a shared table follows the same steps. `adapt_graph_input` of the app checks that the row the graph input names is shared with the owner of the run, and refuses the run with `RunRefusedError` when it is not. The run then reads the shared rows through a port that `build_run_context` made.

## Add a run trigger

A run trigger lets the server start a run of a graph by itself, when no client event asks for one. A chat app, for example, extracts facts in the background once enough new messages have arrived or the oldest has waited long enough, and consolidates them while the person is away.

1. Create `backend/app/server/run_triggers/<graph_name>.py` with a subclass of `RunTrigger`, and add it to `RUN_TRIGGERS` in `backend/app/server/run_triggers/registry.py`. Set `graph_name` to the graph it starts, and `checked_after_graph_name` to the graph whose runs can make a run due, which may be the same graph.
2. Write `is_run_due`, which answers whether a run is due for one owner. The server calls it after every run of `checked_after_graph_name` ends, in any status, since a cancelled or failed run may still have saved data.
3. Write `list_due_owner_ids`, which lists every owner for whom a run is due. The server calls it each time its timer ticks, every `run_trigger_timer_interval_seconds` in `backend/config.toml`, which catches a condition that becomes true while no run is ending, such as "the oldest message has waited ten minutes". The query belongs to no owner, so its interface reads it in a backend transaction, which `backend/app/database/AGENTS.md` allows for this use.
4. Answer both from stored data alone, reached through an interface in `ServerDependencies`, as a graph adapter does. The timer lives in memory, so after a restart only stored data says what is due, and the first tick picks it up.
5. Give the graph a graph adapter whose `adapt_graph_input` loads what the run needs, since a triggered run starts from an empty graph input. The `graph_input_schema` of the graph must accept an empty graph input.
6. Test the run trigger on fakes. `backend/tests/automated/test_run_triggers.py` runs `DiaryReviewRunTrigger`, which starts a review of the diary of an owner once they have written enough entries.

A triggered run is an ordinary run. The run registry starts it, the run history saves it, its graph adapter adapts its graph input and graph output, and it counts toward `max_runs_in_progress`. It continues the thread of its graph that the owner used last, which the first triggered run creates, and the server cancels and saves it like any other run when it stops.

A run trigger has at most one run in progress per owner. A run that falls due while one is in progress starts at the next check: after the next run of `checked_after_graph_name` ends, or at the next tick. A run the run registry refuses, such as one past `max_runs_in_progress`, is logged and started at the next check too.

The server refuses to start when a run trigger names a graph it cannot run, when two run triggers start the same graph, or when the graph it starts refuses an empty graph input.

## Delete a user

`DELETE /users/me` deletes the user of the request with everything the backend keeps for them, and `delete_user` in `frontend/src/lib/users/` calls it. No route deletes another user. The route cancels the runs of the user, waits for each to save how it ended, and starts none of theirs until the deletion ends. `PostgresUserDeleter` then deletes, in this order:

1. The checkpoints of every thread of the user, found through the threads rows, since the checkpoint tables have no owner column.
2. The `users` row, which deletes every row the user owns through its `owner_id` foreign key.
3. The bytes under the `<owner_id>/` prefix in the file bucket, once no row refers to them.

Last, the authenticator forgets the user, so a user who signs in again starts empty with a new `users` row. With `SIGN_IN=off` the `users` row of the local user is created again in the transaction that deletes it, so the server keeps working.

A failure before step 2 leaves the `users` row, and one after it leaves only bytes under the prefix. Calling the route again finishes the deletion either way. Nothing ever leaves a row whose bytes are gone.

What an app keeps for a user goes with them in two ways:

- A table of the app follows "Add a table", whose `owner_id` foreign key deletes its rows with the `users` row. A share that names the user goes the same way, through its `shared_with_user_id` foreign key, and the rows of a public table stay. Files go through the file library, which keeps their bytes under the prefix of the owner.
- Data the app keeps anywhere else is named by a key that starts with the owner id, so it can be found once the rows are gone. Subclass `PostgresUserDeleter`, override `delete_outside_tables` to call `super()` and then delete that data, and create the subclass in `backend/app/server/open_server_dependencies.py`. `test_postgres_user_deleter.py` shows that every row is gone when `delete_outside_tables` is called.

## Known limits

- LangGraph marks `stream_events(version="v3")` as experimental. Only the three transformers in `streaming/` and `server/adapters/graph_event_adapter.py` depend on it.
- Steering reaches an agent before its next model call. It does not interrupt a model call that is already generating.
- The tool call limit counts each tool of an agent separately. LangChain's limit across all tools would also count the structured output, which is a tool call under the tool strategy.
- A tool cannot report progress while it executes. LangGraph emits `tool-output-delta` for that, and no server event carries it yet.
- A model refusal fails the run once its model call has ended, so the text and fields the model streamed before it stay on the page next to the run error. When the refusal cuts a structured output short, the run error names a `FieldParserError` and not the model refusal, since the field parser fails the run first.
- LangChain's `ModelRefusalMiddleware` misses a model refusal in this server, since the message `astream_events(version="v3")` assembles from a streamed model call keeps the finish reason and drops the refusal block, as of langchain-core 1.8.5. `StreamedModelRefusalMiddleware` in `backend/app/middleware/model_refusal.py` reads the finish reason too, and its run error does not carry the refusal text of the provider.
- Kept run events live in memory and are lost when the server restarts, and `finished_run_retention_seconds` in `backend/config.toml` after the run has finished. A saved run shows its graph output, but its streaming cannot be replayed. A cancelled or failed run keeps only what its graph adapter built from the partial output of the run, so a graph without a graph adapter of its own keeps nothing of such a run.
- A run still in progress when the server stops is saved as cancelled. If the server is killed instead, the run is saved as failed the next time it starts.
- Run the backend as one instance. Runs live in its memory, and a starting instance fails every run it finds in progress.
- The timer of the run triggers lives in memory and nothing is queued, so a run that fell due while the server was stopped starts at the first tick after it starts again, `run_trigger_timer_interval_seconds` later. A run trigger can only see a condition that stored data records.
- A triggered run continues the thread of its graph that the owner used last. When the frontend also starts runs of that graph, that can be a thread the frontend started.
- The lists of threads and of files return the newest `MAX_LISTED_THREADS` and `MAX_LISTED_FILES` and have no paging.
- Only PNG and JPEG images are embedded, since those are the image types the embedding model takes through a Gemini API key. A file of any other type is saved but cannot be compared.
- A similarity is the cosine similarity of two embeddings, and the model gives unrelated images around 70%. Read the order and the gap between results, as `backend/tests/records/261129_similar_image_search/` shows.
- Similar file search compares one embedding with every other embedding of the same user, without a vector index. That is exact and fast for some thousands of files per user.
- An upload is checked by the content type the browser names, not by its bytes. A file link serves the file from the bucket's own address, so an uploaded SVG cannot run scripts on the pages of the app.
- The image page asks the backend for one file link per image, and a link stops working after `FILE_LINK_SECONDS`. An image already on the page stays, and reloading the page asks for new links.
- No graph takes a file id in its graph input yet, so nothing checks such ids before a run starts.
- A file always has an owner, so a public table cannot name a file. The bytes of a file are kept under `<owner_id>/<file_id>`, and a file without an owner has no file key yet.
- A graph with `checkpoints = "keep_all"` keeps every checkpoint until its thread is deleted. LangGraph adds about 6 for every run of a node that calls an agent, each holding a copy of the state.
- Under `"delete"` and `"keep_latest"` LangGraph saves a checkpoint only when a run ends. A server that is killed during a run leaves its thread at the state the run before it ended with.
- `"keep_latest"` cannot prune a thread whose state uses a LangGraph `DeltaChannel`. The prune fails and is logged, and the thread keeps one more checkpoint after every run. `create_agent` uses none.
- `PostgresCheckpointer` in `backend/app/database/checkpointer.py` deletes the checkpoints of the agent calls LangGraph's own prune keeps, with SQL on the tables LangGraph owns. Run `backend/tests/automated/database/test_checkpointer.py` after every upgrade of `langgraph-checkpoint-postgres`.
- On Windows, start uvicorn with `--reload` or with `--loop asyncio:SelectorEventLoop`. Without either, uvicorn picks an event loop on which psycopg cannot open a database connection, and the server stops with an error that says so.
- With `SIGN_IN=off`, one fixed local user, `LOCAL_USER_ID` in `backend/app/server/sign_in/authenticator.py`, owns every row, and anyone who can reach the backend acts as that user.
- An access token works until it expires, about an hour after it was issued, even when the person has signed out in the meantime. The backend checks the token's signature and expiry and does not ask Supabase whether the session still exists.
- The local Supabase stack limits how many sign-in emails it sends per hour (`auth.rate_limit.email_sent` in the Supabase config), so signing in many times in a row stops working for a while.
- Deleting a user keeps their account in Supabase Auth, since deleting it needs Supabase's admin API and a secret key, and the backend holds no shared secret (`docs/adr/0004-plain-postgres-behind-interfaces.md`). The person can sign in again with the same email and starts empty.
- A file upload that is still sending its bytes while its user is deleted can leave bytes under the prefix of that user. Deleting the user again removes them.
