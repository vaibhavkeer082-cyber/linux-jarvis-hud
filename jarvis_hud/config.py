"""Configuration and environment loading for JarvisHUD."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

APP_NAME = "JarvisHUD"
CONFIG_DIR = Path("~/.config/jarvis-hud").expanduser()
DEFAULT_ENV_FILE = CONFIG_DIR / ".env"

VALID_BACKENDS = ("auto", "gemini", "openrouter", "offline")
DEFAULT_GEMINI_MODEL = "gemini-3-flash-preview"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
DEFAULT_TIMEOUT = 30.0

_ENV_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_env_file(path: Path) -> dict[str, str]:
    """Read a small ``KEY=VALUE`` dotenv file without mutating ``os.environ``.

    Blank lines, ``#`` comments and an optional leading ``export`` are ignored.
    Surrounding single or double quotes are stripped from values.
    """

    values: dict[str, str] = {}
    try:
        text = path.expanduser().read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, PermissionError, OSError):
        return values

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not _ENV_LINE.match(key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def _read_timeout(raw: str | None) -> float:
    try:
        value = float(raw) if raw else DEFAULT_TIMEOUT
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return max(5.0, min(value, 120.0))


@dataclass(frozen=True)
class Settings:
    """Runtime settings, resolved from the environment and the dotenv file."""

    backend: str = "auto"
    gemini_api_key: str = field(default="", repr=False)
    openrouter_api_key: str = field(default="", repr=False)
    gemini_model: str = DEFAULT_GEMINI_MODEL
    openrouter_model: str = DEFAULT_OPENROUTER_MODEL
    timeout: float = DEFAULT_TIMEOUT
    env_file: str = ""

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        load_file: bool = True,
    ) -> "Settings":
        """Build settings, with real environment variables overriding the file."""

        process_env = dict(os.environ if env is None else env)
        env_file_raw = process_env.get("JARVIS_HUD_ENV_FILE", "").strip()
        env_file = Path(env_file_raw).expanduser() if env_file_raw else DEFAULT_ENV_FILE

        file_values = parse_env_file(env_file) if load_file else {}
        merged = {**file_values, **process_env}

        backend = merged.get("JARVIS_BACKEND", "auto").strip().lower()
        if backend not in VALID_BACKENDS:
            backend = "auto"

        return cls(
            backend=backend,
            gemini_api_key=merged.get("GEMINI_API_KEY", "").strip(),
            openrouter_api_key=merged.get("OPENROUTER_API_KEY", "").strip(),
            gemini_model=merged.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL,
            openrouter_model=merged.get("OPENROUTER_MODEL", "").strip()
            or DEFAULT_OPENROUTER_MODEL,
            timeout=_read_timeout(merged.get("JARVIS_TIMEOUT")),
            env_file=str(env_file),
        )

    def backend_order(self) -> list[str]:
        """Return the LLM backends to try, in priority order.

        ``offline`` is never included here; the planner always appends it as the
        final, key-free fallback.
        """

        if self.backend == "offline":
            return []
        if self.backend == "gemini":
            return ["gemini"] if self.gemini_api_key else []
        if self.backend == "openrouter":
            return ["openrouter"] if self.openrouter_api_key else []
        order: list[str] = []
        if self.gemini_api_key:
            order.append("gemini")
        if self.openrouter_api_key:
            order.append("openrouter")
        return order

    def backend_summary(self) -> str:
        """Short human-readable description for the HUD footer."""

        order = self.backend_order()
        if not order:
            if self.backend in ("gemini", "openrouter") and not (
                self.gemini_api_key if self.backend == "gemini" else self.openrouter_api_key
            ):
                return f"{self.backend.title()} key missing · offline ready"
            return "Offline mode · no key needed"
        display = {"gemini": "Gemini", "openrouter": "OpenRouter"}
        names = " → ".join(display.get(name, name.title()) for name in order)
        return f"{names} + offline fallback"

    def missing_key_hint(self) -> str:
        """Explain a forced backend that has no key configured."""

        if self.backend == "gemini" and not self.gemini_api_key:
            return "GEMINI_API_KEY is not set"
        if self.backend == "openrouter" and not self.openrouter_api_key:
            return "OPENROUTER_API_KEY is not set"
        return ""
