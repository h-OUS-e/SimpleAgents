import pytest
from langchain_core.language_models import BaseChatModel
from langchain_openai.chat_models.codex import _ChatOpenAICodex

from app.utils import models
from tests.automated.fake_chat_model import FakeChatModel


def test_loads_an_openai_codex_model_without_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv("OPENAI_API_KEY", raising=False)
	monkeypatch.setattr(models, "AGENT_MODELS", {"article.planner": "openai_codex:gpt-6.2-sol"})

	agent_model = models.load_agent_model("article", "planner")

	assert isinstance(agent_model, _ChatOpenAICodex)
	assert agent_model.model_name == "gpt-6.2-sol"


def test_loads_every_other_model_with_init_chat_model(monkeypatch: pytest.MonkeyPatch) -> None:
	loaded_model_names: list[str] = []

	def fake_init_chat_model(model_name: str) -> BaseChatModel:
		loaded_model_names.append(model_name)
		return FakeChatModel()

	monkeypatch.setattr(models, "AGENT_MODELS", {"article.writer": "anthropic:claude-haiku-5-5"})
	monkeypatch.setattr(models, "DEFAULT_MODEL", "anthropic:claude-sonnet-5-5")
	monkeypatch.setattr(models, "init_chat_model", fake_init_chat_model)

	models.load_agent_model("article", "writer")
	models.load_agent_model("article", "planner")

	assert loaded_model_names == ["anthropic:claude-haiku-5-5", "anthropic:claude-sonnet-5-5"]
