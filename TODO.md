# TODO

- [ ] Pause a run to ask the person a question, and resume it with a `run-resume` client event.
- [ ] Build steps 3 to 6 of `docs/storage-design.md`.
- [ ] Make a second run on a thread revise the article instead of starting over. The thread keeps its state in Postgres now, but the planner clears it.
- [ ] Generate frontend types for structured output schemas. `frontend/src/routes/article_outline.ts` is written by hand today.
- [ ] Give an agent a tool, put shared tools in `backend/app/tools/`, and add server events for tool calls.
