# SimpleAgents

A small, reusable template example for building multi-agent systems with LangGraph and a Postgres database. Agents return structured output that streams to the browser field by field, over a WebSocket connection that survives drops. Threads, runs and checkpoints are kept in Postgres, so a thread is still there after the server restarts.

The example graph, `article`, plans an outline with one agent that can search the web, writes every section in parallel with a second agent, and joins the sections in a node that calls no model.

## Install Docker and Supabase

The backend keeps threads, runs, checkpoints and files in Postgres and a file bucket. The [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started) runs both on your machine, inside [Docker Desktop](https://www.docker.com/products/docker-desktop/).

### Windows installation

Docker Desktop runs on WSL 2, so install/update WSL first, then restart Windows after the install. The Supabase CLI installs through [Scoop](https://scoop.sh); you can also download `supabase.exe` from the [CLI releases](https://github.com/supabase/cli/releases) instead.

```
wsl --update
winget install -e --id Docker.DockerDesktop
scoop bucket add supabase https://github.com/supabase/scoop-bucket.git
scoop install supabase
```

### macOS installation

Both install through [Homebrew](https://brew.sh).

```
brew install --cask docker-desktop
brew install supabase/tap/supabase
```

Open Docker Desktop once so it finishes its setup.

Without them the server does not start, but [Test it](#test-it) and [Run one node](#run-one-node) still work.

## Run it

1. Copy `backend/.env.example` to `backend/.env` and put your API keys in it.
2. Stop any other local Supabase with `supabase stop`, run from its own repo.
3. With Docker Desktop running, start Postgres from the repo root with `supabase start`.
4. Start the backend. `uv sync` to update libraries if needed.

	```
	cd backend
	uv sync
	uv run uvicorn app.main:app --reload --port 8000
	```

5. Start the frontend in a second terminal.

	```
	cd frontend
	npm install
	npm run dev
	```

6. Open http://localhost:5173.

Models are chosen in `backend/config.toml`. You can browse the tables at http://127.0.0.1:54323.

## Run on a ChatGPT login

A model named with the `openai_codex` provider runs on your ChatGPT plan and needs no API key.

1. Sign in once.

	```
	cd backend
	uv run python -m scripts.login_chatgpt
	```

2. Name the model in `backend/config.toml`, for example `openai_codex:gpt-6.2-sol`.

The login goes through `_ChatOpenAICodex`, a private and unofficial class of `langchain-openai` that can change in any release, so use it for your own account only. Claude models always need the API key.

## Test it

```
cd backend
uv run pytest
uv run lint-imports
```

The tests call no model and never search the web, and the database tests are skipped when the local Postgres is not running. `backend/tests/AGENTS.md` holds the rules for adding a test.

## Run one node

```
cd backend
uv run python -m scripts.run_node article planner
```

This runs the node without the rest of its graph. It prints each run event, the graph state after the node, and what the node saved through its ports. An agent node calls its real model and its real tools, so it spends tokens and search credits.

The node input is read from `backend/scripts/node_inputs/<graph_name>/<node_name>.json`, or from the file you pass with `--node-input-path`. The ports of the node are fakes, and the node input file gives each port its data under the key `"$ports"`.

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

A `file_path` is relative to the node input file, and a fact is listed as the fact search port returns it. `backend/scripts/node_inputs/interaction/interaction.json` gives the interaction node its facts this way. A node that reads a port the file gives no data for stops with a message that names the port and the file.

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
| `backend/app/graphs/` | The graphs, with the example graph `article`, its agents and their prompts |
| `backend/app/tools/` | The tools any graph can use |
| `backend/app/middleware/` | Steering, the tool call limit, what happens when a tool fails, and what happens when a model refuses |
| `backend/app/ports/` | The interfaces a graph receives in its run context, such as the file storage |
| `backend/app/streaming/` | The field parser and the three transformers that read LangGraph's stream |
| `backend/app/server/` | Everything no graph may import: the connection, the HTTP routes, the runs, the adapters, the run triggers and sign-in |
| `backend/app/database/` | Everything kept in Postgres and the file bucket: the run history, the file library, the checkpointer, and one module per table |
| `backend/config.toml` | Every setting that is the same on every machine, with a table per graph |
| `supabase/migrations/` | The SQL files that create and change the tables, applied in the order of their names |
| `frontend/src/lib/` | The connection, the run state, and what the pages read over the HTTP routes |
| `frontend/src/routes/` | The article page and the image page |

Each module opens with a line that says what it holds.

## Extend it

The steps for a change are kept in the folder the change is made in.

| To | Read |
|---|---|
| Add a graph, or pick its checkpoint policy | [backend/app/graphs/AGENTS.md](backend/app/graphs/AGENTS.md) |
| Add a tool | [backend/app/tools/AGENTS.md](backend/app/tools/AGENTS.md) |
| Add a port | [backend/app/ports/AGENTS.md](backend/app/ports/AGENTS.md) |
| Add a run trigger | [backend/app/server/run_triggers/AGENTS.md](backend/app/server/run_triggers/AGENTS.md) |
| Add or change a table, or keep data that is deleted with its user | [backend/app/database/AGENTS.md](backend/app/database/AGENTS.md) |
| Change a client event or a server event | [backend/app/server/events.py](backend/app/server/events.py) |
| Add a test | [backend/tests/AGENTS.md](backend/tests/AGENTS.md) |

## Read more

- [CONTEXT.md](CONTEXT.md) defines the vocabulary.
- [docs/adr/](docs/adr/) records why each decision was made, such as the WebSocket transport, the field parser of our own, and SQL written by hand.
- [docs/storage-design.md](docs/storage-design.md) holds the whole design of the stored data.
- [docs/known-limits.md](docs/known-limits.md) lists what the template does not do yet.
