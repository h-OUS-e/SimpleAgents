import pytest

from app.middleware.tool_calls import create_tool_call_limit_middlewares, load_agent_max_tool_calls
from tests.automated.fake_tavily_client import create_fake_search_web_tool


def test_an_agent_named_in_config_gets_its_own_limit(monkeypatch: pytest.MonkeyPatch):
	monkeypatch.setattr("app.middleware.tool_calls.AGENT_MAX_TOOL_CALLS", {"article.planner": 7})

	assert load_agent_max_tool_calls("article", "planner") == 7


def test_an_agent_not_named_in_config_gets_the_default_limit(monkeypatch: pytest.MonkeyPatch):
	monkeypatch.setattr("app.middleware.tool_calls.AGENT_MAX_TOOL_CALLS", {})
	monkeypatch.setattr("app.middleware.tool_calls.DEFAULT_MAX_TOOL_CALLS", 2)

	assert load_agent_max_tool_calls("article", "planner") == 2


def test_each_tool_gets_a_limit_of_its_own_that_lets_the_run_continue():
	search_web_tool = create_fake_search_web_tool()

	tool_call_limit_middlewares = create_tool_call_limit_middlewares([search_web_tool], 3)

	assert len(tool_call_limit_middlewares) == 1
	assert tool_call_limit_middlewares[0].tool_name == "search_web"
	assert tool_call_limit_middlewares[0].run_limit == 3
	assert tool_call_limit_middlewares[0].exit_behavior == "continue"
