---
name: add-graph
description: Order of work and design rules for a graph in backend/app/graphs. Use when adding a graph, or when adding, splitting, or removing a node or an agent of one.
---

# Add a graph

`README.md` lists the files a graph needs under "Add a graph" and the files a tool needs under "Add a tool". This skill adds the order to build in and the decisions the `article` graph made, which every new graph repeats. Read `backend/app/graphs/article/` before writing code, since each decision below has its example there.

## Settle with the user first

- The graph input: the fields of `graph_input_schema`.
- The graph output: what `build_graph_output` reports when a run ends.
- The tools: what the graph must reach outside the server.

## Build in this order

1. Write each tool and its automated tests before any agent, following "Add a tool". A tool behaves the same on every run, so prove it while nothing else can be at fault. Done when `uv run pytest` passes with a fake of whatever each tool reaches outside the server.
2. Build the graph with one agent that holds every tool, as its only node. In `AGENT_MODELS`, give that agent the strongest model available, so the model is ruled out when the graph output is wrong. Done when the four steps of "Add a graph" are complete and an automated test runs the graph on `FakeChatModel`.
3. Run the node with `uv run python -m scripts.run_node <graph_name> <node_name>`, then read its run events and the state after it. An agent node calls its real model, so ask the user first.
4. Name the bottleneck those run events show, then make the one change from the table below that fits it. Repeat from 3 until the user accepts the graph output.
5. Lower the model of one agent at a time in `AGENT_MODELS`, and run its node again after each change. Done when the user accepts the graph output on the models that remain.

| Bottleneck | Change |
|---|---|
| The agent does its work in the same order on every run | Give each part its own node and join the nodes with edges, as `planner` and `writer` are |
| Parts of the work do not depend on each other | Start one task per part with `Send`, as `start_section_writers` does |
| A part makes no decision and writes no text | Make it a plain function in `nodes.py`, as `assemble_article` is |
| The messages of an agent grow until it loses track | Split the agent and give the new one only the input it needs, as `WriterInput` does |
| The agent picks the wrong tool or writes poor tool input | Narrow the tool, or rewrite its docstring |
| A tool returns more text than the agent uses | Trim what it returns, as `SEARCH_WEB_MAX_EXTRACT_CHARACTERS` does |
| The agent has what it needs and still writes the wrong thing | Rewrite its `prompt.md` |

## Decisions every graph repeats

- Give an agent a structured output schema when code reads what it returns, as `start_section_writers` reads the outline. Leave the output as text when a person reads it, as the writer does.
- Store a structured output in the state with `model_dump()`, so the state holds plain data that any checkpointer can save.
- Give every agent `steering_middleware` and `context_schema=RunContext`, and have its node pass `context=runtime.context`. Steer texts travel in the run context, so an agent whose node passes none never reads a steer.
- Keep what stays the same for an agent in `prompt.md` next to its `agent.py`, and put what changes per task in the human message, as `build_section_request` does.
- Send each parallel task its own input with `Send`, and have it write under its position into a state field with a reducer, as `section_texts` does. The order then holds whichever task finishes first.
- Clear in the first node every state field an earlier run filled, since a thread keeps its state between runs. The planner returns `section_texts: None`, and `merge_section_texts` empties the field on `None`.
- Take every model, the checkpointer, and every tool as optional arguments of `build_<graph_name>_graph_definition`, so an automated test can pass fakes.
- Name the graph, each agent, and each plain node with a constant, such as `ARTICLE_GRAPH_NAME`, `PLANNER_AGENT_NAME`, and `ASSEMBLE_NODE_NAME`. `config.py` and the node input files are keyed by those names.
