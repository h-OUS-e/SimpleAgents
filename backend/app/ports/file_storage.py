"""Define the file storage port, through which a graph saves and reads files during a run."""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID


@dataclass(frozen=True)
class FileContent:
	file_bytes: bytes
	content_type: str


class MissingFileError(LookupError):
	"""Report a file id for which the owner of the run has no file."""


# Let the port be checked at run time, which a tool that takes the run context requires
@runtime_checkable
class FileStorage(Protocol):
	"""Save and read the files of the owner of one run.

	A file storage only adds files. It never changes or deletes one, so a node that runs
	again after a checkpoint leaves at most a file nobody refers to.
	"""

	async def save_file(
		self, file_bytes: bytes, content_type: str, file_name: str | None = None
	) -> UUID:
		"""Save a new file for the owner of the run.

		Args:
			file_bytes: The bytes of the file.
			content_type: The media type of the bytes, such as `image/png`.
			file_name: A name to show for the file. The file has none when omitted.

		Returns:
			The id of the saved file, which is what graph state and graph output carry.
		"""
		...

	async def read_file(self, file_id: UUID) -> FileContent:
		"""Read a file of the owner of the run.

		Args:
			file_id: The id of the file to read.

		Returns:
			The bytes of the file and their content type.

		Raises:
			MissingFileError: The owner of the run has no file with this id.
		"""
		...
