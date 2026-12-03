"""Run one agent with the model refusal middleware, on a fake model that refuses or answers."""

from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.exceptions import ModelRefusalError
from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph

from app.middleware.model_refusal import model_refusal_middleware
from tests.automated.fake_chat_model import FakeChatModel, RefusingChatModel

AGENT_INPUT = {"messages": [HumanMessage(content="Write about rain.")]}


# Create an agent on this model whose only middleware is the model refusal middleware
def create_refusal_checked_agent(model: FakeChatModel) -> CompiledStateGraph:
	return create_agent(model=model, middleware=[model_refusal_middleware])


# Run the agent the way a run does, streaming its graph events, and return its final state
async def stream_agent(agent: CompiledStateGraph) -> dict[str, Any]:
	graph_event_stream = await agent.astream_events(AGENT_INPUT, version="v3")
	async with graph_event_stream:
		async for _ in graph_event_stream:
			pass
		return await graph_event_stream.output()


async def test_a_model_refusal_in_a_streamed_model_call_raises_a_model_refusal_error():
	# Refuse after two pieces of text, which leaves a message that holds text and no refusal block
	agent = create_refusal_checked_agent(RefusingChatModel(streamed_piece_count=2))

	with pytest.raises(ModelRefusalError):
		await stream_agent(agent)


async def test_a_model_refusal_in_a_model_call_that_is_not_streamed_raises_the_same_error():
	agent = create_refusal_checked_agent(RefusingChatModel())

	with pytest.raises(ModelRefusalError):
		await agent.ainvoke(AGENT_INPUT)


async def test_an_answer_that_is_not_a_refusal_reaches_the_agent_unchanged():
	agent = create_refusal_checked_agent(FakeChatModel(text_pieces=["Rain ", "falls."]))

	final_state = await stream_agent(agent)

	assert final_state["messages"][-1].text == "Rain falls."
