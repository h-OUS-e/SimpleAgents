# Tool input streams as field events

The arguments a model writes for a tool call reach the frontend as the same `field-start`, `field-delta` and `field-finish` events that carry structured output, with `tool_call_id` and `tool_name` set on them. `tool-start` is emitted later, when the tool begins executing, and carries the complete tool input. A provider streams tool input as pieces of JSON text, which is what the field parser already reads for structured output under the tool strategy, so one parser serves both.

## Considered Options

- **A `tool-delta` event that carries pieces of the tool input**: rejected because the frontend would need a second way to rebuild a JSON value from pieces, next to the field tree it already has. It would also spend the word `delta` on input, and LangGraph uses `tool-output-delta` for progress a tool reports while it executes.
- **Emit `tool-start` when the model begins writing the call**: rejected because `tool-start` could then no longer hold the complete tool input, and a tool call can be written without ever executing.
- **No streaming of tool input**: enough for a web search, whose query is a few words. Rejected because an image prompt or a whole document takes seconds to write, and the frontend would show nothing for that time.

## Consequences

- A tool call can have field events and no tool events. This happens when the tool call limit blocks it, so the frontend marks such a call as not executed once its task finishes.
- A caption the model writes is one of the arguments. It arrives as field events while it is written, and again in `tool-start`, which leaves it out of `tool_input`.
- Malformed tool input ends the run with a `FieldParserError`, as malformed structured output does.
- `tool-delta` stays free for tool progress. LangGraph already emits `tool-output-delta` on its `tools` stream mode, and `ToolTransformer` is where it would become a server event.
