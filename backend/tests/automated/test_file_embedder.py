"""Create the file embedder the settings and the environment ask for, without calling a model."""

import logging

import pytest

from app.database.file_embedder import (
	GOOGLE_API_KEY_NAME,
	GoogleFileEmbedder,
	create_file_embedder,
)
from tests.automated.default_settings import DEFAULT_SETTINGS


def test_creates_the_embedder_of_the_model_the_settings_name(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setenv(GOOGLE_API_KEY_NAME, "test-key")

	created_file_embedder = create_file_embedder(DEFAULT_SETTINGS.files)

	assert isinstance(created_file_embedder, GoogleFileEmbedder)
	assert created_file_embedder.embedding_model == DEFAULT_SETTINGS.files.file_embedding_model


def test_creates_no_embedder_and_warns_when_the_api_key_is_missing(
	monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
	monkeypatch.delenv(GOOGLE_API_KEY_NAME, raising=False)

	with caplog.at_level(logging.WARNING):
		created_file_embedder = create_file_embedder(DEFAULT_SETTINGS.files)

	assert created_file_embedder is None
	assert GOOGLE_API_KEY_NAME in caplog.text


def test_creates_no_embedder_and_stays_silent_when_no_content_type_is_embedded(
	monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
	monkeypatch.delenv(GOOGLE_API_KEY_NAME, raising=False)
	file_settings = DEFAULT_SETTINGS.files.model_copy(update={"embedded_file_content_types": []})

	with caplog.at_level(logging.WARNING):
		created_file_embedder = create_file_embedder(file_settings)

	assert created_file_embedder is None
	assert caplog.text == ""
