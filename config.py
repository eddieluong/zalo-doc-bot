"""Settings, read from the environment (and an optional .env file next to this script)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

ZALO_BOT_TOKEN = os.environ.get("ZALO_BOT_TOKEN", "")
ZALO_API_BASE = os.environ.get("ZALO_API_BASE", "https://bot-api.zaloplatforms.com")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
WEBHOOK_PORT = int(os.environ.get("WEBHOOK_PORT", "8080"))

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "gemini").lower()
# Tried in order; the next one is used when a model is overloaded or unavailable.
GEMINI_MODELS = [m.strip() for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.5-flash").split(",") if m.strip()]
# Some home networks have a broken IPv6 route to Google: requests hang forever. Force IPv4 by default.
# Free-tier limits copied from AI Studio, used by /token to estimate what is left (0 = unknown).
GEMINI_RPM = int(os.environ.get("GEMINI_RPM") or 0)
GEMINI_TPM = int(os.environ.get("GEMINI_TPM") or 0)
GEMINI_RPD = int(os.environ.get("GEMINI_RPD") or 0)
ZALO_MONTHLY_QUOTA = int(os.environ.get("ZALO_MONTHLY_QUOTA") or 3000)  # Zalo Bot free plan
FORCE_IPV4 = os.environ.get("FORCE_IPV4", "1") == "1"
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.environ.get("CLAUDE_EFFORT", "medium")

DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "bot.db"))
MAX_FILE_MB = int(os.environ.get("MAX_FILE_MB", "20"))
# Below this many characters, every document of the chat goes to the AI in full
# (best answers, cached between questions). Above it, only the best-matching chunks.
FULL_CONTEXT_CHARS = int(os.environ.get("FULL_CONTEXT_CHARS", "200000"))
TOP_K_CHUNKS = int(os.environ.get("TOP_K_CHUNKS", "15"))
HISTORY_TURNS = int(os.environ.get("HISTORY_TURNS", "6"))
# A plain text message at least this long is stored as a document, not asked as a question.
AUTO_DOC_CHARS = int(os.environ.get("AUTO_DOC_CHARS", "1000"))
WORKERS = int(os.environ.get("WORKERS", "4"))
