"""Load the chat model each agent is configured to use."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

# Import the private class here only, since langchain-openai may rename it without notice
from langchain_openai.chat_models.codex import _ChatOpenAICodex

from app.config import AGENT_MODELS, DEFAULT_MODEL

# Names the provider whose models run on a ChatGPT login instead of an API key
OPENAI_CODEX_PROVIDER = "openai_codex"


# Return the chat model named for this agent in config.py, or the default model
def load_agent_model(graph_name: str, agent_name: str) -> BaseChatModel:
	model_name = AGENT_MODELS.get(f"{graph_name}.{agent_name}", DEFAULT_MODEL)

	# Load an OpenAI Codex model directly, since `init_chat_model` does not know this provider
	provider, _, provider_model_name = model_name.partition(":")
	if provider == OPENAI_CODEX_PROVIDER:
		return _ChatOpenAICodex(model=provider_model_name)

	return init_chat_model(model_name)
