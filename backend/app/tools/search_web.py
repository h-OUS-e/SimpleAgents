"""Define the search_web tool, which searches the web through Tavily."""

import os
from typing import Any

from langchain_core.tools import BaseTool, tool
from tavily import AsyncTavilyClient

from app.settings import SearchWebSettings
from app.tools.tool_call_caption import ToolCallCaption, set_tool_call_captions

SEARCH_WEB_TOOL_NAME = "search_web"
TAVILY_API_KEY_NAME = "TAVILY_API_KEY"

# Lists the captions a search picks from when the model writes none
SEARCH_WEB_CAPTIONS = [
	ToolCallCaption(caption_text="Searching the web", caption_emoji="🔎"),
	ToolCallCaption(caption_text="Looking this up", caption_emoji="🌐"),
	ToolCallCaption(caption_text="Checking the facts", caption_emoji="📚"),
]


class MissingApiKeyError(RuntimeError):
	"""Report an API key that a tool needs and the environment does not hold."""


# Create the Tavily client, refusing a missing key because Tavily would search without one
def create_tavily_client() -> AsyncTavilyClient:
	tavily_api_key = os.getenv(TAVILY_API_KEY_NAME)
	if not tavily_api_key:
		raise MissingApiKeyError(
			f"{TAVILY_API_KEY_NAME} is not set. Add it to backend/.env, "
			f"since the {SEARCH_WEB_TOOL_NAME} tool needs it."
		)
	return AsyncTavilyClient(api_key=tavily_api_key)


# Describe one hit as the title, URL, and trimmed extract the agent reads
def build_hit_text(hit: dict[str, Any], max_extract_characters: int) -> str:
	extract = str(hit.get("content", ""))[:max_extract_characters].strip()
	return f"{hit['title']}\n{hit['url']}\n{extract}"


def create_search_web_tool(
	search_web_settings: SearchWebSettings, tavily_client: AsyncTavilyClient | None = None
) -> BaseTool:
	"""Create the search_web tool.

	Args:
		search_web_settings: How many hits to return, how deep to search, and how long
			an extract may be.
		tavily_client: The client that searches. Created from the API key when omitted.

	Returns:
		The tool, which returns the hits as text for the agent and as a tool artifact
		holding the title and URL of each hit.
	"""
	tavily_client = tavily_client or create_tavily_client()

	# Search the web, taking `tool_call_caption` only so the model can write one
	@tool(SEARCH_WEB_TOOL_NAME, parse_docstring=True, response_format="content_and_artifact")
	async def search_web(
		query: str, tool_call_caption: ToolCallCaption | None = None
	) -> tuple[str, dict[str, Any]]:
		"""Search the web and return the title, URL, and an extract of each hit.

		Use it for facts you are not sure of, such as recent events, figures, and names.

		Args:
			query: What to search for, worded the way you would type it into a search engine.
			tool_call_caption: A caption for the person watching, saying what this search is for.
		"""
		# Ask Tavily for the hits
		search_response = await tavily_client.search(
			query,
			max_results=search_web_settings.search_web_max_hits,
			search_depth=search_web_settings.search_web_depth,
		)
		hits = search_response["results"]

		# Return the hits as text for the agent and as a tool artifact for the frontend
		hit_texts = [
			build_hit_text(hit, search_web_settings.search_web_max_extract_characters)
			for hit in hits
		]
		tool_artifact = {"hits": [{"title": hit["title"], "url": hit["url"]} for hit in hits]}
		return "\n\n".join(hit_texts) or "No hits.", tool_artifact

	set_tool_call_captions(search_web, SEARCH_WEB_CAPTIONS)
	return search_web
