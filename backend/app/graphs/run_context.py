"""Define the context every graph and agent receives for the length of one run."""

from dataclasses import dataclass, field

from app.ports.file_storage import FileStorage


@dataclass
class RunContext:
	# Holds every steer text sent to the run so far, oldest first
	steer_texts: list[str] = field(default_factory=list)

	# Holds the moment of every hold of the run, oldest first, in seconds of the monotonic clock
	hold_moments: list[float] = field(default_factory=list)

	# Saves and reads files as the owner of the run, or None when the run was given no storage
	file_storage: FileStorage | None = None
