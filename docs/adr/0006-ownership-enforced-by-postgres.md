# Postgres decides which rows a user sees

Every table has row level security policies that compare its rows to the user of the current transaction. The backend opens a transaction for one user with `Database.open_owner_transaction(owner_id)`, which switches to the `row_owner` role and names the user, both for that transaction only. A query filters by nothing: Postgres returns the rows that user may read and refuses a write to any row they do not own.

A table is of one of three table kinds. An owned table has an `owner_id` and one policy that compares it to the user of the transaction. A shared table adds a policy that also lets in the users its owner named in a `<table>_shares` table. A public table has no `owner_id`, and its one policy lets every user read.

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
- An owner transaction on a shared table returns the rows of more than one owner. A query that wants only the rows its user owns compares `owner_id`, which is the one place a query filters by owner.
- The policy of a shared table compares a row and its owner to the shares, so a share lets a user in only when the owner of the row wrote it. The foreign key of a share on `(id, owner_id)` refuses any other share, and the policy holds even without it.
- A table gets the policies of its table kind and no other, since Postgres lets a row through when any one policy does. The table tests fail for a policy they do not know.
- Only the backend writes a public table, in `open_backend_transaction()`. `row_owner` is granted `select` alone, so a write in an owner transaction fails with an error.
- A public row has no owner, so it cannot name a file, whose bytes are kept under the id of its owner.
