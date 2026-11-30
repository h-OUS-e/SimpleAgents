# Plain Postgres, a bucket and a token check, with Supabase behind them

The backend keeps its data in Supabase, but no backend code imports the Supabase library. It talks to Postgres through the psycopg driver, to the file bucket through the S3 protocol, and it checks access tokens against published public keys. Supabase provides all three, and so would any Postgres, any S3 bucket and any service that signs tokens with a published key. This repo is a starting point for other apps, and one of them may need to run without Supabase.

Only the backend reads and writes the database. The frontend uses the Supabase library for sign-in alone, because a sign-in link and the return from Google both land in the browser.

## Considered Options

- **The Supabase library in the backend**: less code for simple reads and writes, and Postgres would apply row level security for free when each request carries the user's token. Rejected because every call is a separate web request, so two writes that belong together need a database function, as does a comparison of embeddings. LangGraph's checkpointer needs a direct Postgres connection in any case, so the backend would have had two ways into the database.
- **The frontend queries Supabase directly**: the usual Supabase setup, with no backend routes to write. Rejected because the rules for what a user may do would then live in policies only, apart from the graphs and the files they concern.

## Consequences

- Moving off Supabase is a change of settings in `.env` for the database and the bucket. Sign-in would need a new `TokenVerifier` and a new sign-in form.
- Supabase's Data API still exposes the `public` schema of a hosted project. Every table there enables row level security with a policy for the `row_owner` role only, so the Data API returns nothing. LangGraph's checkpoint tables have no policies, which is why they live in a schema of their own.
- The backend must connect to Postgres directly or through the pooler in session mode. The pooler in transaction mode has no prepared statements, which the checkpointer uses.
