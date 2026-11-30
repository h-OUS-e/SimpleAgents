from typing import Any

import pytest
from langchain_core.messages import ToolMessage

from app.settings import SearchWebSettings
from app.tools.search_web import (
	SEARCH_WEB_CAPTIONS,
	SEARCH_WEB_TOOL_NAME,
	TAVILY_API_KEY_NAME,
	MissingApiKeyError,
	create_search_web_tool,
)
from app.tools.tool_call_caption import TOOL_CALL_CAPTION_ARGUMENT, read_tool_call_captions
from tests.automated.default_settings import DEFAULT_SETTINGS
from tests.automated.fake_tavily_client import (
	SEARCH_HITS,
	FakeTavilyClient,
	create_fake_search_web_tool,
)

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Call the tool the way an agent does, so it answers with a tool message
async def call_search_web(
	tavily_client: FakeTavilyClient,
	search_web_settings: SearchWebSettings = DEFAULT_SETTINGS.tools.search_web,
	**tool_input: Any,
) -> ToolMessage:
	search_web_tool = create_fake_search_web_tool(tavily_client, search_web_settings)
	return await search_web_tool.ainvoke(
		{"type": "tool_call", "id": "call-1", "name": SEARCH_WEB_TOOL_NAME, "args": tool_input}
	)


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


async def test_returns_the_hits_as_text_and_as_a_tool_artifact():
	tool_message = await call_search_web(FakeTavilyClient(), query="rain records")

	assert tool_message.content == (
		"Rainfall records\nhttps://example.com/rainfall\n"
		"The wettest night on record was in 1998.\n\n"
		"Storm drains\nhttps://example.com/drains\n"
		"Storm drains fill within minutes of a short storm."
	)
	assert tool_message.artifact == {
		"hits": [
			{"title": "Rainfall records", "url": "https://example.com/rainfall"},
			{"title": "Storm drains", "url": "https://example.com/drains"},
		]
	}


async def test_searches_with_the_search_web_settings():
	search_web_settings = DEFAULT_SETTINGS.tools.search_web.model_copy(
		update={"search_web_max_hits": 2, "search_web_depth": "basic"}
	)
	tavily_client = FakeTavilyClient()

	await call_search_web(tavily_client, search_web_settings, query="rain records")

	assert tavily_client.searches == [
		{"query": "rain records", "max_results": 2, "search_depth": "basic"}
	]


async def test_trims_each_extract_to_the_character_limit():
	search_web_settings = DEFAULT_SETTINGS.tools.search_web.model_copy(
		update={"search_web_max_extract_characters": 11}
	)

	tool_message = await call_search_web(
		FakeTavilyClient(SEARCH_HITS[:1]), search_web_settings, query="rain"
	)

	assert tool_message.content == "Rainfall records\nhttps://example.com/rainfall\nThe wettest"


async def test_a_search_without_hits_says_so_and_returns_an_empty_tool_artifact():
	tool_message = await call_search_web(FakeTavilyClient(hits=[]), query="rain records")

	assert tool_message.content == "No hits."
	assert tool_message.artifact == {"hits": []}


async def test_a_caption_the_model_wrote_does_not_reach_the_search():
	tavily_client = FakeTavilyClient()

	await call_search_web(
		tavily_client, query="rain records", tool_call_caption={"caption_text": "Checking rain"}
	)

	assert tavily_client.searches[0]["query"] == "rain records"
	assert TOOL_CALL_CAPTION_ARGUMENT not in tavily_client.searches[0]


def test_declares_the_caption_argument_and_the_captions_to_pick_from():
	search_web_tool = create_fake_search_web_tool()

	assert TOOL_CALL_CAPTION_ARGUMENT in search_web_tool.args
	assert search_web_tool.get_input_schema().model_json_schema()["required"] == ["query"]
	assert read_tool_call_captions(search_web_tool) == SEARCH_WEB_CAPTIONS


def test_refuses_to_be_created_without_the_api_key(monkeypatch: pytest.MonkeyPatch):
	monkeypatch.delenv(TAVILY_API_KEY_NAME, raising=False)

	with pytest.raises(MissingApiKeyError, match=TAVILY_API_KEY_NAME):
		create_search_web_tool(DEFAULT_SETTINGS.tools.search_web)
