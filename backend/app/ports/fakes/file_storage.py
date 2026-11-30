"""Keep the files of one run in memory, as the fake of the file storage port."""

from pathlib import Path
from typing import Any, Self
from uuid import UUID, uuid7

from pydantic import BaseModel, ConfigDict, ValidationError

from app.ports.fakes.fake_port_error import FakePortDataError
from app.ports.file_storage import FileContent, MissingFileError


class FakeFileData(BaseModel):
	"""Name one file that starts in the fake file storage, and the file that holds its bytes."""

	model_config = ConfigDict(extra="forbid")

	file_id: UUID
	content_type: str
	# Holds the path of the bytes, relative to the folder of the node input file
	file_path: Path


class FakeFileStorageData(BaseModel):
	model_config = ConfigDict(extra="forbid")

	files: list[FakeFileData] = []


class FakeFileStorage:
	"""Save and read files in memory, for `scripts.run_node` and the tests that run one node.

	It starts with the files the node input file names, and records every file the node
	saves so the script can print them.
	"""

	def __init__(self, files: dict[UUID, FileContent] | None = None) -> None:
		self._files = dict(files or {})
		self._saved_files: list[dict[str, Any]] = []

	@classmethod
	def load_port(cls, port_data: Any, node_input_folder: Path) -> Self:
		"""Create the file storage from its entry under "$ports" in a node input file.

		Args:
			port_data: The entry, which lists the files the storage starts with.
			node_input_folder: The folder the file paths of the entry are relative to.

		Returns:
			The file storage, holding the bytes of every listed file.

		Raises:
			FakePortDataError: The entry is not shaped as `FakeFileStorageData`, or a listed
				file cannot be read.
		"""
		try:
			file_storage_data = FakeFileStorageData.model_validate(port_data)
		except ValidationError as validation_error:
			raise FakePortDataError(
				f"the file_storage entry is not valid: {validation_error}"
			) from validation_error

		# Read the bytes of every listed file from its path
		files: dict[UUID, FileContent] = {}
		for file_data in file_storage_data.files:
			file_path = node_input_folder / file_data.file_path
			if not file_path.is_file():
				raise FakePortDataError(f"the file of file_id '{file_data.file_id}' is not found")
			files[file_data.file_id] = FileContent(
				file_bytes=file_path.read_bytes(), content_type=file_data.content_type
			)
		return cls(files)

	async def save_file(
		self, file_bytes: bytes, content_type: str, file_name: str | None = None
	) -> UUID:
		file_id = uuid7()
		self._files[file_id] = FileContent(file_bytes=file_bytes, content_type=content_type)
		self._saved_files.append(
			{
				"file_id": str(file_id),
				"content_type": content_type,
				"byte_size": len(file_bytes),
				"file_name": file_name,
			}
		)
		return file_id

	async def read_file(self, file_id: UUID) -> FileContent:
		file_content = self._files.get(file_id)
		if file_content is None:
			raise MissingFileError(f"no file with file_id '{file_id}'")
		return file_content

	# Describe every file the node saved, in the order it saved them
	def describe_saved_data(self) -> dict[str, Any]:
		return {"saved_files": list(self._saved_files)}
