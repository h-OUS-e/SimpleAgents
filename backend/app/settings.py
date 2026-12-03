"""Load the settings of the backend from a TOML file into a validated settings model.

API keys and addresses that differ between machines live in `.env` and never in the settings.
"""

import tomllib
from collections.abc import Collection
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

# Names the settings file the backend loads unless the caller names another
DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parents[1] / "config.toml"


class SettingsError(ValueError):
	"""Report a settings file that is missing, is not TOML, or holds a broken setting."""


class SettingsSection(BaseModel):
	"""Refuse a setting the section does not declare or a value of the wrong type."""

	model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# ------------------------------------------------------------------
# Agents and graphs
# ------------------------------------------------------------------


class AgentSettings(SettingsSection):
	"""Hold the model and the tool call limit one agent runs with."""

	# Names the chat model as `provider:model`
	model: str
	# Caps how often the agent may call each of its tools in one run
	max_tool_calls: int


class AgentSettingsOverride(SettingsSection):
	"""Hold the settings of one agent that replace the defaults, each None to keep its default."""

	model: str | None = None
	max_tool_calls: int | None = None


# Names whether a graph keeps checkpoints, and which of them stay when a run ends
CheckpointPolicy = Literal["off", "delete", "keep_latest", "keep_all"]


class GraphSettings(SettingsSection):
	# Holds the checkpoint policy of the graph, or None to take the default
	checkpoints: CheckpointPolicy | None = None
	# Holds the settings each agent overrides, keyed by agent name
	agents: dict[str, AgentSettingsOverride] = {}


# ------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------


class SearchWebSettings(SettingsSection):
	search_web_max_hits: int
	search_web_depth: Literal["basic", "advanced"]
	search_web_max_extract_characters: int


class ToolSettings(SettingsSection):
	search_web: SearchWebSettings


# ------------------------------------------------------------------
# Server
# ------------------------------------------------------------------


class RunSettings(SettingsSection):
	max_runs_in_progress: int
	finished_run_retention_seconds: float
	max_listed_threads: int
	max_listed_runs: int
	# Holds how long the timer waits between asking every run trigger for the owners with a run due
	run_trigger_timer_interval_seconds: float


class FileSettings(SettingsSection):
	file_bucket_name: str
	file_bucket_connect_timeout_seconds: float
	max_uploaded_file_bytes: int
	uploaded_file_content_types: list[str]
	file_link_seconds: int
	max_listed_files: int
	embedded_file_content_types: list[str]
	file_embedding_model: str
	max_similar_files: int
	max_files_embedded_per_pass: int


class FrontendSettings(SettingsSection):
	frontend_origins: list[str]


class DatabaseSettings(SettingsSection):
	database_connection_pool_min_size: int
	database_connection_pool_max_size: int
	database_open_timeout_seconds: float


# ------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------


class Settings(SettingsSection):
	"""Hold every setting of the backend, one section per table of the settings file."""

	default_model: str
	default_max_tool_calls: int
	default_checkpoints: CheckpointPolicy
	# Holds the settings of each graph that overrides a default, keyed by graph name
	graphs: dict[str, GraphSettings] = {}
	tools: ToolSettings
	runs: RunSettings
	files: FileSettings
	frontend: FrontendSettings
	database: DatabaseSettings

	# Return the settings of an agent, taking the default for each setting it does not override
	def read_agent_settings(self, graph_name: str, agent_name: str) -> AgentSettings:
		graph_settings = self.graphs.get(graph_name, GraphSettings())
		agent_settings_override = graph_settings.agents.get(agent_name, AgentSettingsOverride())

		return AgentSettings(
			model=agent_settings_override.model or self.default_model,
			max_tool_calls=(
				self.default_max_tool_calls
				if agent_settings_override.max_tool_calls is None
				else agent_settings_override.max_tool_calls
			),
		)

	# Return the checkpoint policy of a graph, taking the default when the graph names none
	def read_checkpoint_policy(self, graph_name: str) -> CheckpointPolicy:
		graph_settings = self.graphs.get(graph_name, GraphSettings())
		return graph_settings.checkpoints or self.default_checkpoints

	# Refuse the settings of a graph the server cannot run, since its name is likely misspelled
	def check_graph_names(self, graph_names: Collection[str]) -> None:
		unknown_graph_names = sorted(set(self.graphs) - set(graph_names))
		if unknown_graph_names:
			raise SettingsError(
				f"[graphs.{unknown_graph_names[0]}] names no graph the server can run. "
				f"The graphs are: {', '.join(sorted(graph_names))}."
			)


# Describe each setting that failed validation as its dotted path and the reason
def describe_validation_error(validation_error: ValidationError) -> str:
	return "\n".join(
		f"  {'.'.join(str(location) for location in error['loc'])}: {error['msg']}"
		for error in validation_error.errors()
	)


def load_settings(settings_path: Path = DEFAULT_SETTINGS_PATH) -> Settings:
	"""Read a settings file and validate every setting in it.

	Args:
		settings_path: The TOML file to read. `backend/config.toml` when omitted.

	Returns:
		The settings, which never change once loaded.

	Raises:
		SettingsError: The file is missing or is not TOML, or a setting is missing, unknown,
			or of the wrong type. The message names the file and each such setting.
	"""
	# Read the file, refusing one that is missing or is not TOML
	try:
		with settings_path.open("rb") as settings_file:
			settings_values = tomllib.load(settings_file)
	except FileNotFoundError as error:
		raise SettingsError(f"The settings file {settings_path} does not exist.") from error
	except tomllib.TOMLDecodeError as error:
		raise SettingsError(f"The settings file {settings_path} is not TOML: {error}") from error

	# Validate every setting, naming each one that is missing, unknown, or mistyped
	try:
		return Settings.model_validate(settings_values)
	except ValidationError as validation_error:
		raise SettingsError(
			f"The settings file {settings_path} has settings that are missing, unknown, "
			f"or mistyped:\n{describe_validation_error(validation_error)}"
		) from validation_error
