"""Define the context every graph and agent receives for the length of one run."""

from dataclasses import dataclass, field


@dataclass
class RunContext:
	# Holds every steer text sent to the run so far, oldest first
	steer_texts: list[str] = field(default_factory=list)
