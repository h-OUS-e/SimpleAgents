# TODO

- [ ] Run the `article` graph against a real model. Every test so far uses a fake chat model, so the planner prompt, the writer prompt and both structured output strategies are unproven on a real one.
- [ ] Pause a run to ask the person a question, and resume it with a `run-resume` client event.
- [ ] Add a SQLite checkpointer option to `config.py`, and make a second run on a thread revise the article instead of starting over.
- [ ] Generate frontend types for structured output schemas. `frontend/src/routes/article_outline.ts` is written by hand today.
- [ ] Give an agent a tool, put shared tools in `backend/app/tools/`, and add server events for tool calls.
