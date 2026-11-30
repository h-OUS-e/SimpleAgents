from app.middleware.tool_calls import create_tool_call_limit_middlewares
from tests.automated.fake_tavily_client import create_fake_search_web_tool


def test_each_tool_gets_a_limit_of_its_own_that_lets_the_run_continue():
	search_web_tool = create_fake_search_web_tool()

	tool_call_limit_middlewares = create_tool_call_limit_middlewares([search_web_tool], 3)

	assert len(tool_call_limit_middlewares) == 1
	assert tool_call_limit_middlewares[0].tool_name == "search_web"
	assert tool_call_limit_middlewares[0].run_limit == 3
	assert tool_call_limit_middlewares[0].exit_behavior == "continue"
