# Known limits

What the backend and the frontend do not do yet, or do in a way that can surprise. Each limit names the setting or the module it comes from.

## Streaming

- LangGraph marks `stream_events(version="v3")` as experimental. Only the three transformers in `backend/app/streaming/` and `backend/app/server/adapters/graph_event_adapter.py` depend on it.

## Agents and tools

- Steering reaches an agent before its next model call. It does not interrupt a model call that is already generating.
- The tool call limit counts each tool of an agent separately. LangChain's limit across all tools would also count the structured output, which is a tool call under the tool strategy.
- A tool cannot report progress while it executes. LangGraph emits `tool-output-delta` for that, and no server event carries it yet.
- A model refusal fails the run once its model call has ended, so the text and fields the model streamed before it stay on the page next to the run error. When the refusal cuts a structured output short, the run error names a `FieldParserError` and not the model refusal, since the field parser fails the run first.
- LangChain's `ModelRefusalMiddleware` misses a model refusal in this server, since the message `astream_events(version="v3")` assembles from a streamed model call keeps the finish reason and drops the refusal block, as of langchain-core 1.8.5. `StreamedModelRefusalMiddleware` in `backend/app/middleware/model_refusal.py` reads the finish reason too, and its run error does not carry the refusal text of the provider.

## Decision models

- A decision model is asked each choice question once, with no retry. When it fails or takes longer than the timeout it was loaded with, `ask_choice` in `backend/app/utils/decision_models.py` raises `DecisionModelError`, and the node that asked decides what the run does.
- A graph that loads a decision model needs `JEV_API_KEY` for the backend to start, since the server loads the decision model when it builds its graphs. No graph loads one yet.

## Threads and runs

- Kept run events live in memory and are lost when the server restarts, and `finished_run_retention_seconds` in `backend/config.toml` after the run has finished. A saved run shows its graph output, but its streaming cannot be replayed. A cancelled or failed run keeps only what its graph adapter built from the partial output of the run, so a graph without a graph adapter of its own keeps nothing of such a run.
- A run still in progress when the server stops is saved as cancelled. If the server is killed instead, the run is saved as failed the next time it starts.
- A hold counts from the moment the server receives it, so `hold_run` in `frontend/src/lib/run_state/run_state_registry.svelte.ts` drops a hold while the connection is closed. No node reads `hold_moments` yet, so a `run-hold` changes nothing in the article graph.
- Run the backend as one instance. Runs live in its memory, and a starting instance fails every run it finds in progress.
- The lists of threads and of files return the newest `MAX_LISTED_THREADS` and `MAX_LISTED_FILES` and have no paging.

## Run triggers

- The timer of the run triggers lives in memory and nothing is queued, so a run that fell due while the server was stopped starts at the first tick after it starts again, `run_trigger_timer_interval_seconds` later. A run trigger can only see a condition that stored data records.
- A run cancelled while it adapts its graph input never reaches the moment `"graph_input_adapted"`, even when `adapt_graph_input` had already saved data. A run trigger checked at that moment finds the data at the next run of the graph it names or at the next tick.
- A triggered run continues the thread of its graph that the owner used last. When the frontend also starts runs of that graph, that can be a thread the frontend started.

## Checkpoints

- A graph with `checkpoints = "keep_all"` keeps every checkpoint until its thread is deleted. LangGraph adds about 6 for every run of a node that calls an agent, each holding a copy of the state.
- Under `"delete"` and `"keep_latest"` LangGraph saves a checkpoint only when a run ends. A server that is killed during a run leaves its thread at the state the run before it ended with.
- `"keep_latest"` cannot prune a thread whose state uses a LangGraph `DeltaChannel`. The prune fails and is logged, and the thread keeps one more checkpoint after every run. `create_agent` uses none.

`docs/adr/0007-checkpoint-policy.md` records the measured checkpoint counts, and the test to run after every upgrade of `langgraph-checkpoint-postgres`.

## Files and embeddings

- Only PNG and JPEG images are embedded, since those are the image types the embedding model takes through a Gemini API key. A file of any other type is saved but cannot be compared.
- A similarity is the cosine similarity of two embeddings, and the model gives unrelated images around 70%. Read the order and the gap between results, as `backend/tests/records/261129_similar_image_search/` shows.
- Similar file search compares one embedding with every other embedding of the same user, without a vector index. That is exact and fast for some thousands of files per user.
- An upload is checked by the content type the browser names, not by its bytes. A file link serves the file from the bucket's own address, so an uploaded SVG cannot run scripts on the pages of the app.
- The image page asks the backend for one file link per image, and a link stops working after `FILE_LINK_SECONDS`. An image already on the page stays, and reloading the page asks for new links.
- No graph takes a file id in its graph input yet, so nothing checks such ids before a run starts.
- A file always has an owner, so a public table cannot name a file. The bytes of a file are kept under `<owner_id>/<file_id>`, and a file without an owner has no file key yet.

## Sign-in

- With `SIGN_IN=off`, one fixed local user, `LOCAL_USER_ID` in `backend/app/server/sign_in/authenticator.py`, owns every row, and anyone who can reach the backend acts as that user.
- An access token works until it expires, about an hour after it was issued, even when the person has signed out in the meantime. The backend checks the token's signature and expiry and does not ask Supabase whether the session still exists.
- The local Supabase stack limits how many sign-in emails it sends per hour (`auth.rate_limit.email_sent` in the Supabase config), so signing in many times in a row stops working for a while.

## Deleting a user

- Deleting a user keeps their account in Supabase Auth, since deleting it needs Supabase's admin API and a secret key, and the backend holds no shared secret (`docs/adr/0004-plain-postgres-behind-interfaces.md`). The person can sign in again with the same email and starts empty.
- A file upload that is still sending its bytes while its user is deleted can leave bytes under the prefix of that user. Deleting the user again removes them.

## Windows

- On Windows, start uvicorn with `--reload` or with `--loop asyncio:SelectorEventLoop`. Without either, uvicorn picks an event loop on which psycopg cannot open a database connection, and the server stops with an error that says so.
