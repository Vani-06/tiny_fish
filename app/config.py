"""Runtime configuration. All secrets come from the environment (.env), never from code."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

TINYFISH_API_KEY = os.getenv("TINYFISH_API_KEY", "").strip()


def api_key() -> str:
    """Re-reads .env so a key added while the server runs is picked up."""
    load_dotenv(ROOT / ".env", override=True)
    return os.getenv("TINYFISH_API_KEY", "").strip()

SEARCH_URL = "https://api.search.tinyfish.ai"
FETCH_URL = "https://api.fetch.tinyfish.ai"
AGENT_SSE_URL = "https://agent.tinyfish.ai/v1/automation/run-sse"
AGENT_SYNC_URL = "https://agent.tinyfish.ai/v1/automation/run"

# Cost / reliability controls
MAX_AGENT_RUNS_PER_SCAN = int(os.getenv("MAX_AGENT_RUNS_PER_SCAN", "4"))
AGENT_MAX_DURATION_SECONDS = int(os.getenv("AGENT_MAX_DURATION_SECONDS", "280"))
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "40"))
AGENT_CONCURRENCY = 3
FETCH_CONCURRENCY = 7
SEARCH_CONCURRENCY = 3
FETCH_PER_URL_TIMEOUT_MS = 30000
FETCH_CLIENT_TIMEOUT_S = 150
SEARCH_TIMEOUT_S = 30
SOURCE_TIMEOUT_S = int(os.getenv("SOURCE_TIMEOUT_SECONDS", "360"))
MAX_DETAIL_PAGES_PER_SOURCE = int(os.getenv("MAX_DETAIL_PAGES_PER_SOURCE", "25"))
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "1800"))
AGENT_CACHE_TTL_SECONDS = int(os.getenv("AGENT_CACHE_TTL_SECONDS", "7200"))
CACHE_DIR = ROOT / ".cache"

TZ = "Asia/Kolkata"
