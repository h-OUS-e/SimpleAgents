"""Load the chat model an agent runs on from its model name."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

# Import the private class here only, since langchain-openai may rename it without notice
from langchain_openai.chat_models.codex import _ChatOpenAICodex

# Names the provider whose models run on a ChatGPT login instead of an API key
OPENAI_CODEX_PROVIDER = "openai_codex"


# Return the chat model with this name, written as `provider:model`
def load_agent_model(model_name: str) -> BaseChatModel:
	# Load an OpenAI Codex model directly, since `init_chat_model` does not know this provider
	provider, _, provider_model_name = model_name.partition(":")
	if provider == OPENAI_CODEX_PROVIDER:
		return _ChatOpenAICodex(model=provider_model_name)

	return init_chat_model(model_name)
