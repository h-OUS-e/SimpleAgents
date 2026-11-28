"""Hold the settings of the backend. API keys live in `.env` and never in this file."""

# ------------------------------------------------------------------
# Models
# ------------------------------------------------------------------

# Name a model as `provider:model`, where `openai_codex` runs on a ChatGPT login, not an API key
DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"

# Name the model of any agent that should not use the default, keyed by `graph_name.agent_name`
AGENT_MODELS: dict[str, str] = {
	"article.writer": "openai_codex:gpt-6.2-sol",
}

# ------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------

# Cap how often an agent may call each of its tools in one run
DEFAULT_MAX_TOOL_CALLS = 3

# Name the cap of any agent that should not use the default, keyed by `graph_name.agent_name`
AGENT_MAX_TOOL_CALLS: dict[str, int] = {
	"article.planner": 3,
}

# Return at most this many hits for one web search
SEARCH_WEB_MAX_HITS = 4

# Choose the Tavily search depth: "advanced" costs 2 credits, "basic" costs 1 with short extracts
SEARCH_WEB_DEPTH = "advanced"

# Trim the extract of each hit to this many characters
SEARCH_WEB_MAX_EXTRACT_CHARACTERS = 1000

# ------------------------------------------------------------------
# Runs
# ------------------------------------------------------------------

# Choose where checkpoints are kept: "memory" loses them when the server restarts
CHECKPOINTER = "memory"

# Refuse to start a run while this many runs are already in progress
MAX_RUNS_IN_PROGRESS = 100

# Keep the run events of a finished run this long, so a reconnecting frontend can replay them
FINISHED_RUN_RETENTION_SECONDS = 300
