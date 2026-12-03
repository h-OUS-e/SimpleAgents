# Database

Steps and rules for `supabase/migrations/` and `backend/app/database/`. The rules for database tests are in `backend/tests/AGENTS.md`.

## Add a table

Every change to the database is a migration, a SQL file in `supabase/migrations/`.

1. Pick the table kind, which says who reads and who writes a row. "Table kinds" below describes the three.
2. Create the migration with `supabase migration new <what_the_migration_does>`. Write an owned table in it as a copy of `threads` in the `core_tables` migration: the four standard columns, the index on `owner_id`, the `set_updated_at` database trigger, row level security, the owner policy, and the grant to `row_owner`. A shared table adds a `<table>_shares` table and one more policy, and a public table leaves out `owner_id` and grants `row_owner` only `select`. "Table kinds" below holds the SQL of each.
3. Apply it with `supabase migration up`.
4. Create `backend/app/database/tables/<table_name>.py` with a row model that has one field per column and extends the base row model of the table kind, and the query functions the table needs. `files.py` shows both for an owned table. A `<table>_shares` table gets a module and a row model of its own.
5. Run `uv run pytest`. The tests in `backend/tests/automated/database/test_table_row.py` fail while the row model and the columns differ, while the row model extends the base of no table kind, and while the table lacks row level security or a policy of its table kind.

To change a table, add a new migration and change the row model with it. `supabase migration up` is also what to run after pulling someone else's migrations. `supabase db reset` rebuilds the local database from the migration files alone and deletes its data.

## Tables

- Name a table in plural snake case. Start the tables of one app with the name of the app, such as `postcard_ideas`. Name an embeddings table `<singular>_embeddings` and a column that points at another table `<singular>_id`.
- Give every table `id`, `created_at` and `updated_at`, and every table but a public table `owner_id`, written the way `threads` has them in the `core_tables` migration. `users` is the only table of no table kind: its `id` is what every `owner_id` points at, and a user who owns no row is still a user.
- Point at a row of another owned table with a foreign key on `(id, owner_id)`, the way `runs` points at `threads`. The table pointed at needs `unique (id, owner_id)`. A row can then never point at a row of another owner. Point at a row of a public table with a foreign key on `id` alone, since a public row has no owner.
- End every foreign key with what happens on delete. `on delete cascade` is for a row that means nothing without its parent. `on delete set null (<column>)` is for a row that outlives it, the way a file outlives its run.
- Enable row level security in the migration that creates the table, with the policies and the grants of its table kind, which "Table kinds" below states.
- Index `owner_id` and every column a foreign key starts from.
- Give each value a column of its own type. Use `jsonb` only for data whose shape the backend does not know, such as graph input and graph output.
- Create the database trigger that calls `set_updated_at()` on every table. Write "database trigger" in full, since "run trigger" is what starts a run by itself.
- Keep anything a row refers to outside Postgres under a key that starts with the owner id, as the bytes of a file are, so deleting the user finds it once the rows are gone. "Delete a user" below describes it.
- Delete a row that is no longer wanted. A table that must keep deleted rows adds that column itself.

## Table kinds

Every table but `users` is of one table kind, which says who reads and who writes its rows. `backend/tests/automated/database/test_table_kinds.py` creates a table of each kind from the SQL below and checks who reads and writes it, so change the SQL in both places together.

| Table kind | Who reads a row | Who writes a row | Base row model |
|---|---|---|---|
| Owned | Its owner | Its owner | `OwnedTableRow` |
| Shared | Its owner, and the users its owner named | Its owner | `SharedTableRow` |
| Public | Every user | The backend | `PublicTableRow` |

- Bind every policy to `row_owner`, and name the user with `(select current_owner_id())`. It returns the user the owner transaction acts for, who may own no row of the table. Inside `(select ...)` Postgres calls it once for a query, not once for every row.
- Name a policy `<table>_<who>_policy` after the users it lets in: `owner`, `shared_with_user` or `every_user`.
- Give a table the policies of its table kind and no other. Postgres lets a row through when any one policy does, so one more policy widens who reads the table.
- Run `uv run pytest` after every migration. `test_table_row.py` reads the table kind from the base the row model extends, and fails for a table that lacks row level security, lacks a policy of its table kind or has any other, or has a row model that extends none of the bases.

### Owned table

Only the owner reads and writes a row. `threads` in the `core_tables` migration is the copy to follow.

- Grant `row_owner` only what the backend does to the table.

```sql
alter table threads enable row level security;

-- Let an owner read and write its own threads and no others
create policy threads_owner_policy on threads
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on threads to row_owner;
```

### Shared table

The owner writes a row, and the owner and the users the owner named read it. The owner names a user by writing a share, a row of a second table named `<table>_shares`.

- Build the shared table as an owned table, with `unique (id, owner_id)`, then create its `<table>_shares` table, then add the policy that reads the shares.
- Give the `<table>_shares` table the four standard columns, `<singular>_id` for the shared row, and `shared_with_user_id` for the user who may read it. Its `owner_id` is the owner of the shared row, and its row model extends `ShareTableRow`, which states `shared_with_user_id`.
- Point a share at its row with a foreign key on `(<singular>_id, owner_id)`, so an owner shares only its own rows. Compare both columns in the policy of the shared table too, so a share lets a user in only when the owner of the row wrote it.
- Let the owner read and write the shares of its rows, and let a user only read the shares that name them. The owner stops sharing a row by deleting its share.
- Leave every write of a shared row to its owner. A user it is shared with reads it and nothing more.

```sql
-- Hold one share per user a postcard idea is shared with
create table postcard_ideas_shares (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	postcard_idea_id uuid not null,
	shared_with_user_id uuid not null references users (id) on delete cascade,

	-- Share a postcard idea with a user once, which also indexes postcard_idea_id
	unique (postcard_idea_id, shared_with_user_id),

	-- Point at a postcard idea of the same owner, so an owner shares only its own postcard ideas
	foreign key (postcard_idea_id, owner_id) references postcard_ideas (id, owner_id)
		on delete cascade
);

create index postcard_ideas_shares_owner_id_index on postcard_ideas_shares (owner_id);
create index postcard_ideas_shares_shared_with_user_id_index
	on postcard_ideas_shares (shared_with_user_id);

create trigger set_postcard_ideas_shares_updated_at
	before update on postcard_ideas_shares
	for each row execute function set_updated_at();

alter table postcard_ideas_shares enable row level security;

-- Let an owner read and write the shares of its own postcard ideas and no others
create policy postcard_ideas_shares_owner_policy on postcard_ideas_shares
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

-- Let a user read the shares that name them
create policy postcard_ideas_shares_shared_with_user_policy on postcard_ideas_shares
	for select
	to row_owner
	using (shared_with_user_id = (select current_owner_id()));

grant select, insert, delete on postcard_ideas_shares to row_owner;

-- Let a user read the postcard ideas whose owner shared them with that user
create policy postcard_ideas_shared_with_user_policy on postcard_ideas
	for select
	to row_owner
	using ((id, owner_id) in (
		select postcard_idea_id, owner_id from postcard_ideas_shares
		where shared_with_user_id = (select current_owner_id())
	));
```

### Public table

Every user reads a row, and only the backend writes it. Sample data a developer uploads for everyone is the example.

- Leave out `owner_id`, its index and `unique (id, owner_id)`. A public row has no owner, and stays when any user is deleted.
- Grant `row_owner` nothing but `select`. No policy lets a user write, and without the grant Postgres refuses the write with an error.
- Write the rows in `open_backend_transaction()`, since no owner transaction may.
- Keep a public row free of anything stored outside Postgres. A public file has no file key yet, as `docs/known-limits.md` says.

```sql
alter table postcard_samples enable row level security;

-- Let every user read every postcard sample
create policy postcard_samples_every_user_policy on postcard_samples
	for select
	to row_owner
	using (true);

grant select on postcard_samples to row_owner;
```

## Migrations

- Make every change a new migration. A migration that is committed is never edited, because other databases have applied it already.
- Give a migration a header comment that says what it creates, and a one-line comment above each statement.
- Leave the `langgraph` schema to LangGraph, which creates and changes its tables when the backend starts.

## Modules

- Give each table one module, `backend/app/database/tables/<table_name>.py`, that holds its row model and its query functions.
- State every column in the row model as one field, and extend the base row model of its table kind: `OwnedTableRow`, `SharedTableRow` or `PublicTableRow`, and `ShareTableRow` for a `<table>_shares` table. Read rows with `select *` and `class_row(<RowModel>)`, so a column the row model lacks fails at once.
- Take `database_connection` as the first argument of a query function, and leave the transaction to the caller. One transaction can then hold several writes that belong together.
- Write no owner filter in a query to keep a user from the rows of another. The policies return only the rows that the user the transaction names may read. On a shared table those are the rows they own and the rows shared with them, so a query that wants only one of the two compares `owner_id`.
- Open a transaction with `Database.open_owner_transaction(owner_id)`. Use `open_backend_transaction()` only for work that belongs to no owner, which is writing the rows of a public table, and today creating and deleting a user, failing the runs a stopped server left, listing the files that lack an embedding, and listing the owners for whom a run trigger has a run due.
- Create an id with `create_row_id()` when the backend chooses it. An id the frontend chose arrives as a UUID.
- Write "database connection" in full. "Connection" alone means the link between a browser tab and the backend.

## Who reaches the database

- Keep `backend/app/graphs/`, `backend/app/tools/`, `backend/app/middleware/`, `backend/app/ports/`, `backend/app/streaming/`, `backend/app/utils/` and `backend/app/settings.py` free of any import of `app.database` or `app.server`, and `app.database` free of any import of `app.server`. A graph gets stored data in its graph input or through a port, as `backend/app/ports/AGENTS.md` describes. `uv run lint-imports` fails when one of those packages imports what it must not, using the contracts in `backend/pyproject.toml`.
- Load the stored data a graph reads before its run, and save the rows the app keeps after it, in the graph adapter of that graph in `backend/app/server/adapters/graphs/`. A graph adapter may import `app.database`, and reaches stored data through an interface in `ServerDependencies`, so its tests run on fakes. `backend/app/graphs/AGENTS.md` describes it.
- Give the server an interface when it needs stored data: a `Protocol` in `backend/app/database/<name>.py`, its `Postgres<Name>` beside it in `postgres_<name>.py`, and a `Fake<Name>` in `backend/tests/automated/` that keeps the same rules in memory. `RunHistory`, `FileLibrary` and `UserDeleter` are built this way, and every test of the server runs on the fakes.
- Put an implementation that uses Postgres in a module of its own, named `postgres_<name>.py`. Any other implementation shares the module of its interface, the way `GoogleFileEmbedder` shares `file_embedder.py` with `FileEmbedder`.
- Keep sign-in in `backend/app/server/sign_in/`, which follows the same two rules. `Authenticator` and `PostgresAuthenticator` are built this way.

## Delete a user

`DELETE /users/me` deletes the user of the request with everything the backend keeps for them, through `UserDeleter`. `PostgresUserDeleter` in `backend/app/database/postgres_user_deleter.py` states the order of the deletion and what a failure partway leaves. What an app keeps for a user goes with them in two ways:

- A table of the app follows "Add a table" above, whose `owner_id` foreign key deletes its rows with the `users` row. A share that names the user goes the same way, through its `shared_with_user_id` foreign key, and the rows of a public table stay. Files go through the file library, which keeps their bytes under the prefix of the owner.
- Data the app keeps anywhere else is named by a key that starts with the owner id, so it can be found once the rows are gone. Subclass `PostgresUserDeleter`, override `delete_outside_tables` to call `super()` and then delete that data, and create the subclass in `backend/app/server/open_server_dependencies.py`. `test_postgres_user_deleter.py` shows that every row is gone when `delete_outside_tables` is called.
