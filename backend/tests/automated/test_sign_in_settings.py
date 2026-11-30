"""Read the sign-in settings from the environment."""

import pytest

from app.server.sign_in.sign_in_settings import (
	SIGN_IN_NAME,
	SUPABASE_PUBLISHABLE_KEY_NAME,
	SUPABASE_URL_NAME,
	MissingSignInSettingError,
	read_sign_in_settings,
)


def test_requires_no_sign_in_when_sign_in_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv(SIGN_IN_NAME, "off")

	sign_in_settings = read_sign_in_settings()

	assert sign_in_settings.is_sign_in_required is False
	assert sign_in_settings.supabase_url is None


def test_names_supabase_when_sign_in_goes_through_it(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv(SIGN_IN_NAME, "supabase")
	monkeypatch.setenv(SUPABASE_URL_NAME, "https://project.example")
	monkeypatch.setenv(SUPABASE_PUBLISHABLE_KEY_NAME, "publishable-key")

	sign_in_settings = read_sign_in_settings()

	assert sign_in_settings.is_sign_in_required is True
	assert sign_in_settings.supabase_url == "https://project.example"
	assert sign_in_settings.supabase_publishable_key == "publishable-key"


def test_refuses_a_missing_sign_in_setting(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv(SIGN_IN_NAME, raising=False)

	with pytest.raises(MissingSignInSettingError, match=SIGN_IN_NAME):
		read_sign_in_settings()


def test_refuses_a_sign_in_setting_it_does_not_know(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv(SIGN_IN_NAME, "maybe")

	with pytest.raises(MissingSignInSettingError, match="must be 'off' or 'supabase'"):
		read_sign_in_settings()


def test_refuses_sign_in_through_supabase_without_its_address(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setenv(SIGN_IN_NAME, "supabase")
	monkeypatch.delenv(SUPABASE_URL_NAME, raising=False)

	with pytest.raises(MissingSignInSettingError, match=SUPABASE_URL_NAME):
		read_sign_in_settings()
