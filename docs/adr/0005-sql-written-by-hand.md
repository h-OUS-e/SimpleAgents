# SQL written by hand, with a row model per table

Queries are SQL strings in `backend/app/database/`, run through psycopg 3, and every schema change is a SQL file in `supabase/migrations/`. Each table has a Pydantic row model that states its columns. There is no ORM.

The two rules this design rests on are SQL under any tool: row level security policies on every table, and the comparison of embeddings. An ORM would have hidden only the simple reads and writes, and it would have added a second description of every table next to the migration.

## Considered Options

- **SQLAlchemy with Alembic**: one Python class per table, from which Alembic drafts the migration. Rejected because Alembic does not draft policies or grants, so those would be written by hand inside generated migrations. It also keeps a connection pool of its own, apart from the pool LangGraph's checkpointer needs.
- **The Supabase library**: rejected for the reasons in [0004](0004-plain-postgres-behind-interfaces.md).

## Consequences

- Adding a table touches a migration, a row model and query functions, and nothing generates one from another. "Add a table" in `backend/app/database/AGENTS.md` lists them.
- A test compares every row model to the columns of its table, and fails when a migration and its row model differ. The same tests fail for a table without row level security or without the policies of its table kind.
- A query reads rows with `select *` into a row model that refuses unknown fields, so a column missing from the row model fails the first time the table is read.
- Whoever changes the database needs to read SQL. The migrations are short and alike, so a new table starts as a copy of `threads`.
