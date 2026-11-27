"""Load the chat model each agent is configured to use."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.config import AGENT_MODELS, DEFAULT_MODEL


# Return the chat model named for this agent in config.py, or the default model
def load_agent_model(graph_name: str, agent_name: str) -> BaseChatModel:
	model_name = AGENT_MODELS.get(f"{graph_name}.{agent_name}", DEFAULT_MODEL)
	return init_chat_model(model_name)
