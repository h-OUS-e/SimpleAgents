# Run triggers

Steps for adding a run trigger. A run trigger lets the server start a run of a graph by itself, when no client event asks for one. A chat app, for example, extracts facts in the background once enough new messages have arrived or the oldest has waited long enough, and consolidates them while the person is away.

## Add a run trigger

1. Create `backend/app/server/run_triggers/<graph_name>.py` with a subclass of `RunTrigger`, and add it to `RUN_TRIGGERS` in `backend/app/server/run_triggers/registry.py`. Set `graph_name` to the graph it starts, and `checked_after_graph_name` to the graph whose runs can make a run due, which may be the same graph.
2. Write `is_run_due`, which answers whether a run is due for one owner. The server calls it after every run of `checked_after_graph_name` ends, in any status, since a cancelled or failed run may still have saved data.
3. Write `list_due_owner_ids`, which lists every owner for whom a run is due. The server calls it each time its timer ticks, every `run_trigger_timer_interval_seconds` in `backend/config.toml`, which catches a condition that becomes true while no run is ending, such as "the oldest message has waited ten minutes". The query belongs to no owner, so its interface reads it in a backend transaction, which `backend/app/database/AGENTS.md` allows for this use.
4. Answer both from stored data alone, reached through an interface in `ServerDependencies`, as a graph adapter does. The timer lives in memory, so after a restart only stored data says what is due, and the first tick picks it up.
5. Give the graph a graph adapter whose `adapt_graph_input` loads what the run needs, since a triggered run starts from an empty graph input. The `graph_input_schema` of the graph must accept an empty graph input.
6. Test the run trigger on fakes. `backend/tests/automated/test_run_triggers.py` runs `DiaryReviewRunTrigger`, which starts a review of the diary of an owner once they have written enough entries.

## What a triggered run is

A triggered run is an ordinary run. The run registry starts it, the run history saves it, its graph adapter adapts its graph input and graph output, and it counts toward `max_runs_in_progress`. It continues the thread of its graph that the owner used last, which the first triggered run creates, and the server cancels and saves it like any other run when it stops.

A run trigger has at most one run in progress per owner. A run that falls due while one is in progress starts at the next check: after the next run of `checked_after_graph_name` ends, or at the next tick. A run the run registry refuses, such as one past `max_runs_in_progress`, is logged and started at the next check too.

The server refuses to start when a run trigger names a graph it cannot run, when two run triggers start the same graph, or when the graph it starts refuses an empty graph input.
