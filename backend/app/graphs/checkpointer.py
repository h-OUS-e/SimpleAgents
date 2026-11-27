"""Create the checkpointer every graph shares."""

from functools import cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from app.config import CHECKPOINTER


# Return the one checkpointer chosen in config.py
@cache
def get_checkpointer() -> BaseCheckpointSaver:
	if CHECKPOINTER == "memory":
		return InMemorySaver()
	raise ValueError(f"unknown checkpointer in config.py: {CHECKPOINTER}")
