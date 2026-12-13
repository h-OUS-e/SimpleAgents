---
name: add-graph
description: Order of work and design rules for a graph in backend/app/graphs. Use when adding a graph, or when adding, splitting, or removing a node or an agent of one.
---

# Add a graph

`backend/app/graphs/AGENTS.md` lists the files a graph needs under "Add a graph", and `backend/app/tools/AGENTS.md` lists the files a tool needs under "Add a tool". The order of work and the design rules here come from the `article` graph, so read `backend/app/graphs/article/` before writing code.

## Settle with the user first

- What the graph input holds. It becomes the fields of `graph_input_schema`.
- What a run reports when it ends. `build_graph_output` picks it from the final state.
- What the graph reaches outside the server. Each of those is a tool.
- What stored data the graph reads, and what it leaves behind when a run ends.
- Whether the graph starts by itself, with no client event asking for it. If it does, settle after which graph's runs it is checked and what stored data says a run is due, then give it a run trigger as `backend/app/server/run_triggers/AGENTS.md` describes.
- Whether the next run on a thread reads what the last run left in the state. That picks the `checkpoints` setting of the graph in `backend/config.toml`: `"keep_latest"` when it does, `"off"` when the graph input holds everything a run needs. "Checkpoint policy" in `backend/app/graphs/AGENTS.md` describes every value.

## Build in this order

1. Write each tool and its automated tests before any agent, following "Add a tool". A tool behaves the same on every run, so prove it while nothing else can be at fault. Done when `uv run pytest` passes with a fake of whatever each tool reaches outside the server.
2. Build the graph with one agent that holds every tool, as its only node. In `backend/config.toml`, give that agent the strongest model available, so a wrong graph output cannot be blamed on a weak model. Done when the four steps of "Add a graph" are complete and an automated test runs the graph on `FakeChatModel`.
3. Run the node with `uv run python -m scripts.run_node <graph_name> <node_name>`, then read its run events, the state after it, and what it saved through its ports. Give a node that uses a port its data under `"$ports"` in its node input file, as "Run one node" in `README.md` shows. An agent node calls its real model, so ask the user first.
4. Name the bottleneck those run events show, then make the one change in the table that fits it. Repeat from 3 until the user accepts the graph output.
5. Lower the model of one agent at a time in `backend/config.toml`, and run its node again after each change. Done when the user accepts the graph output on the models that remain.

| Bottleneck | Change | Example in `article` |
|---|---|---|
| The agent does its work in the same order on every run | Give each part its own node and join the nodes with edges | `planner`, then `writer` |
| Parts of the work do not depend on each other | Start one task per part with `Send` | `start_section_writers` |
| A part makes no decision and writes no text | Make it a plain function in `nodes/<node_name>/node.py` | `assemble_article` |
| The messages of an agent grow until it loses track | Split the agent and give the new one only the input it needs | `WriterInput` |
| The agent picks the wrong tool or writes poor tool input | Narrow the tool, or rewrite its docstring | |
| A tool returns more text than the agent uses | Trim what it returns | `SEARCH_WEB_MAX_EXTRACT_CHARACTERS` |
| The agent has what it needs and still writes the wrong thing | Rewrite its `prompt.md` | |

## Decisions every graph repeats

- Give an agent a structured output schema when code reads what it returns. `start_section_writers` reads the outline, so the planner has one. The writer has none, because a person reads its text.
- Store a structured output in the state with `model_dump()`, so the state holds plain data that any checkpointer can save.
- Keep only plain data in the state of a graph whose checkpoints are not off: dicts, lists, strings, numbers, booleans and None. LangGraph logs a warning when a checkpoint holds a custom type, and says a future version will refuse it.
- Give every agent `steering_middleware`, `model_refusal_middleware` and `context_schema=RunContext`, and have its node pass `context=runtime.context`. Steer texts travel in the run context, so an agent whose node passes none never reads a steer. An agent without `model_refusal_middleware` returns a model refusal as its final answer, and with it the run fails with `ModelRefusalError`. List it last, so a `ModelFallbackMiddleware` listed before it receives the refusal as an error.
- Keep what stays the same for an agent in `prompt.md` next to its `agent.py`. Put what changes per task in the human message, which `build_section_request` builds for the writer.
- Keep the question of a node that asks a decision model in `question.toml` next to its `node.py`, in the terms of that model, and validate it when the node is created. Put what changes per run in the decision input.
- Send each parallel task its own input with `Send`. Have the task write under its position into a state field with a reducer, the way `section_texts` works, so the order holds whichever task finishes first.
- Clear in the first node every state field an earlier run filled, since a thread keeps its state between runs. The planner returns `section_texts: None`, and `merge_section_texts` empties the field on `None`.
- Reach stored data only through the graph input, the graph output, or a port. The backend saves every run with both, and nothing under `backend/app/graphs/` or `backend/app/tools/` imports `app.database`. A read known before the run starts belongs in the graph input, which `adapt_graph_input` of the graph adapter loads. A row the app keeps from a run is saved by `adapt_graph_output`. Follow step 5 of "Add a graph" in `backend/app/graphs/AGENTS.md`.
- Use a port for a read that depends on what happens during the run, and to save a file. Follow `backend/app/ports/AGENTS.md`.
- Carry a file as its file id in the state and in the graph output. A node saves and reads the bytes through `runtime.context.file_storage`, since every checkpoint copies the whole state.
- Put in the graph output everything a page needs to show the run again, since a saved run keeps nothing else. `build_article_graph_output` reports `section_texts` for that reason. A cancelled or failed run has no graph output of its own, so when a page must show what such a run produced, as a chat app shows an interrupted reply, override `adapt_graph_output` to build one from the partial output of the run.
- Take every model, the checkpointer, and every tool as optional arguments of `build_<graph_name>_graph_definition`, so an automated test can pass fakes.
- Name the graph, each agent, and each node that is a plain function with a constant: `ARTICLE_GRAPH_NAME`, `PLANNER_AGENT_NAME`, `ASSEMBLE_NODE_NAME`. `config.toml` and the node input files are keyed by those names.
