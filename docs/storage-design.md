# Storage design

This is the design agreed on 29 November 2026 for how SimpleAgents keeps data: a Postgres database, file storage, embeddings and sign-in. It is built in six steps. Steps 1 and 2 are done, and the section on build order says what each later step must deliver.

The goal is a baseline that any app built from this repo can extend by following a few rules, whether the app is a wiki, a tool with signed-in users, or something that stores images.

## Foundation

- Postgres runs in every environment. Locally it runs through Docker and `supabase start`, which is the same Postgres, sign-in service and file buckets a hosted Supabase project has.
- Only the backend reads and writes the database. It uses the psycopg 3 driver and SQL written by hand.
- The backend depends on plain Postgres, an S3 bucket and a signed token. Supabase provides all three, but no backend code imports the Supabase library. The frontend uses the Supabase library for sign-in only.
- A value that differs between machines, such as `DATABASE_URL`, comes from `.env`. Every other setting is a constant in `backend/app/config.py`.
- The backend connects to Postgres directly, never through Supabase's pooler in transaction mode. That mode has no prepared statements, which LangGraph's checkpointer uses.

## Tables

- The core tables are `users`, `threads`, `runs`, `files` and `file_embeddings`. An app adds typed tables of its own, named after the app, such as `postcard_ideas`. There is no generic table that holds JSON for any app.
- Every table has `id`, `owner_id`, `created_at` and `updated_at`. The `users` table is the one exception: its `id` is the owner.
- An `id` is a UUID. The backend generates version 7 UUIDs with `create_row_id()`, which sort by creation time. The frontend generates the ids of threads, runs and uploaded files itself, so the page can show them before the backend answers.
- Table names are plural snake case. A column that points at another table is `<singular>_id`. An embeddings table is `<singular>_embeddings`.
- A column that points at another owned table uses a foreign key on `(id, owner_id)`, so a row cannot point at a row of another owner.
- Rows are really deleted, and the rows that depend on them go with them. An app that needs to keep deleted rows adds that itself.
- Every schema change is a SQL file in `supabase/migrations/`, created and applied with the Supabase CLI.
- Each table has one module in `backend/app/database/` that holds its row model and its queries. A test compares every row model to the columns of its table, so the two cannot drift apart unnoticed.

## Ownership

Postgres enforces ownership, so a query that forgets to filter by owner still returns only the owner's rows.

- Every table enables row level security and has a policy that compares `owner_id` to `current_owner_id()`.
- `Database.open_owner_transaction(owner_id)` switches to the `row_owner` role and names the owner, both for that transaction only. The policies bind that role.
- `Database.open_backend_transaction()` acts for no owner and reads every row. It is for work that belongs to the backend itself, such as creating a user.
- The policies read the owner from a Postgres function of our own. They do not use Supabase's `auth.uid()`, so they also work on a Postgres that is not Supabase.

## Graphs and data

- Nothing under `backend/app/graphs/` or `backend/app/tools/` imports `backend/app/database/`.
- By default a graph gets its data in graph input. One file per graph under `backend/app/adapters/` holds the function that loads graph input from the database before a run and the function that saves graph output after it. Those files have a registry of their own.
- A graph uses a port only for a read that depends on what happens during the run, such as a search. A port is an interface in `backend/app/ports/`. Its Postgres implementation lives in `backend/app/database/` and is named after what backs it, such as `PostgresImageSearch`, with a fake such as `FakeImageSearch` for tests.
- Ports only read. File storage is the exception and only adds files. Every other write happens after the run, from graph output. A run can fail halfway or repeat a node after resuming from a checkpoint, and a write made during the run would then be left behind or happen twice.
- Ports reach a graph through `RunContext`. The backend builds them for the owner of a run when the run starts, so graphs stay built once.
- A test or `scripts.run_node` passes graph input from a file and a fake port. No code asks whether it is running in a test.

## Threads and runs

- The frontend generates `thread_id` and `run_id`. The backend records a thread with its owner on first use and refuses a `thread_id` that another user owns.
- A run row is written when the run starts and updated when it ends. A run row left `in_progress` by a restart is marked `failed` when the backend starts.
- LangGraph's Postgres checkpointer keeps the checkpoints. It creates and updates its own tables when the backend starts, in the `langgraph` schema, apart from ours.
- The `Database` class holds two pools on the same address. LangGraph has no setting for a schema, so its pool points every database connection at `langgraph` when the connection opens. Supabase's Data API exposes the `public` schema, which is why the checkpoints must not live there.
- The checkpoint tables have no owner column, so every read or write of a checkpoint first checks who owns the thread.
- Deleting a thread deletes its runs and its checkpoints.
- The api layer saves through `RunHistory` in `backend/app/run_history.py`. `PostgresRunHistory` implements it, and `FakeRunHistory` keeps the same rules in memory for the tests that run without Postgres. It is not a port: ports are what a graph receives, and they only read.
- A run is saved before its `run-start` event is sent, and its end is saved before `run-finish` or `run-error`. The frontend can therefore read the saved run as soon as it sees either event.
- A thread belongs to one graph. A run of another graph on it is refused.
- A thread cannot be deleted while one of its runs is in progress.
- Run events stay in memory. The database keeps the run row with its status and graph output, so an old run can show its output but cannot replay its streaming.
- The frontend reads stored data, such as the list of threads, over HTTP routes. The connection stays for runs. `FRONTEND_ORIGINS` in `config.py` names the origins those routes accept.
- Run ids and thread ids are UUIDs in every event model, so the backend refuses any other text when it validates a client event.
- `read_owner_id` in `backend/app/api/routes.py` names the user a request acts for. It returns the local user until step 5 replaces it with the signed-in user.

## Files and embeddings

- A file is any stored bytes with a content type: an image, an SVG, a video, a PDF. Text that an app reads or edits, such as a code snippet, lives in a column of a typed table.
- The bytes live in an S3 bucket and each file has a row in `files`. One S3 implementation of file storage serves both the local bucket of `supabase start` and a hosted one. Tests use an in-memory fake.
- Graph state, events and tables carry file ids, never bytes, paths or links. The frontend exchanges a file id for a signed link through a backend route that checks the owner. A signed link is a web address for one file that expires after a few minutes, and an `<img>` tag can load it without a sign-in token.
- The frontend uploads through a backend route, with a maximum size in `config.py`. It generates the file id, shows the image at once from the browser's own copy, and uploads in the background.
- Three rules keep a saved record from naming a file that never arrived. Every column that holds a file id points at an existing `files` row. The backend checks the file ids in graph input before a run starts. The frontend does not send a message or start a run until its uploads have finished.
- A failed upload is retried once by the frontend when the connection dropped or the server failed, and not at all when the backend refused the file for its size or type. After that the image shows an overlay with the backend's reason and a retry button. A retry reuses the same file id, and the backend treats a repeat as already saved.
- A file belongs to its user and outlives the thread that created it. The row notes which run made it.
- `file_embeddings` holds one embedding per embedded file, in its own table beside `files`. A wiki app would add `wiki_page_embeddings` beside `wiki_pages` in the same way.
- Images are embedded automatically in the background after they are saved. A setting lists which content types are embedded, and images are the default. A failed embedding leaves the file saved but not yet searchable, and a script embeds every file that still has none.
- Embeddings come from Google's `gemini-embedding-2`, called through the `google-genai` library with a Gemini API key, at 768 numbers per embedding in a pgvector `vector` column. The model places text and images in one vector space.
- The purpose is a per-user store for finding images similar to one the user saved or created.

## Sign-in

- A setting switches sign-in off. One fixed local user, `LOCAL_USER_ID`, then owns every row.
- The methods are a magic link and Google, with no passwords. Google switches on once an app sets its own credentials.
- The backend checks each token against Supabase's public keys and holds no shared secret.
- A browser WebSocket cannot carry a token header. The frontend sends a `connection-authenticate` client event first, and again whenever the token is renewed. The backend refuses every other client event until then. HTTP routes use the standard `Authorization` header.
- The backend creates a row in our own `users` table, with the id of the Supabase user, the first time a valid token arrives.

## Build order

Each step is working and committed before the next one starts.

1. Done. The local Supabase project, `DATABASE_URL`, the `Database` class with its pool and two kinds of transaction, the `ownership` and `core_tables` migrations (`users`, `threads`, `runs`), the row models, the local user created at startup, and the database tests.
2. Done. The `checkpoint_schema` migration, the Postgres checkpointer, `RunHistory` with its Postgres and fake implementations, runs saved from start to finish, the `/threads` routes, and the article page listing, reopening and deleting past articles.
3. File storage with its `files` migration, upload and fetch, and a small image page.
4. The `file_embeddings` migration, background embedding, and similar image search.
5. Sign-in.
6. The rules and records: `backend/app/database/AGENTS.md`, "Add a table" and "Add a port" in the README, the data access rule in the add-graph skill, the new terms in `CONTEXT.md` (User, Owner, Port, File, File storage, Embedding, Migration, Database connection), and three records in `docs/adr/` for plain Postgres behind ports, SQL written by hand, and ownership enforced by Postgres.

The finished work is shown on the article graph plus the image page. The postcard graph and a `Dockerfile` for the backend follow as separate work.

## Notes for the steps ahead

- `create_app` takes a `server_dependencies_opener`. `open_server_dependencies` in `main.py` opens Postgres for the real server, and `create_client` in the tests yields fakes. Steps 3 to 5 add file storage and sign-in to `ServerDependencies` the same way.
- The database tests in `test_main.py` start the whole server on the local Postgres with fake models. They fail every run in progress in that database when they start, as any starting server does.
- "Connection" already means the link between a browser tab and the backend. Code always says "database connection" for a psycopg connection, never "connection" alone.
- psycopg cannot run on the Windows `ProactorEventLoop`. Uvicorn must be started with `--reload` or `--loop asyncio:SelectorEventLoop` on Windows, and the database tests choose a selector loop in their `conftest.py`.
- A hosted backend must run as one instance, because runs and their run events live in its memory.

## Left for later

- How `scripts.run_node` supplies ports to a node that needs them. No graph uses a port yet.
- Removing old checkpoints, which grow with every node of every run.

## Facts checked on 29 November 2026

- Supabase provisions Postgres 17, which has no built-in `uuidv7()`. Python 3.14 has `uuid.uuid7()`, which is why the backend now requires Python 3.14.
- Supabase ships pgvector 0.8.2. Its indexes take up to 2,000 numbers per embedding in a `vector` column and 4,000 in a `halfvec` column.
- `langgraph-checkpoint-postgres` 3.2.1 accepts a psycopg 3 pool whose database connections use `autocommit=True` and `row_factory=dict_row`. The `Database` class already opens its pool that way.
- LangChain's `GoogleGenerativeAIEmbeddings` embeds text only, so image embedding calls the `google-genai` library directly.
- Supabase Storage has an S3 endpoint, at `http://127.0.0.1:54321/storage/v1/s3` locally, and it supports signed links.
- Supabase signs tokens with asymmetric keys by default and publishes the public keys at `/auth/v1/.well-known/jwks.json`.
