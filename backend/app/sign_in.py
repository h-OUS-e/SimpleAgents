"""Read whether the backend requires sign-in, and what the frontend needs to sign a user in."""

import os

from pydantic import BaseModel

SIGN_IN_NAME = "SIGN_IN"
SUPABASE_URL_NAME = "SUPABASE_URL"
SUPABASE_PUBLISHABLE_KEY_NAME = "SUPABASE_PUBLISHABLE_KEY"

# Names the two values `SIGN_IN` accepts: no sign-in at all, or sign-in through Supabase Auth
SIGN_IN_OFF = "off"
SIGN_IN_SUPABASE = "supabase"


class SignInSettings(BaseModel):
	is_sign_in_required: bool
	# Holds where the frontend reaches Supabase Auth, or None when sign-in is off
	supabase_url: str | None = None
	# Holds the key the frontend may show to anyone, or None when sign-in is off
	supabase_publishable_key: str | None = None


class MissingSignInSettingError(RuntimeError):
	"""Report a sign-in setting that the environment does not hold or holds wrongly."""


# Return the value of an environment variable sign-in needs, refusing a missing one
def _read_setting(setting_name: str) -> str:
	setting = os.getenv(setting_name)
	if not setting:
		raise MissingSignInSettingError(f"{setting_name} is not set. Add it to backend/.env.")
	return setting


def read_sign_in_settings() -> SignInSettings:
	"""Read the sign-in settings from the environment.

	Returns:
		The settings, which name Supabase only when `SIGN_IN` is `supabase`.

	Raises:
		MissingSignInSettingError: `SIGN_IN` is missing or names neither `off` nor
			`supabase`, so a server can never run without sign-in by accident.
	"""
	sign_in = _read_setting(SIGN_IN_NAME).lower()
	if sign_in == SIGN_IN_OFF:
		return SignInSettings(is_sign_in_required=False)

	if sign_in != SIGN_IN_SUPABASE:
		raise MissingSignInSettingError(
			f"{SIGN_IN_NAME} must be '{SIGN_IN_OFF}' or '{SIGN_IN_SUPABASE}', not '{sign_in}'."
		)
	return SignInSettings(
		is_sign_in_required=True,
		supabase_url=_read_setting(SUPABASE_URL_NAME),
		supabase_publishable_key=_read_setting(SUPABASE_PUBLISHABLE_KEY_NAME),
	)
