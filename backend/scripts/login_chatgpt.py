"""Sign in to ChatGPT once, so `openai_codex` models can run without an API key.

Run from the `backend/` folder with `uv run python -m scripts.login_chatgpt`.
The login opens in the browser, and langchain-openai keeps the token in
`~/.langchain/chatgpt-auth.json`, apart from the login of the Codex CLI.
"""

from langchain_openai.chatgpt_oauth import DEFAULT_STORE_PATH, login_chatgpt

if __name__ == "__main__":
	login_chatgpt()
	print(f"signed in to ChatGPT, token kept in {DEFAULT_STORE_PATH}")
