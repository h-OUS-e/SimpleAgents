"""Load the decision model a node asks a choice question, which answers with probabilities.

A decision model is not a chat model: it writes no text, and answers one question about a text
with how probable each option is. `load_agent_model` therefore cannot load one.
"""

import os
from collections.abc import Mapping
from typing import Any, Protocol

import httpx

# Names the provider of the Jev decision models of TypeSafe
JEV_PROVIDER = "jev"

# Names the environment variable that holds the API key of Jev
JEV_API_KEY_NAME = "JEV_API_KEY"

JEV_API_URL = "https://api.typesafe.ai"
JEV_QUESTIONS_PATH = "/v1/systemone"

# Names the one question of every request, which the answer is read back under
JEV_QUESTION_NAME = "question"


class DecisionModelError(RuntimeError):
	"""Report a decision model that cannot be loaded, or a choice question it did not answer."""


class DecisionModel(Protocol):
	"""Answer a choice question about a text with how probable each option is."""

	async def ask_choice(
		self, decision_input: str, instructions: str, criteria: Mapping[str, str]
	) -> dict[str, float]:
		"""Ask one choice question about a text.

		Args:
			decision_input: The text the question is about.
			instructions: The question, in one sentence.
			criteria: The description of each option, keyed by the name of the option.

		Returns:
			How probable each option is, keyed by the name of the option.

		Raises:
			DecisionModelError: The decision model did not answer in time, refused the
				request, or answered without a probability for every option.
		"""
		...


# Return the probabilities of the one question out of what Jev answered
def read_jev_probabilities(response_body: Any, criteria: Mapping[str, str]) -> dict[str, float]:
	try:
		probabilities = response_body["answers"][JEV_QUESTION_NAME]["probabilities"]
		return {option_name: float(probabilities[option_name]) for option_name in criteria}
	except (KeyError, TypeError, ValueError) as error:
		raise DecisionModelError(
			f"Jev answered without a probability for every option: {response_body!r}"
		) from error


class JevDecisionModel:
	"""Ask a Jev model of TypeSafe, over one HTTP client kept for as long as the server runs."""

	def __init__(
		self,
		model_name: str,
		api_key: str,
		timeout_seconds: float,
		http_transport: httpx.AsyncBaseTransport | None = None,
	) -> None:
		"""Open the HTTP client every choice question is sent over.

		Args:
			model_name: The Jev model to ask, such as `jev-latest`.
			api_key: The API key of Jev.
			timeout_seconds: How long one choice question may take before it fails.
			http_transport: What sends the requests. The network when omitted.
		"""
		self._model_name = model_name

		# Keep one client, since opening a link to Jev for every question would double its wait
		self._http_client = httpx.AsyncClient(
			base_url=JEV_API_URL,
			headers={"Authorization": f"Bearer {api_key}"},
			timeout=timeout_seconds,
			transport=http_transport,
		)

	async def ask_choice(
		self, decision_input: str, instructions: str, criteria: Mapping[str, str]
	) -> dict[str, float]:
		request_body = {
			"model": self._model_name,
			# Send the text as the `state` of Jev, which is not the state of a graph
			"state": decision_input,
			"questions": {
				JEV_QUESTION_NAME: {
					"type": "choice",
					"instructions": instructions,
					"criteria": dict(criteria),
				}
			},
		}

		# Send the question once, since the node that asks decides what a failure means
		try:
			response = await self._http_client.post(JEV_QUESTIONS_PATH, json=request_body)
		except httpx.HTTPError as http_error:
			raise DecisionModelError(
				f"Jev could not be asked: {type(http_error).__name__}: {http_error}"
			) from http_error
		if response.status_code != httpx.codes.OK:
			raise DecisionModelError(f"Jev answered {response.status_code}: {response.text}")

		# Read the answer, which is no JSON when something between here and Jev answered instead
		try:
			response_body = response.json()
		except ValueError as error:
			raise DecisionModelError(f"Jev answered with no JSON: {response.text}") from error
		return read_jev_probabilities(response_body, criteria)


def load_decision_model(model: str, timeout_seconds: float) -> DecisionModel:
	"""Return the decision model a setting names, written as `provider:model`.

	Args:
		model: The decision model, such as `jev:jev-latest`.
		timeout_seconds: How long one choice question may take before it fails.

	Returns:
		The decision model, ready to be asked.

	Raises:
		DecisionModelError: The provider is unknown, or the environment holds no API key for it.
	"""
	provider, _, provider_model_name = model.partition(":")
	if provider != JEV_PROVIDER or not provider_model_name:
		raise DecisionModelError(
			f"'{model}' names no decision model. Write one as '{JEV_PROVIDER}:<model>', "
			f"such as '{JEV_PROVIDER}:jev-latest'."
		)

	# Stop here when the API key is missing, so the server fails on start and not during a run
	api_key = os.getenv(JEV_API_KEY_NAME)
	if not api_key:
		raise DecisionModelError(
			f"The decision model '{model}' needs {JEV_API_KEY_NAME}, which is not set."
		)
	return JevDecisionModel(provider_model_name, api_key, timeout_seconds)
