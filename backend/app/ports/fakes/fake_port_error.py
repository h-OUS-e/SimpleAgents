"""Define the error of port data in a node input file that no fake port can load."""


class FakePortDataError(ValueError):
	"""Report port data under "$ports" in a node input file that is unknown or malformed."""
