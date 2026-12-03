"""End a model call that the model refused with an error, also when the call was streamed."""

from collections.abc import Awaitable, Callable

from langchain.agents.middleware import ModelRefusalMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.exceptions import ModelRefusalError
from langchain_core.messages import BaseMessage

# Names the normalized finish reason every provider gives a model call the model refused
REFUSAL_FINISH_REASON = "refusal"


# Raise the error of a model refusal for a message whose finish reason names one
def _raise_if_finish_reason_is_refusal(message: BaseMessage) -> None:
	if message.response_metadata.get("normalized_finish_reason") == REFUSAL_FINISH_REASON:
		raise ModelRefusalError(raw_message=message)


# Raise the error of a model refusal for the first refused message of a model response
def _raise_if_response_is_refused(model_response: ModelResponse) -> ModelResponse:
	for message in model_response.result:
		_raise_if_finish_reason_is_refusal(message)
	return model_response


class StreamedModelRefusalMiddleware(ModelRefusalMiddleware):
	"""Raise `ModelRefusalError` for a model refusal, also when the model call was streamed.

	LangChain's middleware looks for a refusal block in the message of the model call. The
	message that `astream_events(version="v3")` assembles from the stream keeps the finish
	reason of the model call and drops its refusal block, as of langchain-core 1.8.5, so
	this middleware reads the finish reason too.
	"""

	def wrap_model_call(
		self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
	) -> ModelResponse:
		try:
			model_response = super().wrap_model_call(request, handler)
		except StructuredOutputValidationError as validation_error:
			# Report the refusal, which is why the output of the model is not the schema
			_raise_if_finish_reason_is_refusal(validation_error.ai_message)
			raise
		return _raise_if_response_is_refused(model_response)

	async def awrap_model_call(
		self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
	) -> ModelResponse:
		try:
			model_response = await super().awrap_model_call(request, handler)
		except StructuredOutputValidationError as validation_error:
			# Report the refusal, which is why the output of the model is not the schema
			_raise_if_finish_reason_is_refusal(validation_error.ai_message)
			raise
		return _raise_if_response_is_refused(model_response)


# Fails the run of any agent it is given to when a model call of that agent ends in a refusal
model_refusal_middleware = StreamedModelRefusalMiddleware()
