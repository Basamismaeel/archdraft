"""Paths and environment settings shared by the API, the CLI script and `adk web`."""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
SAMPLES_DIR = REPO_ROOT / "samples"
DATA_DIR = REPO_ROOT / "data"
PROMPTS_DIR = Path(__file__).resolve().parent / "agents" / "prompts"

# Variables already set in the shell win over .env, so a teammate can override per run.
load_dotenv(REPO_ROOT / ".env", override=False)


def plantuml_jar() -> Path:
    """The PlantUML jar used to render diagrams. Installed by scripts/setup_plantuml.py."""
    configured = os.environ.get("PLANTUML_JAR", "").strip()
    return Path(configured) if configured else BACKEND_DIR / "tools" / "plantuml.jar"


class ConfigError(RuntimeError):
    """Raised when a required setting is missing. The message says how to fix it."""


def model_name() -> str:
    """The Gemini model string, read from GEMINI_MODEL. Never defaulted in code."""
    name = os.environ.get("GEMINI_MODEL", "").strip()
    if not name:
        raise ConfigError(
            "GEMINI_MODEL is not set. Copy .env.example to .env and set GEMINI_MODEL "
            "to a model listed at https://ai.google.dev/gemini-api/docs/models."
        )
    return name


def fallback_model_names() -> list[str]:
    """Optional backup models, tried in order when GEMINI_MODEL is overloaded (HTTP 429/5xx).

    GEMINI_FALLBACK_MODEL takes one model or a comma-separated list."""
    raw = os.environ.get("GEMINI_FALLBACK_MODEL", "")
    return [name.strip() for name in raw.split(",") if name.strip()]


THINKING_LEVELS = {"minimal", "low", "medium", "high"}
DEFAULT_THINKING_LEVEL = "low"
DEFAULT_TIME_BUDGET_S = 150.0


def thinking_level() -> str:
    """How hard Gemini thinks before answering: GEMINI_THINKING_LEVEL (minimal, low, medium,
    high). Low by default: the schemas and rules carry the structure, and higher levels made a
    run take several minutes."""
    level = os.environ.get("GEMINI_THINKING_LEVEL", "").strip().lower() or DEFAULT_THINKING_LEVEL
    if level not in THINKING_LEVELS:
        raise ConfigError(
            f"GEMINI_THINKING_LEVEL is {level!r}; use one of {', '.join(sorted(THINKING_LEVELS))}."
        )
    return level


def time_budget_seconds() -> float:
    """ARCHDRAFT_TIME_BUDGET_S: a repair or revision round (a full model rewrite) only starts
    when it should still finish inside this many seconds from the start of the run."""
    raw = os.environ.get("ARCHDRAFT_TIME_BUDGET_S", "").strip()
    try:
        return float(raw) if raw else DEFAULT_TIME_BUDGET_S
    except ValueError as exc:
        raise ConfigError(
            f"ARCHDRAFT_TIME_BUDGET_S must be a number of seconds, not {raw!r}."
        ) from exc


def require_credentials() -> None:
    """Fail early with a readable message instead of a stack trace from the SDK."""
    vertex = os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE") or os.environ.get(
        "GOOGLE_GENAI_USE_VERTEXAI",
        "",  # the pre-2026 name, still accepted
    )
    if vertex.upper() in {"TRUE", "1"}:
        return
    if not (os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")):
        raise ConfigError(
            "GOOGLE_API_KEY is not set. Put your Gemini API key in the .env file "
            "at the repository root (see .env.example)."
        )
