"""Write the JSON Schema of every client event and server event for the frontend.

Run from the `backend/` folder with `uv run python -m scripts.export_event_schema`.
The frontend turns the schema into TypeScript types with `npm run generate:events`.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.server.events import ClientEvent, ServerEvent

EVENT_SCHEMA_PATH = (
	Path(__file__).resolve().parents[2]
	/ "frontend"
	/ "src"
	/ "lib"
	/ "events"
	/ "event_schema.json"
)


# Build one schema that names the client event and server event unions next to their models
def build_event_schema() -> dict[str, Any]:
	definitions: dict[str, Any] = {}

	# Collect the models of both unions, then add each union as a named definition
	for union_name, union in (("ClientEvent", ClientEvent), ("ServerEvent", ServerEvent)):
		union_schema = TypeAdapter(union).json_schema(
			ref_template="#/definitions/{model}", mode="serialization"
		)
		definitions.update(union_schema.pop("$defs"))
		definitions[union_name] = union_schema

	# Drop the title of every property, which would otherwise become a type alias of its own
	for definition in definitions.values():
		for property_schema in definition.get("properties", {}).values():
			property_schema.pop("title", None)

	return {
		"$schema": "http://json-schema.org/draft-07/schema#",
		"title": "Events",
		"definitions": definitions,
	}


if __name__ == "__main__":
	EVENT_SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
	EVENT_SCHEMA_PATH.write_text(
		json.dumps(build_event_schema(), indent="\t") + "\n", encoding="utf-8"
	)
	print(f"wrote {EVENT_SCHEMA_PATH}")
