# A checkpoint policy per graph, applied when a run ends

Each graph names in `backend/config.toml` what happens to the checkpoints of its threads: `"off"`, `"delete"`, `"keep_latest"` or `"keep_all"`, with `default_checkpoints` for a graph that names none. `"off"` compiles the graph without a checkpointer. The other three run the graph with the Postgres checkpointer, and `Run` applies the policy when the run ends, however it ended, before it saves the run or reports how it ended.

| Policy | Durability | What the run does when it ends |
|---|---|---|
| `"off"` | none, since there is no checkpointer | nothing |
| `"delete"` | `"exit"` | `aprune(strategy="delete")` |
| `"keep_latest"` | `"exit"` | `aprune(strategy="keep_latest")`, then delete every subgraph call namespace |
| `"keep_all"` | LangGraph's default, `"async"` | nothing |

## Findings

Measured on langgraph 1.2.24 and langgraph-checkpoint-postgres 3.2.1 in December 2026, on a graph whose node calls a `create_agent` agent.

- The default durability saves 6 checkpoints per run: 3 in the root namespace and 3 in the namespace of the agent call, `<node_name>:<task_id>`, which is new on every run. The input of the run is stored about five times.
- `durability="exit"` saves 1 checkpoint per completed run, in the root namespace, and none for the agent call. A nested graph saves at exit only when it is the root, fails, is interrupted, or was compiled with `checkpointer=True`.
- A cancelled or failed run under `"exit"` saves 1 root checkpoint and 1 checkpoint in the namespace of every agent call it stopped in. Its state is the same as under `"async"`: every finished step, with the writes of the tasks that finished in the step it stopped in.
- `aprune(strategy="keep_latest")` keeps the latest checkpoint of every namespace. It deletes a subgraph call namespace, one with a `:`, only when the root checkpoint the call started from, `metadata["parents"][""]`, is saved and is not the one kept. After completed runs that leaves exactly 1 checkpoint. After a cancelled or failed run the call started from the root checkpoint that is kept, so the call stays. On the local Postgres, a `"keep_latest"` run of the article graph cancelled while its two writers streamed left 1 root checkpoint and 1 checkpoint per writer call after LangGraph's prune. `PostgresCheckpointer` deletes every subgraph call namespace after the prune for that reason. No later run reads one, since every call gets a namespace of its own. A `checkpointer=True` subgraph has no `:` in its namespace and keeps its latest checkpoint.
- `keep_latest` raises `NotImplementedError` for a thread that uses a `DeltaChannel`. `create_agent` uses `add_messages` on `AgentState` and no `DeltaChannel`, unless a caller passes a `state_schema` that has one.
- After three runs of the article graph, `backend/tests/automated/database/test_checkpointer.py` counts: `"off"` and `"delete"` leave no row in any checkpoint table, `"keep_latest"` leaves 1 checkpoint and 3 blobs in the root namespace, and `"keep_all"` leaves 54 checkpoints, 18 per run, in the root namespace and one namespace per agent call.
- `InMemorySaver` has no prune. The automated tests that run on it use `FakeCheckpointer`, which records each prune and applies `"delete"`.

## Considered Options

- `"async"` for `"delete"` and `"keep_latest"`. Rejected: it writes 6 checkpoints per run that the prune deletes moments later, and the state it leaves is the same as under `"exit"`. What `"async"` adds is a state saved mid-run, which only helps after the server is killed during a run, and such a run is saved as failed anyway.
- `checkpointer=False` on every agent, so no agent call saves a checkpoint. Rejected: it is a decision inside each graph that every new graph would have to repeat, and it would stop a future pause from interrupting inside an agent.
- `AsyncShallowPostgresSaver`, which keeps one checkpoint per namespace. Rejected: it is deprecated, and it serves every graph the same way, where this choice is per graph.

## Consequences

- `PostgresCheckpointer` deletes rows from the tables LangGraph owns, relying on the `:` LangGraph puts in the namespace of a subgraph call. `backend/tests/automated/database/test_checkpointer.py` proves what each policy leaves, and must pass after every upgrade of `langgraph-checkpoint-postgres`.
- A server that is killed during a run of a `"keep_latest"` graph leaves its thread at the state the run before it ended with.
- A paused run must keep its checkpoints, so the policy will apply only once a paused run ends.
