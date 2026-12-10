# Storage design

This is the design agreed on 29 November 2026 for how SimpleAgents keeps data: a Postgres database, file storage, embeddings and sign-in. It was built in six steps, which are all done. The rules that came out of it now live where they are used: `backend/app/database/AGENTS.md`, `backend/app/ports/AGENTS.md`, the add-graph skill, and three records in `docs/adr/`. This file keeps the whole design in one place, with the reasons.

The goal is a baseline that any app built from this repo can extend by following a few rules, whether the app is a wiki, a tool with signed-in users, or something that stores images.

## Foundation

- Postgres runs in every environment. Locally it runs through Docker and `supabase start`, which is the same Postgres, sign-in service and file buckets a hosted Supabase project has.
- Only the backend reads and writes the database. It uses the psycopg 3 driver and SQL written by hand.
- The backend depends on plain Postgres, an S3 bucket and a signed token. Supabase provides all three, but no backend code imports the Supabase library. The frontend uses the Supabase library for sign-in only.
- A value that differs between machines, such as `DATABASE_URL`, comes from `.env`. Every other setting is in `backend/config.toml`.
- The backend connects to Postgres directly, never through Supabase's pooler in transaction mode. That mode has no prepared statements, which LangGraph's checkpointer uses.

## Tables

- The core tables are `users`, `threads`, `runs`, `files` and `file_embeddings`. An app adds typed tables of its own, named after the app, such as `postcard_ideas`. There is no generic table that holds JSON for any app.
- Every table has `id`, `owner_id`, `created_at` and `updated_at`. The `users` table is one exception, since its `id` is the owner. A public table, which every user reads and only the backend writes, is the other. It was added later, together with the shared table, and `backend/app/database/AGENTS.md` describes the three table kinds.
- An `id` is a UUID. The backend generates version 7 UUIDs with `create_row_id()`, which sort by creation time. The frontend generates the ids of threads, runs and uploaded files itself, so the page can show them before the backend answers.
- Table names are plural snake case. A column that points at another table is `<singular>_id`. An embeddings table is `<singular>_embeddings`.
- A column that points at another owned table uses a foreign key on `(id, owner_id)`, so a row cannot point at a row of another owner.
- Rows are really deleted, and the rows that depend on them go with them. An app that needs to keep deleted rows adds that itself.
- Every schema change is a SQL file in `supabase/migrations/`, created and applied with the Supabase CLI.
- Each table has one module in `backend/app/database/tables/` that holds its row model and its queries. A test compares every row model to the columns of its table, so the two cannot drift apart unnoticed.

## Ownership

Postgres enforces ownership, so a query that forgets to filter by owner still returns only the owner's rows.

- Every table enables row level security and has the policies of its table kind. An owned table has one, which compares `owner_id` to `current_owner_id()`.
- `Database.open_owner_transaction(owner_id)` switches to the `row_owner` role and names the owner, both for that transaction only. The policies bind that role.
- `Database.open_backend_transaction()` acts for no owner and reads every row. It is for work that belongs to the backend itself, such as creating a user.
- The policies read the owner from a Postgres function of our own. They do not use Supabase's `auth.uid()`, so they also work on a Postgres that is not Supabase.

## Graphs and data

- Nothing under `backend/app/graphs/` or `backend/app/tools/` imports `backend/app/database/`.
- By default a graph gets its data in graph input. The graph adapter of a graph, in `backend/app/server/adapters/graphs/<graph_name>.py`, loads that data before a run in `adapt_graph_input` and saves rows from the graph output after it in `adapt_graph_output`. `GRAPH_ADAPTERS` in `registry.py` lists the graph adapters, and a graph without one gets `GraphAdapter`, which passes the graph input and the graph output through.
- The run history saves the graph input the frontend sent, never the adapted one, so loaded data is never copied into the `runs` table.
- A graph uses a port only for a read that depends on what happens during the run, such as a search. A port is an interface in `backend/app/ports/`. Its Postgres implementation lives in `backend/app/database/` and is named after what backs it, such as `PostgresImageSearch`, with a fake such as `FakeImageSearch` for tests.
- Ports only read. File storage is the exception and only adds files. Every other write happens after the run, from graph output. A run can fail halfway or repeat a node after resuming from a checkpoint, and a write made during the run would then be left behind or happen twice.
- Ports reach a graph through `RunContext`. `build_run_context` of the graph adapter builds them when the run starts, so graphs stay built once. A port acts for the owner of the run, or for another owner whose share `adapt_graph_input` has checked.
- A test or `scripts.run_node` passes graph input from a file and a fake port. The fakes of ports live in `backend/app/ports/fakes/`, and `scripts.run_node` loads their data from the `"$ports"` key of the node input file. No code asks whether it is running in a test.

## Threads and runs

- The frontend generates `thread_id` and `run_id`. The backend records a thread with its owner on first use and refuses a `thread_id` that another user owns.
- A run row is written when the run starts and updated when it ends. A run row left `in_progress` by a restart is marked `failed` when the backend starts.
- LangGraph's Postgres checkpointer keeps the checkpoints. It creates and updates its own tables when the backend starts, in the `langgraph` schema, apart from ours.
- The `Database` class holds two pools on the same address. LangGraph has no setting for a schema, so its pool points every database connection at `langgraph` when the connection opens. Supabase's Data API exposes the `public` schema, which is why the checkpoints must not live there.
- The checkpoint tables have no owner column, so every read or write of a checkpoint first checks who owns the thread.
- Deleting a thread deletes its runs and its checkpoints.
- The server saves through `RunHistory` in `backend/app/database/run_history.py`. `PostgresRunHistory` implements it, and `FakeRunHistory` keeps the same rules in memory for the tests that run without Postgres. It is not a port: ports are what a graph receives, and they only read.
- A run is saved before its `run-start` event is sent, and its end is saved before `run-finish` or `run-error`. The frontend can therefore read the saved run as soon as it sees either event.
- A thread belongs to one graph. A run of another graph on it is refused.
- A thread cannot be deleted while one of its runs is in progress.
- Run events stay in memory. The database keeps the run row with its status and graph output, so an old run can show its output but cannot replay its streaming.
- The frontend reads stored data, such as the list of threads, over HTTP routes. The connection stays for runs. `frontend_origins` in `config.toml` names the origins those routes accept.
- Run ids and thread ids are UUIDs in every event model, so the backend refuses any other text when it validates a client event.
- `read_owner_id` in `backend/app/server/routes/route_dependencies.py` names the user an HTTP request acts for, by handing the access token of the request to the authenticator.

## Files and embeddings

- A file is any stored bytes with a content type: an image, an SVG, a video, a PDF. Text that an app reads or edits, such as a code snippet, lives in a column of a typed table.
- The bytes live in an S3 bucket and each file has a row in `files`. One S3 implementation of file storage serves both the local bucket of `supabase start` and a hosted one. Tests use an in-memory fake.
- Graph state, events and tables carry file ids, never bytes, paths or links. The frontend exchanges a file id for a signed link through a backend route that checks the owner. A signed link is a web address for one file that expires after a few minutes, and an `<img>` tag can load it without a sign-in token.
- The frontend uploads through a backend route, with a maximum size in `config.toml`. It generates the file id, shows the image at once from the browser's own copy, and uploads in the background.
- Three rules keep a saved record from naming a file that never arrived. Every column that holds a file id points at an existing `files` row. The backend checks the file ids in graph input before a run starts. The frontend does not send a message or start a run until its uploads have finished.
- Two interfaces reach files. `FileLibrary` in `backend/app/database/file_library.py` is what the server uses: it saves under an id the frontend chose, lists, links and deletes, and takes the owner with every call. `FileStorage` in `backend/app/ports/` is the port a graph receives: it only saves and reads. `RunFileStorage` gives a run that port by calling the file library as the owner of the run, so `FakeFileLibrary` is the only fake either side needs.
- `PostgresFileLibrary` puts the bytes in the bucket before it creates the row, and deletes the row before the bytes. A failure in between leaves bytes nobody refers to, never a row without bytes.
- The file key of a file is `<owner_id>/<file_id>`, so the row needs no column for it.
- The frontend uploads with `PUT /files/{file_id}` and the bytes as the request body. The upload route refuses a file over `MAX_UPLOADED_FILE_BYTES` or with a content type outside `UPLOADED_FILE_CONTENT_TYPES`. A file a graph saves through the port is not limited.
- The backend creates the bucket when it starts, so a new environment needs no manual setup. `FILE_BUCKET_NAME` is a constant, and the address and keys come from `.env`.
- `FileBucket` uses boto3, which blocks, so each request runs in a thread.
- A failed upload is retried once by the frontend when the connection dropped or the server failed, and not at all when the backend refused the file for its size or type. After that the image shows an overlay with the backend's reason and a retry button. A retry reuses the same file id, and the backend treats a repeat as already saved.
- A file belongs to its user and outlives the thread that created it. The row notes which run made it.
- `file_embeddings` holds one embedding per embedded file, in its own table beside `files`. A wiki app would add `wiki_page_embeddings` beside `wiki_pages` in the same way.
- Images are embedded automatically in the background after they are saved. A setting lists which content types are embedded, and images are the default. A failed embedding leaves the file saved but not yet searchable, and a script embeds every file that still has none.
- Embeddings come from Google's `gemini-embedding-2`, called through the `google-genai` library with a Gemini API key, at 768 numbers per embedding in a pgvector `vector` column. The model places text and images in one vector space.
- The purpose is a per-user store for finding images similar to one the user saved or created.
- Only PNG and JPEG are embedded. Those are the image types the model takes through a Gemini API key, and `EMBEDDED_FILE_CONTENT_TYPES` lists them. An empty list switches embedding off. A missing `GOOGLE_API_KEY` does the same and logs a warning when the backend starts, since only similar file search needs the embeddings and an app built from this repo may not use it.
- Each embedding row names the model that made it, and only embeddings of the same model are compared. After `FILE_EMBEDDING_MODEL` changes, `scripts.embed_files` embeds every file again and replaces its row.
- `PostgresFileLibrary` starts one background task per saved file and waits for the tasks in progress before the database closes. `FileEmbedder` in `backend/app/database/file_embedder.py` is the interface, with `GoogleFileEmbedder` for the real model and `FakeFileEmbedder` for tests.
- Similar file search compares the embedding of one file with every other embedding of the same owner, by cosine distance and without a vector index. A per-user library is small enough for that to be fast, and an approximate index would miss results once Postgres also filters by owner. Add an HNSW index, with pgvector's iterative scan, when one user holds tens of thousands of embedded files.
- A file without an embedding cannot be compared: the route answers 409 and the image page says the image cannot be compared yet.
- `embed_missing_files` takes an optional owner. The tests always name one, because the local database also holds the files of whoever develops on it.
- The real model was checked once, in `backend/tests/records/261129_similar_image_search/`. Each image's partner scored 92% to 96% and every unrelated image 67% to 76%, so a threshold for "the same picture" belongs near 90%.

## Sign-in

- `SIGN_IN` in `.env` is `off` or `supabase`, and the backend refuses to start without it, so a server never runs without sign-in by accident. With `off`, one fixed local user, `LOCAL_USER_ID`, owns every row.
- The server asks an `Authenticator` which user a request acts for. `LocalUserAuthenticator` always names the local user, `PostgresAuthenticator` requires an access token, and `FakeAuthenticator` knows scripted tokens in tests.
- The frontend has no sign-in setting. It asks `GET /sign-in`, which answers whether sign-in is required and with the address and publishable key of Supabase, so one `.env` configures both sides.
- The methods are a magic link and Google, with no passwords. Google switches on once an app sets its own credentials.
- The backend checks each token against Supabase's public keys and holds no shared secret.
- A browser WebSocket cannot carry a token header. The frontend sends a `connection-authenticate` client event first, and again whenever the token is renewed. The backend refuses every other client event until then. HTTP routes use the standard `Authorization` header.
- The backend creates a row in our own `users` table, with the id of the Supabase user, the first time a valid token arrives. `PostgresAuthenticator` remembers the users it has seen, so only the first request of a user writes. The row holds no email address, since only the frontend shows one.
- A connection handles one client event at a time, so a `run-create` sent right after `connection-authenticate` waits for the sign-in to finish.
- A connection keeps the expiry of its access token and refuses every client event after it until a new `connection-authenticate` arrives. It also refuses the token of a different user, since the runs it follows have an owner.
- Supabase renews the token before it expires. The frontend connection sends each renewed token by itself, and sends the current one first whenever it reopens.
- The sign-in form offers Google when Supabase reports the provider as enabled, so setting the credentials is all an app has to do.
- A signed-out token still works until it expires, because the backend checks signature and expiry only. An app that needs sign-out to take effect at once would have to ask Supabase on every request.

## Build order

Each step is working and committed before the next one starts.

1. Done. The local Supabase project, `DATABASE_URL`, the `Database` class with its pool and two kinds of transaction, the `ownership` and `core_tables` migrations (`users`, `threads`, `runs`), the row models, the local user created at startup, and the database tests.
2. Done. The `checkpoint_schema` migration, the Postgres checkpointer, `RunHistory` with its Postgres and fake implementations, runs saved from start to finish, the `/threads` routes, and the article page listing, reopening and deleting past articles.
3. Done. The `files` migration, `FileBucket`, `FileLibrary` with its Postgres and fake implementations, the file storage port in the run context, the `/files` routes, and the image page with uploads that show at once, retry once and can be deleted.
4. Done. The `file_embeddings` migration, `FileEmbedder`, background embedding on save, `scripts.embed_files`, the `/files/{file_id}/similar` route, and the Similar action on the image page.
5. Done. `SIGN_IN` and the sign-in settings, the `Authenticator` with its three implementations, `SupabaseTokenVerifier`, the `connection-authenticate` client event, the `Authorization` header on HTTP routes, and the sign-in form in the frontend.
6. Done. The rules and records: `backend/app/database/AGENTS.md`, "Add a table" and "Add a port" in the README, the data access rule in the add-graph skill, the new terms in `CONTEXT.md` (User, Owner, Port, File, File storage, Embedding, Migration, Database connection), and three records in `docs/adr/` for plain Postgres behind ports, SQL written by hand, and ownership enforced by Postgres.

The finished work is shown on the article graph plus the image page. The postcard graph and a `Dockerfile` for the backend follow as separate work.

## Notes for the steps ahead

- The check of file ids in graph input before a run starts is not built, because no graph takes one yet. Build it with the first graph that does, in the function that loads its graph input.
- `DELETE /users/me` deletes a user through `PostgresUserDeleter`: the checkpoints of the user's threads first, then the `users` row with every row it owns, then the bytes under the `<owner_id>/` prefix. A failure partway leaves the `users` row or bytes only, never a row whose bytes are gone, and a second call finishes the deletion. "Delete a user" in `backend/app/database/AGENTS.md` holds what an app adds.
- `create_app` takes a `server_dependencies_opener`. `open_server_dependencies` in `backend/app/server/open_server_dependencies.py` opens Postgres for the real server, and `create_client` in the tests yields fakes. Steps 3 to 5 add file storage and sign-in to `ServerDependencies` the same way.
- The database tests in `test_main.py` start the whole server on the local Postgres with fake models. They fail every run in progress in that database when they start, as any starting server does.
- "Connection" already means the link between a browser tab and the backend. Code always says "database connection" for a psycopg connection, never "connection" alone.
- psycopg cannot run on the Windows `ProactorEventLoop`. Uvicorn must be started with `--reload` or `--loop asyncio:SelectorEventLoop` on Windows, and the database tests choose a selector loop in their `conftest.py`.
- A hosted backend must run as one instance, because runs and their run events live in its memory.

## Left for later

- Removing old checkpoints, which grow with every node of every run.

## Facts checked on 29 November 2026

- Supabase provisions Postgres 17, which has no built-in `uuidv7()`. Python 3.14 has `uuid.uuid7()`, which is why the backend now requires Python 3.14.
- Supabase ships pgvector 0.8.2. Its indexes take up to 2,000 numbers per embedding in a `vector` column and 4,000 in a `halfvec` column.
- `langgraph-checkpoint-postgres` 3.2.1 accepts a psycopg 3 pool whose database connections use `autocommit=True` and `row_factory=dict_row`. The `Database` class already opens its pool that way.
- LangChain's `GoogleGenerativeAIEmbeddings` embeds text only, so image embedding calls the `google-genai` library directly.
- Supabase Storage has an S3 endpoint, at `http://127.0.0.1:54321/storage/v1/s3` locally, and it supports signed links.
- Supabase signs tokens with asymmetric keys by default and publishes the public keys at `/auth/v1/.well-known/jwks.json`.

## Facts checked on 2 December 2026

- The S3 endpoint of Supabase Storage refuses a `DeleteObjects` request without `Content-Type: application/xml`, answering "must have required property 'Body'". boto3 1.44.14 sends none, so `FileBucket` adds the header to that request.
