# Database

Rules for `supabase/migrations/` and `backend/app/database/`. The steps to add a table are under "Add a table" in the root `README.md`, and the rules for database tests are in `backend/tests/AGENTS.md`.

## Tables

- Name a table in plural snake case. Start the tables of one app with the name of the app, such as `postcard_ideas`. Name an embeddings table `<singular>_embeddings` and a column that points at another table `<singular>_id`.
- Give every table `id`, `owner_id`, `created_at` and `updated_at`, written the way `threads` has them in the `core_tables` migration. `users` is the only table without an owner.
- Point at a row of another owned table with a foreign key on `(id, owner_id)`, the way `runs` points at `threads`. The table pointed at needs `unique (id, owner_id)`. A row can then never point at a row of another owner.
- End every foreign key with what happens on delete. `on delete cascade` is for a row that means nothing without its parent. `on delete set null (<column>)` is for a row that outlives it, the way a file outlives its run.
- Enable row level security and create the owner policy in the migration that creates the table. Copy both from `threads`, and grant `row_owner` only what the backend does to the table.
- Index `owner_id` and every column a foreign key starts from.
- Give each value a column of its own type. Use `jsonb` only for data whose shape the backend does not know, such as graph input and graph output.
- Create the database trigger that calls `set_updated_at()` on every table. Write "database trigger" in full, since "run trigger" is what starts a run by itself.
- Keep anything a row refers to outside Postgres under a key that starts with the owner id, as the bytes of a file are, so deleting the user finds it once the rows are gone. "Delete a user" in the root `README.md` describes it.
- Delete a row that is no longer wanted. A table that must keep deleted rows adds that column itself.

## Migrations

- Make every change a new migration. A migration that is committed is never edited, because other databases have applied it already.
- Give a migration a header comment that says what it creates, and a one-line comment above each statement.
- Leave the `langgraph` schema to LangGraph, which creates and changes its tables when the backend starts.

## Modules

- Give each table one module, `backend/app/database/tables/<table_name>.py`, that holds its row model and its query functions.
- State every column in the row model as one field, and extend `OwnedTableRow`. Read rows with `select *` and `class_row(<RowModel>)`, so a column the row model lacks fails at once.
- Take `database_connection` as the first argument of a query function, and leave the transaction to the caller. One transaction can then hold several writes that belong together.
- Write no owner filter in a query. The policies return only the rows of the owner the transaction names.
- Open a transaction with `Database.open_owner_transaction(owner_id)`. Use `open_backend_transaction()` only for work that belongs to no owner, which today is creating and deleting a user, failing the runs a stopped server left, listing the files that lack an embedding, and listing the owners for whom a run trigger has a run due.
- Create an id with `create_row_id()` when the backend chooses it. An id the frontend chose arrives as a UUID.
- Write "database connection" in full. "Connection" alone means the link between a browser tab and the backend.

## Who reaches the database

- Keep `backend/app/graphs/`, `backend/app/tools/`, `backend/app/middleware/`, `backend/app/ports/`, `backend/app/streaming/`, `backend/app/utils/` and `backend/app/settings.py` free of any import of `app.database` or `app.server`, and `app.database` free of any import of `app.server`. A graph gets stored data in its graph input or through a port, as "Add a port" in the README describes. `uv run lint-imports` fails when one of those packages imports what it must not, using the contracts in `backend/pyproject.toml`.
- Load the stored data a graph reads before its run, and save the rows the app keeps after it, in the graph adapter of that graph in `backend/app/server/adapters/graphs/`. A graph adapter may import `app.database`, and reaches stored data through an interface in `ServerDependencies`, so its tests run on fakes. "Add a graph" in the README describes it.
- Give the server an interface when it needs stored data: a `Protocol` in `backend/app/database/<name>.py`, its `Postgres<Name>` beside it in `postgres_<name>.py`, and a `Fake<Name>` in `backend/tests/automated/` that keeps the same rules in memory. `RunHistory`, `FileLibrary` and `UserDeleter` are built this way, and every test of the server runs on the fakes.
- Put an implementation that uses Postgres in a module of its own, named `postgres_<name>.py`. Any other implementation shares the module of its interface, the way `GoogleFileEmbedder` shares `file_embedder.py` with `FileEmbedder`.
- Keep sign-in in `backend/app/server/sign_in/`, which follows the same two rules. `Authenticator` and `PostgresAuthenticator` are built this way.
