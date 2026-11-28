"""Identify which tool call of an agent a graph event came from."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ToolCallIdentity:
	tool_call_id: str
	tool_name: str
