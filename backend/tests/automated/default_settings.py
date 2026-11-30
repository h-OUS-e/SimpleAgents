"""Load the settings of `config.toml` once for every test, and copy them with changes."""

from typing import Any

from app.settings import Settings, load_settings

# Holds the settings the server loads, which a test copies to change some of them
DEFAULT_SETTINGS = load_settings()


# Return a validated copy of the default settings with some settings of one section replaced
def replace_section_settings(section_name: str, **section_updates: Any) -> Settings:
	settings_values = DEFAULT_SETTINGS.model_dump()
	settings_values[section_name] = {**settings_values[section_name], **section_updates}
	return Settings.model_validate(settings_values)
