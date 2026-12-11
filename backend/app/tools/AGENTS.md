# Tools

Steps for adding a tool, which is a function an agent can call while it works.

## Add a tool

1. Create `backend/app/tools/<tool_name>.py` when any graph can use the tool, or `backend/app/graphs/<graph_name>/tools/<tool_name>.py` when only one graph does.
2. Write a `create_<tool_name>_tool` function that takes its settings and whatever the tool reaches outside the server, such as an API client, so a test can pass a fake. Settings of the tool go in a `[tools.<tool_name>]` table of `backend/config.toml` and a section model in `backend/app/settings.py`, as `SearchWebSettings` shows.
3. Return a tool artifact with `response_format="content_and_artifact"` when the frontend should show what the tool found. The tool artifact must be a dict that can be sent as JSON.
4. Call `set_tool_call_captions` with the captions a tool call picks from. Add a `tool_call_caption: ToolCallCaption | None = None` argument when the model may write a caption of its own, which costs a few output tokens on every call.
5. Give the tool to its agent together with `tool_error_middleware` and `create_tool_call_limit_middlewares`, and pass every tool of the graph to `create_stream_transformers`.
6. Set how often the agent may call each of its tools with `max_tool_calls` in its table of `backend/config.toml`, or let it take `default_max_tool_calls`.

Say when to use a tool in the description of the tool itself, not by naming the tool in a system prompt, so a prompt never refers to a tool that is disabled or renamed.

`backend/app/tools/search_web.py` and the planner agent show all six steps. On the frontend, the tool calls of a task are in `task.tool_calls`. `RunActivity` lists them with their captions, and its `tool_artifact` snippet shows what a finished tool call returned.

## Server events of a tool call

One tool call produces these server events, in this order:

```
field-start / field-delta / field-finish   the model writes the tool input
tool-start                                 the tool begins executing
tool-finish  or  tool-error
```
