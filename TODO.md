# TODO

- [ ] Pause a run to ask the person a question, and resume it with a `run-resume` client event. A paused run must keep its checkpoints, so the checkpoint policy of its graph applies only once it ends.
- [ ] Add a `Dockerfile` for the backend, so it runs the same on any server. It must run as one instance, since runs live in its memory.
- [ ] Build the postcard graph, the first graph that saves files and searches similar images through ports.
- [ ] Make a second run on a thread revise the article instead of starting over. The thread keeps its state in Postgres now, but the planner clears it.
- [ ] Generate frontend types for structured output schemas. `frontend/src/routes/article_outline.ts` is written by hand today.
- [ ] Give an agent a tool, put shared tools in `backend/app/tools/`, and add server events for tool calls.
