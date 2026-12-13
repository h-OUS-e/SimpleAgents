"""Ask a Jev decision model over a fake HTTP transport, and load one from a setting."""

import json
from typing import Any

import httpx
import pytest

from app.utils.decision_models import (
	JEV_API_KEY_NAME,
	JEV_QUESTION_NAME,
	DecisionModelError,
	JevDecisionModel,
	load_decision_model,
)

API_KEY = "key of the test"
DECISION_INPUT = "<article_title>How Honeybees Choose a New Home</article_title>"
INSTRUCTIONS = "What is the article about?"
CRITERIA = {"nature": "It is about animals or plants.", "technology": "It is about machines."}
PROBABILITIES = {"nature": 0.75, "technology": 0.25}

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Build what Jev answers for the one question, with these probabilities
def build_response_body(probabilities: dict[str, float]) -> dict[str, Any]:
	return {"answers": {JEV_QUESTION_NAME: {"probabilities": probabilities}}}


# Create a Jev decision model whose every request gets this response, and record the requests
def create_decision_model(
	response: httpx.Response,
) -> tuple[JevDecisionModel, list[httpx.Request]]:
	received_requests: list[httpx.Request] = []

	# Record the request and answer with the one response
	def handle_request(request: httpx.Request) -> httpx.Response:
		received_requests.append(request)
		return response

	decision_model = JevDecisionModel(
		"jev-latest", API_KEY, 2.0, http_transport=httpx.MockTransport(handle_request)
	)
	return decision_model, received_requests


# ------------------------------------------------------------------
# Choice questions
# ------------------------------------------------------------------


async def test_asks_one_choice_question_and_returns_the_probability_of_each_option():
	decision_model, received_requests = create_decision_model(
		httpx.Response(200, json=build_response_body(PROBABILITIES))
	)

	probabilities = await decision_model.ask_choice(DECISION_INPUT, INSTRUCTIONS, CRITERIA)

	assert probabilities == PROBABILITIES
	(request,) = received_requests
	assert str(request.url) == "https://api.typesafe.ai/v1/systemone"
	assert request.headers["Authorization"] == f"Bearer {API_KEY}"
	assert json.loads(request.content) == {
		"model": "jev-latest",
		"state": DECISION_INPUT,
		"questions": {
			JEV_QUESTION_NAME: {
				"type": "choice",
				"instructions": INSTRUCTIONS,
				"criteria": CRITERIA,
			}
		},
	}


@pytest.mark.parametrize(
	("response", "error_text"),
	[
		(httpx.Response(429, text="too many requests"), "Jev answered 429"),
		(httpx.Response(500, text="broken"), "Jev answered 500"),
		(httpx.Response(200, text="<html>"), "no JSON"),
		(
			httpx.Response(200, json=build_response_body({"nature": 1.0})),
			"without a probability for every option",
		),
		(httpx.Response(200, json={"answers": {}}), "without a probability for every option"),
	],
)
async def test_reports_a_choice_question_jev_did_not_answer(
	response: httpx.Response, error_text: str
):
	decision_model, _ = create_decision_model(response)

	with pytest.raises(DecisionModelError, match=error_text):
		await decision_model.ask_choice(DECISION_INPUT, INSTRUCTIONS, CRITERIA)


async def test_reports_a_choice_question_that_took_too_long():
	# Fail the request the way the HTTP client does when Jev does not answer in time
	def handle_request(request: httpx.Request) -> httpx.Response:
		raise httpx.ReadTimeout("the fake transport timed out", request=request)

	decision_model = JevDecisionModel(
		"jev-latest", API_KEY, 2.0, http_transport=httpx.MockTransport(handle_request)
	)

	with pytest.raises(DecisionModelError, match="ReadTimeout"):
		await decision_model.ask_choice(DECISION_INPUT, INSTRUCTIONS, CRITERIA)


# ------------------------------------------------------------------
# Loading
# ------------------------------------------------------------------


def test_loads_the_jev_model_a_setting_names(monkeypatch: pytest.MonkeyPatch):
	monkeypatch.setenv(JEV_API_KEY_NAME, API_KEY)

	decision_model = load_decision_model("jev:jev-latest", 2.0)

	assert isinstance(decision_model, JevDecisionModel)


@pytest.mark.parametrize("model", ["jev-latest", "openai:gpt-6-luna", "jev:"])
def test_refuses_a_setting_that_names_no_decision_model(
	monkeypatch: pytest.MonkeyPatch, model: str
):
	monkeypatch.setenv(JEV_API_KEY_NAME, API_KEY)

	with pytest.raises(DecisionModelError, match="names no decision model"):
		load_decision_model(model, 2.0)


def test_refuses_to_load_a_jev_model_without_its_api_key():
	with pytest.raises(DecisionModelError, match=JEV_API_KEY_NAME):
		load_decision_model("jev:jev-latest", 2.0)
