"""Hold the settings of the backend that are the same on every machine.

API keys and addresses that differ between machines live in `.env` and never in this file.
"""

from uuid import UUID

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

# Refuse to start a run while this many runs are already in progress
MAX_RUNS_IN_PROGRESS = 100

# Keep the run events of a finished run this long, so a reconnecting frontend can replay them
FINISHED_RUN_RETENTION_SECONDS = 300

# Return at most this many threads when the frontend lists them, the ones used last first
MAX_LISTED_THREADS = 100

# Return at most this many runs when the frontend lists the runs of a thread, the newest first
MAX_LISTED_RUNS = 50

# ------------------------------------------------------------------
# Files
# ------------------------------------------------------------------

# Name the bucket that holds the bytes of every file
FILE_BUCKET_NAME = "files"

# Give up on reaching the file bucket after this long
FILE_BUCKET_CONNECT_TIMEOUT_SECONDS = 5

# Refuse an uploaded file that holds more bytes than this
MAX_UPLOADED_FILE_BYTES = 20 * 1024 * 1024

# Refuse an uploaded file whose content type is not listed here
UPLOADED_FILE_CONTENT_TYPES = [
	"image/png",
	"image/jpeg",
	"image/webp",
	"image/gif",
	"image/svg+xml",
	"application/pdf",
	"video/mp4",
]

# Keep a file link working this long after the backend signs it
FILE_LINK_SECONDS = 300

# Return at most this many files when the frontend lists them, the newest first
MAX_LISTED_FILES = 100

# Embed a saved file in the background when its content type is listed here, or none when empty
EMBEDDED_FILE_CONTENT_TYPES = ["image/png", "image/jpeg"]

# Name the Google model that embeds files, which is saved with every embedding
FILE_EMBEDDING_MODEL = "gemini-embedding-2"

# Ask the model for this many numbers per embedding, which the file_embeddings table also fixes
FILE_EMBEDDING_SIZE = 768

# Return at most this many files when the frontend asks for the files similar to one
MAX_SIMILAR_FILES = 12

# Embed at most this many files in one pass over the files that have no embedding
MAX_FILES_EMBEDDED_PER_PASS = 100

# ------------------------------------------------------------------
# Frontend
# ------------------------------------------------------------------

# Let pages served from these origins call the HTTP routes of the backend
FRONTEND_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

# ------------------------------------------------------------------
# Database
# ------------------------------------------------------------------

# Keep this many database connections open while the backend is idle
DATABASE_CONNECTION_POOL_MIN_SIZE = 1

# Open at most this many database connections, which must stay under the limit of the database
DATABASE_CONNECTION_POOL_MAX_SIZE = 10

# Refuse to start when the database has not answered after this long
DATABASE_OPEN_TIMEOUT_SECONDS = 10.0

# Own every row with this user while the backend has no sign-in
LOCAL_USER_ID = UUID("00000000-0000-7000-8000-000000000001")
