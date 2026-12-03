"""Provide a chat model that streams scripted output, so tests never call a real model."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import Field

STRUCTURED_OUTPUT_TOOL_CALL_ID = "fake_tool_call"

# Explains the failure of every model call of FailingChatModel
FAILED_MODEL_CALL_ERROR_MESSAGE = "the fake model call failed"

# Holds the refusal block and the finish reason of every model call of RefusingChatModel
REFUSAL_BLOCK = {"type": "refusal", "refusal": "the fake model refuses this request"}
REFUSAL_RESPONSE_METADATA = {"finish_reason": "refusal", "normalized_finish_reason": "refusal"}


class FakeChatModel(BaseChatModel):
	"""Stream scripted tool calls, then scripted text or scripted structured output.

	Each entry of `tool_calls_per_model_call` is used up by one model call, in order.
	The model call after the last entry gives the final output.

	Structured output is streamed the way `create_agent` asked for it: as the arguments
	of a tool call under the tool strategy, or as message text under the provider strategy.
	Set `profile={"structured_output": True}` to make `create_agent` pick the provider strategy.
	"""

	text_pieces: list[str] = Field(default_factory=lambda: ["Plain ", "text."])
	structured_output_text: str = "{}"
	# Lists the tool calls each model call makes before the final output, as `name` and `args`
	tool_calls_per_model_call: list[list[dict[str, Any]]] = Field(default_factory=list)
	piece_length: int = 7
	piece_delay_seconds: float = 0
	# Records the messages of every call, shared by the copies `bind_tools` makes
	received_messages: list[list[BaseMessage]] = Field(default_factory=list)
	# Names the tool that carries the structured output under the tool strategy
	structured_output_tool_name: str | None = None
	is_provider_strategy: bool = False

	@property
	def _llm_type(self) -> str:
		return "fake-chat-model"

	# Remember how the structured output was requested, which `create_agent` shows in two ways
	def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> FakeChatModel:
		bound_tool_names = [
			tool["name"] if isinstance(tool, dict) else getattr(tool, "name", "") for tool in tools
		]

		# Under the tool strategy `create_agent` forces a tool call and binds the schema last
		is_tool_strategy = kwargs.get("tool_choice") == "any" and bool(bound_tool_names)
		return self.model_copy(
			update={
				"structured_output_tool_name": bound_tool_names[-1] if is_tool_strategy else None,
				"is_provider_strategy": "response_format" in kwargs,
			}
		)

	# Split text into pieces of the configured length
	def _split_into_pieces(self, text: str) -> list[str]:
		return [
			text[start : start + self.piece_length]
			for start in range(0, len(text), self.piece_length)
		]

	# Return the scripted tool calls of this model call, or an empty list once all are used up
	def _scripted_tool_calls(self, messages: list[BaseMessage]) -> list[dict[str, Any]]:
		model_call_index = sum(
			isinstance(message, AIMessage) and bool(message.tool_calls) for message in messages
		)
		if model_call_index >= len(self.tool_calls_per_model_call):
			return []

		return [
			{
				"name": tool_call["name"],
				"args": tool_call["args"],
				"id": f"fake_tool_call_{model_call_index}_{tool_call_index}",
			}
			for tool_call_index, tool_call in enumerate(
				self.tool_calls_per_model_call[model_call_index]
			)
		]

	# Stream the arguments of one tool call in pieces, naming the call in the first piece only
	async def _stream_tool_call(
		self, tool_name: str, tool_call_id: str, arguments_text: str, index: int
	) -> AsyncIterator[ChatGenerationChunk]:
		for piece_index, piece in enumerate(self._split_into_pieces(arguments_text)):
			is_first_piece = piece_index == 0
			tool_call_chunk = {
				"name": tool_name if is_first_piece else None,
				"args": piece,
				"id": tool_call_id if is_first_piece else None,
				"index": index,
			}
			await asyncio.sleep(self.piece_delay_seconds)
			yield ChatGenerationChunk(
				message=AIMessageChunk(content="", tool_call_chunks=[tool_call_chunk])
			)

	async def _astream(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> AsyncIterator[ChatGenerationChunk]:
		self.received_messages.append(list(messages))

		# Stream the scripted tool calls of this model call, one after the other
		scripted_tool_calls = self._scripted_tool_calls(messages)
		for index, tool_call in enumerate(scripted_tool_calls):
			arguments_text = json.dumps(tool_call["args"])
			async for chunk in self._stream_tool_call(
				tool_call["name"], tool_call["id"], arguments_text, index
			):
				yield chunk
		if scripted_tool_calls:
			return

		# Stream structured output as tool call arguments under the tool strategy
		if self.structured_output_tool_name is not None:
			async for chunk in self._stream_tool_call(
				self.structured_output_tool_name,
				STRUCTURED_OUTPUT_TOOL_CALL_ID,
				self.structured_output_text,
				0,
			):
				yield chunk
			return

		# Stream structured output as message text under the provider strategy, else plain text
		text_pieces = (
			self._split_into_pieces(self.structured_output_text)
			if self.is_provider_strategy
			else self.text_pieces
		)
		for piece in text_pieces:
			await asyncio.sleep(self.piece_delay_seconds)
			yield ChatGenerationChunk(message=AIMessageChunk(content=piece))

	def _generate(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> ChatResult:
		self.received_messages.append(list(messages))

		scripted_tool_calls = self._scripted_tool_calls(messages)
		if scripted_tool_calls:
			message = AIMessage(content="", tool_calls=scripted_tool_calls)
		elif self.structured_output_tool_name is not None:
			tool_call = {
				"name": self.structured_output_tool_name,
				"args": json.loads(self.structured_output_text),
				"id": STRUCTURED_OUTPUT_TOOL_CALL_ID,
			}
			message = AIMessage(content="", tool_calls=[tool_call])
		elif self.is_provider_strategy:
			message = AIMessage(content=self.structured_output_text)
		else:
			message = AIMessage(content="".join(self.text_pieces))

		return ChatResult(generations=[ChatGeneration(message=message)])


class FailingChatModel(FakeChatModel):
	"""Stream the first scripted pieces of the output, then fail the model call."""

	streamed_piece_count: int = 2

	async def _astream(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> AsyncIterator[ChatGenerationChunk]:
		streamed_piece_count = 0
		async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
			if streamed_piece_count == self.streamed_piece_count:
				raise RuntimeError(FAILED_MODEL_CALL_ERROR_MESSAGE)
			streamed_piece_count += 1
			yield chunk


class RefusingChatModel(FakeChatModel):
	"""Stream the first scripted pieces of the output, then end the model call with a refusal.

	The refusal has the two marks every provider's response is translated to: a refusal
	block, and a finish reason of `refusal`. The message the v3 stream assembles keeps
	only the finish reason.
	"""

	streamed_piece_count: int = 0

	async def _astream(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> AsyncIterator[ChatGenerationChunk]:
		# Stream the scripted output up to the piece the refusal replaces
		streamed_piece_count = 0
		async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
			if streamed_piece_count == self.streamed_piece_count:
				break
			streamed_piece_count += 1
			yield chunk

		yield ChatGenerationChunk(
			message=AIMessageChunk(
				content=[dict(REFUSAL_BLOCK)], response_metadata=dict(REFUSAL_RESPONSE_METADATA)
			)
		)

	# Return the refusal alone, since a model call that is not streamed sends no pieces first
	def _generate(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> ChatResult:
		self.received_messages.append(list(messages))
		message = AIMessage(
			content=[dict(REFUSAL_BLOCK)], response_metadata=dict(REFUSAL_RESPONSE_METADATA)
		)
		return ChatResult(generations=[ChatGeneration(message=message)])
