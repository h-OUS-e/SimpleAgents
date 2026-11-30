# Postgres decides which rows a user sees

Every table has an `owner_id` and a row level security policy that compares it to the owner of the current transaction. The backend opens a transaction for one user with `Database.open_owner_transaction(owner_id)`, which switches to the `row_owner` role and names the owner, both for that transaction only. A query filters by nothing: Postgres returns the rows of that owner and refuses a write for any other.

The usual way is to add `where owner_id = ...` to each query. One forgotten filter then shows a user the rows of everyone else, and nothing reports it. With policies, a forgotten rule means a table returns no rows at all, which the first test notices.

## Considered Options

- **A filter in every query**: no policies and no second role to understand. Rejected because the mistake it invites is silent and exposes other users' data.
- **Supabase's own `auth.uid()` in the policies**: the form every Supabase guide uses. Rejected because it exists only in Supabase, and the backend does not send requests through the part of Supabase that sets it. The policies read `current_owner_id()`, a function of our own.

## Consequences

- A column that points at another owned table uses a foreign key on `(id, owner_id)`. Postgres checks foreign keys without the policies, so a plain key would let a row point at a row of another owner.
- The role that owns the tables is not bound by the policies. The backend acts as that role in `open_backend_transaction()`, for work that belongs to no owner, and each use is listed in `backend/app/database/AGENTS.md`.
- Tables that LangGraph owns have no `owner_id`. A run saves its thread row, which checks the owner, before the graph reads or writes a checkpoint of that thread.
- Each owner transaction sends two extra statements to Postgres before its first query.
- Ownership works before any sign-in exists: without sign-in, one fixed local user owns every row.
