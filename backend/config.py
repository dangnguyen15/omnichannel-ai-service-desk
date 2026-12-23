import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_db_path = Path(os.getenv("DB_PATH", "data/supermarket_ai.db"))
DB_PATH = _db_path if _db_path.is_absolute() else BASE_DIR / _db_path
FRONTEND_PATH = BASE_DIR / "frontend" / "index.html"

MODEL_MODE = os.getenv("MODEL_MODE", "hybrid_fallback")


def _configured_gemini_api_keys() -> tuple[str, ...]:
    candidates = [
        os.getenv("GEMINI_API_KEY", ""),
        os.getenv("GEMINI_API_KEY_1", ""),
        os.getenv("GEMINI_API_KEY_2", ""),
        os.getenv("GEMINI_API_KEY_3", ""),
        *os.getenv("GEMINI_API_KEYS", "").split(","),
    ]
    return tuple(dict.fromkeys(key.strip() for key in candidates if key.strip()))


GEMINI_API_KEYS = list(_configured_gemini_api_keys())
GEMINI_API_KEY = GEMINI_API_KEYS[0] if GEMINI_API_KEYS else ""
GEMINI_PRIMARY_MODEL = (
    os.getenv("GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite").strip()
    or "gemini-3.5-flash-lite"
)
GEMINI_FALLBACK_MODELS = tuple(
    model.strip()
    for model in os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.1-flash-lite,gemini-2.5-flash-lite",
    ).split(",")
    if model.strip()
)
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "15"))
APP_ENV = os.getenv("APP_ENV", "development")
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "Vietnamese_Embedding_v2")
STAGE1_CONFIDENCE_THRESHOLD = float(
    os.getenv("STAGE1_CONFIDENCE_THRESHOLD", "0.78")
)
RAG_MIN_SIMILARITY = float(os.getenv("RAG_MIN_SIMILARITY", "0.55"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "256"))
