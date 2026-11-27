# Own single-pass field parser for structured output

Field events come from a parser we write ourselves instead of a library. It reads each character of the model's JSON once, emits `field-start` with the field path and field kind, emits a field delta for string content before the closing quote arrives, emits `field-finish` for every field including lists and objects, and raises on malformed output. It has no dependency on LangGraph, so it is tested with plain strings.

## Considered Options

Surveyed in November 2026. No maintained Python library met all three needs: single pass, string content before the string closes, and path-aware start and finish events.

| Library | String content before close | Pass | Path aware |
|---|---|---|---|
| ijson 3.6.0 | No, declined by the maintainer | Single | Yes |
| json-stream 2.5.5 | No | Single | Yes |
| jiter 0.19.0 | Yes, as a whole-document copy | Reparses the full text each call | No |
| partial-json-parser 0.2.1.1 | Yes, as a whole-document copy | Reparses the full text each call | No |
| pydantic 2.14 partial validation | Yes, as a whole-document copy, experimental | Reparses the full text each call | No |
| langchain-core `parse_partial_json` | Yes, as a whole-document copy | Reparses the full text each call | No |
| langdiff 0.2.0 | Yes, as deltas | Reparses the full text each push | By schema |
| jsoncurrent 0.3.0 | Yes, as deltas | Single | Yes |

`jsoncurrent` is the closest match and a workable reference design. It was rejected because it has no start event stating the field kind, emits no finish for plain values inside lists, silently ignores malformed input, and had 5 commits at the time of the survey.

## Consequences

- Escape sequences split across two pieces of model output, including `\uXXXX` surrogate pairs, are our responsibility and need direct tests.
- Reconsider this decision if `ijson` or `json-stream` adds string content before close.
