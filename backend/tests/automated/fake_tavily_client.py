"""Provide a Tavily client that returns scripted hits, so tests never search the web."""

from typing import Any

from langchain_core.tools import BaseTool

from app.settings import SearchWebSettings
from app.tools.search_web import create_search_web_tool
from tests.automated.default_settings import DEFAULT_SETTINGS

SEARCH_HITS = [
	{
		"title": "Rainfall records",
		"url": "https://example.com/rainfall",
		"content": "The wettest night on record was in 1998.",
	},
	{
		"title": "Storm drains",
		"url": "https://example.com/drains",
		"content": "Storm drains fill within minutes of a short storm.",
	},
]


class FakeTavilyClient:
	"""Return the scripted hits for every search, or raise the scripted error."""

	def __init__(
		self, hits: list[dict[str, Any]] | None = None, error: Exception | None = None
	) -> None:
		self._hits = SEARCH_HITS if hits is None else hits
		self._error = error
		# Records the query and the settings of every search
		self.searches: list[dict[str, Any]] = []

	async def search(self, query: str, **search_settings: Any) -> dict[str, Any]:
		self.searches.append({"query": query, **search_settings})
		if self._error is not None:
			raise self._error
		return {"query": query, "results": self._hits}


# Create a search_web tool that searches with a fake Tavily client
def create_fake_search_web_tool(
	tavily_client: FakeTavilyClient | None = None,
	search_web_settings: SearchWebSettings = DEFAULT_SETTINGS.tools.search_web,
) -> BaseTool:
	return create_search_web_tool(search_web_settings, tavily_client or FakeTavilyClient())
