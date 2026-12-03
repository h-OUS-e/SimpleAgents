"""List the run trigger of every graph that starts by itself."""

from app.server.run_triggers.run_trigger import RunTrigger

# Holds the run trigger of each graph that starts by itself, at most one per graph
RUN_TRIGGERS: list[RunTrigger] = []
