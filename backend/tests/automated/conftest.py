"""Keep every automated test away from a real decision model."""

import pytest

from app.utils.decision_models import JEV_API_KEY_NAME


# Remove the API key of Jev, so a graph built without a fake decision model fails to build
@pytest.fixture(autouse=True)
def no_decision_model_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv(JEV_API_KEY_NAME, raising=False)
