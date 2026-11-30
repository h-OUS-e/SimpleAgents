"""List the fake of every port, and build a run context of fake ports from a node input file."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol, Self

from app.graphs.run_context import RunContext
from app.ports.fakes.fake_port_error import FakePortDataError
from app.ports.fakes.file_storage import FakeFileStorage
from app.ports.missing_port import MissingPortError


class FakePort(Protocol):
	"""Give a node a port that keeps its data in memory, loaded from a node input file."""

	@classmethod
	def load_port(cls, port_data: Any, node_input_folder: Path) -> Self:
		"""Create the fake port from its entry under "$ports" in a node input file.

		Args:
			port_data: The entry of the port, shaped however the fake port reads it.
			node_input_folder: The folder that paths in the entry are relative to.

		Returns:
			The fake port, holding the data the entry gives.

		Raises:
			FakePortDataError: The entry cannot be loaded.
		"""
		...

	# Describe what the node saved through the port, as data the script prints as JSON
	def describe_saved_data(self) -> dict[str, Any]: ...


# Holds the fake of every port, keyed by the name of its field in the run context
FAKE_PORTS: dict[str, type[FakePort]] = {
	"file_storage": FakeFileStorage,
}


class MissingPort:
	"""Stand in for a port the node input file gave no data for, and stop the node that reads it.

	Every method of the port exists, so a type check of the run context passes, and calling
	any of them raises `MissingPortError` naming the port and the node input file.
	"""

	def __init__(self, port_name: str, node_input_path: Path) -> None:
		self._port_name = port_name
		self._node_input_path = node_input_path

	# Return a method that raises, for any public name the port might have
	def __getattr__(self, attribute_name: str) -> Callable[..., Any]:
		if attribute_name.startswith("_"):
			raise AttributeError(attribute_name)

		def raise_missing_port_error(*arguments: Any, **keyword_arguments: Any) -> Any:
			raise MissingPortError(
				f"The node read the port '{self._port_name}', but {self._node_input_path} "
				f'gives it no data. Add an entry for it under "$ports" in that file.'
			)

		return raise_missing_port_error


def build_fake_run_context(
	port_data_by_port_name: Mapping[str, Any], node_input_path: Path
) -> RunContext:
	"""Build a run context whose ports are fakes loaded from the "$ports" key of a node input file.

	Args:
		port_data_by_port_name: The "$ports" entry of the node input file, keyed by port name.
		node_input_path: The node input file, which names the port data and anchors its paths.

	Returns:
		The run context. A port the file gives no data for is a `MissingPort`.

	Raises:
		FakePortDataError: The file names a port that has no fake, or gives data its fake
			cannot load. The message names the port and the file.
	"""
	# Refuse a port name that has no fake, which is likely misspelled
	unknown_port_names = sorted(set(port_data_by_port_name) - set(FAKE_PORTS))
	if unknown_port_names:
		raise FakePortDataError(
			f'{node_input_path} names the port "{unknown_port_names[0]}" under "$ports", '
			f"which has no fake. The ports are: {', '.join(FAKE_PORTS)}."
		)

	# Load each port the file gives data for, and stand in for every other one
	ports: dict[str, Any] = {}
	for port_name, fake_port_type in FAKE_PORTS.items():
		if port_name not in port_data_by_port_name:
			ports[port_name] = MissingPort(port_name, node_input_path)
			continue
		try:
			ports[port_name] = fake_port_type.load_port(
				port_data_by_port_name[port_name], node_input_path.parent
			)
		except FakePortDataError as fake_port_data_error:
			raise FakePortDataError(
				f'{node_input_path}, port "{port_name}": {fake_port_data_error}'
			) from fake_port_data_error

	return RunContext(**ports)


# Describe what the node saved through each fake port of the run context, keyed by port name
def describe_fake_saved_data(run_context: RunContext) -> dict[str, Any]:
	return {
		port_name: port.describe_saved_data()
		for port_name, fake_port_type in FAKE_PORTS.items()
		if isinstance(port := getattr(run_context, port_name), fake_port_type)
	}
