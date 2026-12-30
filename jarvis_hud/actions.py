"""Action schema, validation, and command risk assessment.

The LLM (and the offline planner) only ever emits one of five action types.
Everything is validated here before the executor sees it.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

ACTION_TYPES = (
    "open_app",
    "open_url",
    "youtube_play",
    "create_structure",
    "run_command",
)

MAX_ACTIONS = 6
MAX_STRUCTURE_ENTRIES = 300
MAX_STRUCTURE_DEPTH = 16
MAX_FILE_BYTES = 1_000_000
MAX_URL_LENGTH = 2048
MAX_COMMAND_LENGTH = 4000

_KIND_ALIASES = {
    "open": "open_app",
    "open_app": "open_app",
    "launch": "open_app",
    "launch_app": "open_app",
    "open_application": "open_app",
    "open_url": "open_url",
    "visit_url": "open_url",
    "youtube": "youtube_play",
    "play_youtube": "youtube_play",
    "youtube_play": "youtube_play",
    "create": "create_structure",
    "create_files": "create_structure",
    "create_folders": "create_structure",
    "create_structure": "create_structure",
    "mkdir": "create_structure",
    "run": "run_command",
    "shell": "run_command",
    "run_shell": "run_command",
    "terminal_command": "run_command",
    "run_command": "run_command",
}

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


class ActionValidationError(ValueError):
    """Raised when an action payload is malformed or unsafe to interpret."""


def normalize_url(raw: str) -> str:
    """Validate and normalize an HTTP(S) URL."""

    if not isinstance(raw, str):
        raise ActionValidationError("URL must be a string")
    url = raw.strip()
    if not url:
        raise ActionValidationError("URL is empty")
    if len(url) > MAX_URL_LENGTH:
        raise ActionValidationError("URL is too long")
    if any(ch in url for ch in "\r\n\t\x00"):
        raise ActionValidationError("URL contains control characters")

    if url.startswith("//"):
        url = "https:" + url
    if not _SCHEME_RE.match(url):
        # A scheme without // (mailto:, javascript:, file:) is not accepted.
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)", url) and not re.match(
            r"^[a-zA-Z0-9.-]+:\d", url
        ):
            raise ActionValidationError("Only http:// and https:// URLs are allowed")
        host = urlsplit("//" + url).hostname or ""
        scheme = "http" if host in ("localhost", "127.0.0.1", "::1") else "https"
        url = f"{scheme}://{url}"

    url = url.replace(" ", "%20")
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ActionValidationError("Only http:// and https:// URLs are allowed")
    if not parts.netloc or not parts.hostname:
        raise ActionValidationError("URL has no host")
    try:
        _ = parts.port
    except ValueError as exc:
        raise ActionValidationError("URL has an invalid port") from exc
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def resolve_target_path(raw: str, home: Path | None = None) -> Path:
    """Resolve a user-supplied path against ``home`` (not the process cwd).

    ``~`` and ``~/...`` are expanded against the supplied home directory, which
    also makes the executor easy to test with a temporary home.
    """

    home_path = Path(home) if home is not None else Path.home()
    text = raw.strip()
    if "\x00" in text:
        raise ActionValidationError("Path contains a null byte")
    if text == "~":
        text = str(home_path)
    elif text.startswith("~/"):
        text = str(home_path / text[2:])
    else:
        text = os.path.expandvars(text)
    path = Path(text)
    if not path.is_absolute():
        path = home_path / path
    return Path(os.path.normpath(str(path)))


def normalize_structure(structure: Any) -> dict[str, Any]:
    """Validate a nested folder/file structure and normalize slash-keys.

    A dict is a folder; a string (or list of lines) is a file's contents; an
    empty dict is an empty folder. Keys such as ``"src/main.py"`` are accepted
    and expanded into nested folders.
    """

    if isinstance(structure, list):
        converted: dict[str, Any] = {}
        for item in structure:
            if not isinstance(item, str) or not item.strip():
                raise ActionValidationError("Structure lists may only contain paths")
            converted[item] = {}
        structure = converted
    if not isinstance(structure, dict):
        raise ActionValidationError("Structure must be a JSON object")

    root: dict[str, Any] = {}
    _insert_structure(root, structure, depth=0)
    files, folders = count_structure(root)
    if files + folders > MAX_STRUCTURE_ENTRIES:
        raise ActionValidationError(
            f"Structure is too large (maximum {MAX_STRUCTURE_ENTRIES} entries)"
        )
    return root


def _insert_structure(tree: dict[str, Any], structure: dict[str, Any], depth: int) -> None:
    if depth > MAX_STRUCTURE_DEPTH:
        raise ActionValidationError("Structure is nested too deeply")
    for raw_key, value in structure.items():
        if not isinstance(raw_key, str):
            raise ActionValidationError("Structure keys must be strings")
        key = raw_key.strip()
        if not key or "\x00" in key:
            raise ActionValidationError("Structure contains an empty or invalid name")
        if key.startswith("/") or key.startswith("~"):
            raise ActionValidationError(f"Structure entries must be relative: {key!r}")
        parts = [part for part in key.split("/") if part not in ("", ".")]
        if not parts or any(part == ".." for part in parts):
            raise ActionValidationError(f"Unsafe structure entry: {raw_key!r}")
        if any(len(part) > 255 for part in parts):
            raise ActionValidationError(f"Structure entry name is too long: {raw_key!r}")

        node = tree
        for part in parts[:-1]:
            existing = node.get(part)
            if existing is None:
                existing = {}
                node[part] = existing
            elif not isinstance(existing, dict):
                raise ActionValidationError(f"Path conflict at {part!r}")
            node = existing

        leaf = parts[-1]
        existing_leaf = node.get(leaf)
        if isinstance(value, dict):
            if existing_leaf is not None and not isinstance(existing_leaf, dict):
                raise ActionValidationError(f"Path conflict at {leaf!r}")
            if existing_leaf is None:
                existing_leaf = {}
                node[leaf] = existing_leaf
            _insert_structure(existing_leaf, value, depth + 1)
        else:
            if existing_leaf is not None:
                raise ActionValidationError(f"Duplicate or conflicting path: {raw_key!r}")
            node[leaf] = _file_content(value, raw_key)


def _file_content(value: Any, key: str) -> str:
    if value is None:
        content = ""
    elif isinstance(value, str):
        content = value
    elif isinstance(value, bool):
        content = "true" if value else "false"
    elif isinstance(value, (int, float)):
        content = str(value)
    elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        content = "\n".join(value)
        if content:
            content += "\n"
    else:
        raise ActionValidationError(f"Invalid file content for {key!r}")
    if "\x00" in content:
        raise ActionValidationError(f"File content contains a null byte: {key!r}")
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise ActionValidationError(f"File content is too large: {key!r}")
    return content


def count_structure(structure: dict[str, Any]) -> tuple[int, int]:
    """Return ``(files, folders)`` in a normalized structure."""

    files = folders = 0
    for value in structure.values():
        if isinstance(value, dict):
            folders += 1
            sub_files, sub_folders = count_structure(value)
            files += sub_files
            folders += sub_folders
        else:
            files += 1
    return files, folders


def _clean_text(value: Any, field_name: str, *, max_length: int) -> str:
    if not isinstance(value, str):
        raise ActionValidationError(f"{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ActionValidationError(f"{field_name} cannot be empty")
    if len(text) > max_length:
        raise ActionValidationError(f"{field_name} is too long")
    if any(ch in text for ch in "\x00\r\n"):
        raise ActionValidationError(f"{field_name} contains invalid characters")
    return text


@dataclass(frozen=True)
class Action:
    """One validated action returned by a planner."""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: Any) -> "Action":
        if not isinstance(raw, dict):
            raise ActionValidationError("Each action must be a JSON object")
        raw_kind = raw.get("action", raw.get("type", raw.get("kind", "")))
        if not isinstance(raw_kind, str):
            raise ActionValidationError("Action type must be a string")
        kind_key = raw_kind.strip().lower().replace("-", "_").replace(" ", "_")
        kind = _KIND_ALIASES.get(kind_key)
        if kind is None:
            raise ActionValidationError(f"Unknown action type: {raw_kind!r}")

        nested = raw.get("params", raw.get("arguments", {}))
        if nested is None:
            nested = {}
        if not isinstance(nested, dict):
            raise ActionValidationError("Action params must be an object")
        data = {**raw, **nested}
        data.pop("params", None)
        data.pop("arguments", None)

        if kind == "open_app":
            app = _clean_text(data.get("app", data.get("name", "")), "app", max_length=120)
            return cls(kind, {"app": app})

        if kind == "open_url":
            raw_url = data.get("url", data.get("target", ""))
            return cls(kind, {"url": normalize_url(raw_url)})

        if kind == "youtube_play":
            query = data.get("query", data.get("q", data.get("video", "")))
            query = _clean_text(query, "query", max_length=300)
            if query.startswith(("http://", "https://")):
                # A direct YouTube URL is simply an open_url action.
                return cls("open_url", {"url": normalize_url(query)})
            return cls(kind, {"query": query})

        if kind == "create_structure":
            raw_path = _clean_text(data.get("path", ""), "path", max_length=4096)
            if "structure" in data:
                raw_structure = data["structure"]
            elif "files" in data and isinstance(data["files"], dict):
                raw_structure = data["files"]
            else:
                raw_structure = {}
            structure = normalize_structure(raw_structure)
            return cls(kind, {"path": raw_path, "structure": structure})

        # run_command
        command = data.get("command", data.get("cmd", ""))
        if not isinstance(command, str):
            raise ActionValidationError("command must be a string")
        command = command.strip()
        if not command:
            raise ActionValidationError("command cannot be empty")
        if len(command) > MAX_COMMAND_LENGTH:
            raise ActionValidationError("command is too long")
        if "\x00" in command:
            raise ActionValidationError("command contains a null byte")
        params: dict[str, Any] = {"command": command}
        description = data.get("description")
        if isinstance(description, str) and description.strip():
            params["description"] = description.strip()[:200]
        return cls(kind, params)

    @property
    def summary(self) -> str:
        """A concise title for the HUD action list."""

        if self.kind == "open_app":
            return f"Open app · {self.params['app']}"
        if self.kind == "open_url":
            return f"Open URL · {_shorten(self.params['url'], 64)}"
        if self.kind == "youtube_play":
            return f"Play on YouTube · {_shorten(self.params['query'], 54)}"
        if self.kind == "create_structure":
            files, folders = count_structure(self.params["structure"])
            path = _shorten(self.params["path"], 52)
            if files and folders:
                return f"Create project · {path} ({files} files, {folders} folders)"
            if files:
                return f"Create {files} file{'s' if files != 1 else ''} · {path}"
            if folders:
                return f"Create folders · {path} ({folders})"
            return f"Create folder · {path}"
        return f"Run in terminal · {_shorten(self.params['command'], 58)}"

    @property
    def detail(self) -> str:
        """Secondary text shown under the title."""

        if self.kind == "open_app":
            return "Launch a desktop application"
        if self.kind == "open_url":
            return self.params["url"]
        if self.kind == "youtube_play":
            return "Find the top result and play it in your browser"
        if self.kind == "create_structure":
            return str(self.params["path"])
        if self.params.get("description"):
            return self.params["description"]
        return self.params["command"]

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.kind, **self.params}


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


# ---------------------------------------------------------------------------
# Risk assessment for shell commands
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RiskAssessment:
    requires_confirmation: bool = False
    reasons: tuple[str, ...] = ()
    blocked_reason: str = ""


_SUDO_RE = re.compile(r"(?<![\w-])(?:sudo|doas|pkexec)\b")
_INSTALL_RE = re.compile(
    r"\b(?:install|uninstall|reinstall|upgrade|dist-upgrade|full-upgrade)\b", re.I
)
_PKG_CHANGE_RE = re.compile(
    r"\b(?:apt|apt-get|aptitude|dnf|yum|zypper|pacman|apk|snap|flatpak|brew|nix-env|"
    r"conda|mamba)\b[^\n;&|]*\b(?:remove|purge|erase|autoremove|del)\b",
    re.I,
)
_PACMAN_SYNC_RE = re.compile(r"\bpacman\b[^\n;&|]*\s-[A-Za-z]*S", re.I)
# Matches an ``rm`` invocation whose own command segment contains both a
# recursive flag (-r / -R / --recursive) and a force flag (-f / --force).
_RM_RF_RE = re.compile(
    r"\brm\s+"
    r"(?=[^;&|\n]*(?:-[A-Za-z]*r[A-Za-z]*\b|--recursive\b))"
    r"(?=[^;&|\n]*(?:-[A-Za-z]*f[A-Za-z]*\b|--force\b))",
    re.I,
)
_DISK_WRITE_RE = re.compile(
    r"\b(?:dd\b[^\n;&|]*\bof=/dev/|mkfs(?:\.\w+)?\b|wipefs\b|shred\b[^\n;&|]*/dev/)",
    re.I,
)
_POWER_RE = re.compile(
    r"(?:^|[;&|]\s*|\bsudo\s+)(?:shutdown|reboot|poweroff|halt|init\s+[06])\b",
    re.I,
)
_REMOTE_PIPE_RE = re.compile(
    r"\b(?:curl|wget)\b[^|;\n]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b", re.I
)

_BLOCKED_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
        "fork bomb",
    ),
    (
        re.compile(
            r"""\brm\s+(?:(?:-[A-Za-z]+|--[A-Za-z-]+)\s+)*(?:--no-preserve-root\s+)?"""
            r"""["']?/(?:\*|/+)?["']?(?=\s|$|[;&|])"""
        ),
        "deleting the filesystem root",
    ),
    (
        re.compile(
            r"\b(?:mkfs(?:\.\w+)?|wipefs|fdisk|parted|sfdisk)\b[^\n;&|]*\s/dev/",
            re.I,
        ),
        "formatting or repartitioning a disk device",
    ),
    (
        re.compile(
            r"\bdd\b[^\n;&|]*\bof=/dev/(?:sd|hd|vd|xvd|nvme|mmcblk|disk|loop)", re.I
        ),
        "overwriting a disk device",
    ),
    (
        re.compile(r">\s*/dev/(?:sd|hd|vd|xvd|nvme|mmcblk|disk)", re.I),
        "writing directly to a disk device",
    ),
)


def assess_command(command: str) -> RiskAssessment:
    """Decide whether a shell command needs confirmation or must be blocked.

    ``sudo`` and any install/upgrade/uninstall command always require explicit
    confirmation in the HUD. Other high-impact operations (recursive force
    deletes, disk writes, power commands, remote scripts piped to a shell) are
    confirmed as well. A small set of catastrophic commands is blocked outright.
    """

    text = command.strip()
    if not text:
        return RiskAssessment(blocked_reason="Empty command")

    for pattern, label in _BLOCKED_PATTERNS:
        if pattern.search(text):
            return RiskAssessment(blocked_reason=f"Blocked for safety: {label}")

    reasons: list[str] = []
    if _SUDO_RE.search(text):
        reasons.append("Uses sudo / elevated privileges")
    if _INSTALL_RE.search(text) or _PKG_CHANGE_RE.search(text) or _PACMAN_SYNC_RE.search(text):
        reasons.append("Installs, removes, or upgrades software")
    if _RM_RF_RE.search(text):
        reasons.append("Recursively and forcefully deletes files")
    if _DISK_WRITE_RE.search(text):
        reasons.append("Writes to a disk device")
    if _POWER_RE.search(text):
        reasons.append("Restarts or powers off the machine")
    if _REMOTE_PIPE_RE.search(text):
        reasons.append("Pipes a remote script into a shell")

    return RiskAssessment(requires_confirmation=bool(reasons), reasons=tuple(reasons))


def assess_action(action: Action) -> RiskAssessment:
    if action.kind != "run_command":
        return RiskAssessment()
    return assess_command(action.params["command"])
