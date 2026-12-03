"""Load settings files, refuse broken ones, and read the settings of each agent."""

from pathlib import Path

import pytest

from app.settings import (
	DEFAULT_SETTINGS_PATH,
	AgentSettings,
	AgentSettingsOverride,
	GraphSettings,
	SettingsError,
	load_settings,
)
from tests.automated.default_settings import DEFAULT_SETTINGS

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Write a copy of config.toml with one piece of text replaced, and return its path
def write_changed_settings_file(tmp_path: Path, replaced_text: str, replacing_text: str) -> Path:
	settings_text = DEFAULT_SETTINGS_PATH.read_text(encoding="utf-8")
	assert replaced_text in settings_text

	settings_path = tmp_path / "config.toml"
	settings_path.write_text(settings_text.replace(replaced_text, replacing_text), encoding="utf-8")
	return settings_path


# ------------------------------------------------------------------
# Loading
# ------------------------------------------------------------------


def test_loads_the_settings_file_of_the_backend():
	settings = load_settings()

	assert settings == DEFAULT_SETTINGS
	assert settings.graphs["article"].agents["writer"].model is not None


def test_loads_a_settings_file_at_another_path(tmp_path: Path):
	settings_path = write_changed_settings_file(
		tmp_path, "max_listed_runs = 50", "max_listed_runs = 7"
	)

	assert load_settings(settings_path).runs.max_listed_runs == 7


def test_refuses_a_missing_setting_and_names_it(tmp_path: Path):
	settings_path = write_changed_settings_file(tmp_path, "max_listed_files = 100\n", "")

	with pytest.raises(SettingsError, match=r"files\.max_listed_files: Field required"):
		load_settings(settings_path)


def test_refuses_a_misspelled_setting_and_names_it(tmp_path: Path):
	settings_path = write_changed_settings_file(
		tmp_path, "max_listed_files = 100", "max_listed_file = 100"
	)

	with pytest.raises(SettingsError, match=r"files\.max_listed_file: Extra inputs"):
		load_settings(settings_path)


def test_refuses_a_setting_of_the_wrong_type_and_names_it(tmp_path: Path):
	settings_path = write_changed_settings_file(
		tmp_path, "max_listed_runs = 50", 'max_listed_runs = "50"'
	)

	with pytest.raises(SettingsError, match=r"runs\.max_listed_runs"):
		load_settings(settings_path)


def test_refuses_a_settings_file_that_does_not_exist(tmp_path: Path):
	with pytest.raises(SettingsError, match="does not exist"):
		load_settings(tmp_path / "missing.toml")


def test_refuses_a_settings_file_that_is_not_toml(tmp_path: Path):
	settings_path = write_changed_settings_file(tmp_path, "[runs]", "[runs")

	with pytest.raises(SettingsError, match="is not TOML"):
		load_settings(settings_path)


# ------------------------------------------------------------------
# Agents and graphs
# ------------------------------------------------------------------


def test_an_agent_takes_each_setting_it_overrides():
	settings = DEFAULT_SETTINGS.model_copy(
		update={
			"graphs": {
				"article": GraphSettings(
					agents={
						"planner": AgentSettingsOverride(model="anthropic:fake", max_tool_calls=0)
					}
				)
			}
		}
	)

	assert settings.read_agent_settings("article", "planner") == AgentSettings(
		model="anthropic:fake", max_tool_calls=0
	)


def test_an_agent_takes_the_default_for_each_setting_it_does_not_override():
	settings = DEFAULT_SETTINGS.model_copy(update={"graphs": {}})

	assert settings.read_agent_settings("article", "planner") == AgentSettings(
		model=DEFAULT_SETTINGS.default_model,
		max_tool_calls=DEFAULT_SETTINGS.default_max_tool_calls,
	)


def test_refuses_the_settings_of_a_graph_the_server_cannot_run():
	settings = DEFAULT_SETTINGS.model_copy(update={"graphs": {"artcle": GraphSettings()}})

	with pytest.raises(SettingsError, match=r"\[graphs\.artcle\]"):
		settings.check_graph_names(["article"])


def test_a_graph_takes_its_own_checkpoint_policy():
	settings = DEFAULT_SETTINGS.model_copy(
		update={
			"default_checkpoints": "keep_all",
			"graphs": {"article": GraphSettings(checkpoints="off")},
		}
	)

	assert settings.read_checkpoint_policy("article") == "off"


def test_a_graph_without_a_checkpoint_policy_takes_the_default():
	settings = DEFAULT_SETTINGS.model_copy(update={"default_checkpoints": "delete", "graphs": {}})

	assert settings.read_checkpoint_policy("article") == "delete"


def test_refuses_an_unknown_checkpoint_policy_and_names_it(tmp_path: Path):
	settings_path = write_changed_settings_file(
		tmp_path, 'default_checkpoints = "keep_latest"', 'default_checkpoints = "keep_some"'
	)

	with pytest.raises(SettingsError, match="default_checkpoints"):
		load_settings(settings_path)
