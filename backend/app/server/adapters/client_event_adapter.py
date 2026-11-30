"""Turn client events into validated graph input."""

from typing import Any

from pydantic import ValidationError

from app.graphs.graph_definition import GraphDefinition
from app.server.events import RunCreateEvent


class ClientEventError(ValueError):
	"""Report a client event the server cannot act on."""


# Validate the graph input of a `run-create` client event against the graph it names
def validate_graph_input(
	run_create_event: RunCreateEvent, graph_definition: GraphDefinition
) -> dict[str, Any]:
	try:
		graph_input = graph_definition.graph_input_schema.model_validate(
			run_create_event.data.graph_input
		)
	except ValidationError as validation_error:
		raise ClientEventError(
			f"invalid graph_input for graph '{graph_definition.graph_name}': {validation_error}"
		) from validation_error

	return graph_input.model_dump()
