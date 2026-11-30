"""Define the error a node meets when its run context holds no data for a port it reads."""


class MissingPortError(RuntimeError):
	"""Stop a node that reads a port its run context was given no data for.

	Middleware lets this error through to the graph, so a tool that reads the missing port
	stops the node instead of handing the error to the model as text.
	"""
