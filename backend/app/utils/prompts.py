"""Read the prompt file that sits next to an agent."""

from pathlib import Path


# Return the text of `prompt.md` from the folder of the given agent file
def read_agent_prompt(agent_file_path: str) -> str:
	return Path(agent_file_path).with_name("prompt.md").read_text(encoding="utf-8").strip()
