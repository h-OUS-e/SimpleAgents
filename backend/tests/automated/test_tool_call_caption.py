from typing import Any

import pytest

from app.tools.tool_call_caption import ToolCallCaption, choose_tool_call_caption

TOOL_CALL_CAPTIONS = [
	ToolCallCaption(caption_text="Searching the web", caption_emoji="\U0001f50e"),
	ToolCallCaption(caption_text="Looking this up"),
]


def test_the_caption_the_model_wrote_wins_over_the_captions_to_pick_from():
	tool_input = {
		"query": "rain",
		"tool_call_caption": {
			"caption_text": "Checking rain records",
			"caption_emoji": "\U0001f327",
		},
	}

	tool_call_caption = choose_tool_call_caption(tool_input, TOOL_CALL_CAPTIONS)

	assert tool_call_caption == ToolCallCaption(
		caption_text="Checking rain records", caption_emoji="\U0001f327"
	)


@pytest.mark.parametrize(
	"written_caption",
	[
		None,
		{"caption_text": "   "},
		{"caption_emoji": "\U0001f327"},
		{"caption_text": "Checking rain", "caption_color": "blue"},
		"Checking rain",
	],
)
def test_a_caption_is_picked_when_the_model_wrote_no_usable_one(written_caption: Any):
	tool_input = {"query": "rain", "tool_call_caption": written_caption}

	tool_call_caption = choose_tool_call_caption(tool_input, TOOL_CALL_CAPTIONS)

	assert tool_call_caption in TOOL_CALL_CAPTIONS


def test_a_tool_call_without_either_source_has_no_caption():
	assert choose_tool_call_caption({"query": "rain"}, []) is None
