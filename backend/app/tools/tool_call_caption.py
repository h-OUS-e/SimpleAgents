"""Define the tool call caption and the two places a tool call gets one from."""

import random
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

# Names the tool argument a model fills in to write the caption of its own tool call
TOOL_CALL_CAPTION_ARGUMENT = "tool_call_caption"

# Names the tool metadata entry that lists the captions a tool call picks from
_TOOL_CALL_CAPTIONS_METADATA_KEY = "tool_call_captions"


class ToolCallCaption(BaseModel):
	# Mark fields with defaults as required in the exported schema, since they are always sent
	model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)

	caption_text: str = Field(
		description="A few words that tell the person watching what this tool call is doing."
	)
	caption_emoji: str | None = Field(default=None, description="One emoji that fits the caption.")


# Attach the captions a call to this tool picks from when the model writes none
def set_tool_call_captions(tool: BaseTool, tool_call_captions: Sequence[ToolCallCaption]) -> None:
	tool.metadata = {
		**(tool.metadata or {}),
		_TOOL_CALL_CAPTIONS_METADATA_KEY: [
			tool_call_caption.model_dump() for tool_call_caption in tool_call_captions
		],
	}


# Return the captions attached to this tool, or an empty list when it has none
def read_tool_call_captions(tool: BaseTool) -> list[ToolCallCaption]:
	tool_call_captions = (tool.metadata or {}).get(_TOOL_CALL_CAPTIONS_METADATA_KEY, [])
	return [
		ToolCallCaption.model_validate(tool_call_caption)
		for tool_call_caption in tool_call_captions
	]


# Return the caption the model wrote in this tool input, or None when it wrote no usable one
def read_written_tool_call_caption(tool_input: Mapping[str, Any]) -> ToolCallCaption | None:
	written_caption = tool_input.get(TOOL_CALL_CAPTION_ARGUMENT)
	if written_caption is None:
		return None

	# Treat a caption that breaks the schema as missing, since the tool input is not validated yet
	try:
		tool_call_caption = ToolCallCaption.model_validate(written_caption)
	except ValidationError:
		return None

	return tool_call_caption if tool_call_caption.caption_text.strip() else None


# Return the caption of one tool call: the one the model wrote, else one picked from the list
def choose_tool_call_caption(
	tool_input: Mapping[str, Any], tool_call_captions: Sequence[ToolCallCaption]
) -> ToolCallCaption | None:
	written_tool_call_caption = read_written_tool_call_caption(tool_input)
	if written_tool_call_caption is not None:
		return written_tool_call_caption
	return random.choice(tool_call_captions) if tool_call_captions else None
