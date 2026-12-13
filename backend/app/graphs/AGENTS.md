# Graphs

Steps for adding a graph under `backend/app/graphs/`. The add-graph skill holds the order of work and the design rules of a graph, and `backend/app/tools/AGENTS.md` holds the steps for a tool.

## Add a graph

1. Create `backend/app/graphs/<graph_name>/` with `graph.py`, `state.py`, and one folder per node: `agents/<agent_name>/` with `agent.py` and `prompt.md` for an agent, and `nodes/<node_name>/` with `node.py` for a node that is a plain function. A node keeps every file only it uses in its folder, next to `agent.py` or `node.py`. Code that two nodes of the graph use goes in `shared_utils/`, and no node imports from the folder of another node.
2. Have `graph.py` return a `GraphDefinition`, and pass every agent that has a structured output schema to `create_stream_transformers`. Take the settings and a `checkpointer`, read the model and the tool call limit of each agent with `settings.read_agent_settings`, and pass the checkpointer to `compile`. A node that asks a decision model takes it as an optional argument too, and loads it with `load_decision_model` from a settings table of its own. The server hands every graph the Postgres checkpointer, or None when the checkpoints of the graph are off.
3. Add the graph to `backend/app/graphs/registry.py`, and give it a table `[graphs.<graph_name>]` in `backend/config.toml` with its `checkpoints` setting, which "Checkpoint policy" below describes.
4. Add a node input file for every node under `backend/scripts/node_inputs/<graph_name>/`, and update it whenever the input of that node changes.
5. If the graph needs stored data around its runs, create `backend/app/server/adapters/graphs/<graph_name>.py` with a subclass of `GraphAdapter`, and add it to `GRAPH_ADAPTERS` in `backend/app/server/adapters/graphs/registry.py`. Override only what the graph needs. `adapt_graph_input` loads what the graph reads before the run and can refuse the run with `RunRefusedError`, `build_run_context` gives the run its ports, and `adapt_graph_output` saves the rows the app keeps and returns the graph output. `adapt_graph_output` is also called for a cancelled or failed run, with the partial output of the run: what every task streamed before the run ended. The adapter reaches stored data through an interface in `ServerDependencies`, which `backend/app/database/AGENTS.md` describes. A graph without this file gets `GraphAdapter` itself, as the article graph does. `backend/tests/automated/diary_graph_adapter.py` overrides all three.

A graph reaches stored data only through its graph input, its graph output, or a port, which `backend/app/ports/AGENTS.md` describes. The run history saves the graph input the frontend sent, never the adapted one, and the graph output that `adapt_graph_output` returned.

A graph that starts by itself, with no client event asking for it, also gets a run trigger, which `backend/app/server/run_triggers/AGENTS.md` describes.

The frontend needs no new plumbing: start a run with `run_state_registry.create_run(graph_name, thread_id, graph_input)` and read `run_state.tasks`. Every run is saved with its graph input and graph output. Read them back with `list_threads(graph_name)` and `list_runs(thread_id)` from `frontend/src/lib/run_history/`, and show the threads with the `ThreadList` component.

A saved run can only show what `build_graph_output` reported, so put in the graph output everything a page needs to show the run again.

## Checkpoint policy

The `checkpoints` setting of a graph says what happens to the checkpoints of a thread, and `default_checkpoints` holds the value of every graph that names none. The server applies it when a run ends, however the run ended.

| `checkpoints` | What stays after a run | When LangGraph saves a checkpoint |
|---|---|---|
| `"off"` | Nothing. The graph is compiled without a checkpointer, so every run starts from its graph input alone. | Never |
| `"delete"` | Nothing. The checkpoints of the thread are removed when the run ends. | When the run ends |
| `"keep_latest"` | The latest state of the thread, which the next run on the thread continues from. | When the run ends |
| `"keep_all"` | Every checkpoint, until the thread is deleted. | After every step |

Pick `"keep_latest"` for a graph whose next run reads what the last one left in the state, and `"off"` for one that gets everything it needs in its graph input. `docs/adr/0007-checkpoint-policy.md` records what each value leaves in Postgres and why.
