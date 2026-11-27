"""Provide a chat model that streams scripted output, so tests never call a real model."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import Field


class FakeChatModel(BaseChatModel):
	"""Stream scripted text, or scripted structured output when a schema is requested.

	Structured output is streamed the way `create_agent` asked for it: as the arguments
	of a tool call under the tool strategy, or as message text under the provider strategy.
	Set `profile={"structured_output": True}` to make `create_agent` pick the provider strategy.
	"""

	text_pieces: list[str] = Field(default_factory=lambda: ["Plain ", "text."])
	structured_output_text: str = "{}"
	piece_length: int = 7
	piece_delay_seconds: float = 0
	# Records the messages of every call, shared by the copies `bind_tools` makes
	received_messages: list[list[BaseMessage]] = Field(default_factory=list)
	bound_tool_names: list[str] = Field(default_factory=list)
	is_provider_strategy: bool = False

	@property
	def _llm_type(self) -> str:
		return "fake-chat-model"

	# Remember which tools are bound and whether a provider response format was requested
	def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "FakeChatModel":
		bound_tool_names = [
			tool["name"] if isinstance(tool, dict) else getattr(tool, "name", "") for tool in tools
		]
		return self.model_copy(
			update={
				"bound_tool_names": bound_tool_names,
				"is_provider_strategy": "response_format" in kwargs,
			}
		)

	# Split the structured output text into pieces of the configured length
	def _structured_output_pieces(self) -> list[str]:
		text = self.structured_output_text
		return [
			text[start : start + self.piece_length]
			for start in range(0, len(text), self.piece_length)
		]

	async def _astream(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> AsyncIterator[ChatGenerationChunk]:
		self.received_messages.append(list(messages))

		# Stream structured output as tool call arguments under the tool strategy
		if self.bound_tool_names and not self.is_provider_strategy:
			for piece_index, piece in enumerate(self._structured_output_pieces()):
				is_first_piece = piece_index == 0
				tool_call_chunk = {
					"name": self.bound_tool_names[0] if is_first_piece else None,
					"args": piece,
					"id": "fake_tool_call" if is_first_piece else None,
					"index": 0,
				}
				await asyncio.sleep(self.piece_delay_seconds)
				yield ChatGenerationChunk(
					message=AIMessageChunk(content="", tool_call_chunks=[tool_call_chunk])
				)
			return

		# Stream structured output as message text under the provider strategy, else plain text
		text_pieces = (
			self._structured_output_pieces() if self.is_provider_strategy else self.text_pieces
		)
		for piece in text_pieces:
			await asyncio.sleep(self.piece_delay_seconds)
			yield ChatGenerationChunk(message=AIMessageChunk(content=piece))

	def _generate(
		self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
	) -> ChatResult:
		self.received_messages.append(list(messages))

		if self.bound_tool_names and not self.is_provider_strategy:
			tool_call = {
				"name": self.bound_tool_names[0],
				"args": json.loads(self.structured_output_text),
				"id": "fake_tool_call",
			}
			message = AIMessage(content="", tool_calls=[tool_call])
		elif self.is_provider_strategy:
			message = AIMessage(content=self.structured_output_text)
		else:
			message = AIMessage(content="".join(self.text_pieces))

		return ChatResult(generations=[ChatGeneration(message=message)])
