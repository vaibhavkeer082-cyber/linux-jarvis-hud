"""Execute validated JarvisHUD actions.

Every launcher is invoked with an argument list (never ``shell=True``), in a
new session, so closing the HUD never kills an app, browser, or terminal it
opened. Shell commands themselves are intentionally handed to a real terminal
window and run through bash there, keeping the HUD responsive and the output
visible to the user.
"""

from __future__ import annotations

import configparser
import os
import re
import shlex
import shutil
import subprocess
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .actions import (
    Action,
    ActionValidationError,
    assess_action,
    count_structure,
    normalize_url,
    resolve_target_path,
)
from .youtube import resolve_video

_DEVNULL = subprocess.DEVNULL

# Common friendly names mapped to executable candidates. The first one found
# on PATH wins. Desktop-entry matching still runs as a second chance.
_APP_ALIASES: dict[str, list[str]] = {
    "firefox": ["firefox", "firefox-esr"],
    "mozilla firefox": ["firefox", "firefox-esr"],
    "chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
    "google chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
    "chromium": ["chromium", "chromium-browser"],
    "brave": ["brave-browser", "brave"],
    "edge": ["microsoft-edge", "microsoft-edge-stable"],
    "code": ["code", "codium", "code-insiders"],
    "vs code": ["code", "codium", "code-insiders"],
    "vscode": ["code", "codium", "code-insiders"],
    "visual studio code": ["code", "codium", "code-insiders"],
    "vscodium": ["codium"],
    "text editor": ["gnome-text-editor", "gedit", "kate", "mousepad", "xed", "pluma", "geany"],
    "editor": ["gnome-text-editor", "gedit", "kate", "mousepad", "xed", "pluma", "geany"],
    "calculator": ["gnome-calculator", "kcalc", "qalculate-gtk", "galculator", "mate-calc"],
    "calc": ["gnome-calculator", "kcalc", "qalculate-gtk", "galculator", "mate-calc"],
    "settings": [
        "gnome-control-center",
        "systemsettings",
        "systemsettings5",
        "xfce4-settings-manager",
        "cinnamon-settings",
    ],
    "system settings": [
        "gnome-control-center",
        "systemsettings",
        "systemsettings5",
        "xfce4-settings-manager",
        "cinnamon-settings",
    ],
    "spotify": ["spotify"],
    "discord": ["discord"],
    "telegram": ["telegram-desktop", "telegram"],
    "vlc": ["vlc"],
    "gimp": ["gimp"],
    "libreoffice": ["libreoffice", "soffice"],
    "blender": ["blender"],
    "obs": ["obs"],
    "obs studio": ["obs"],
}

_TERMINAL_CANDIDATES = (
    "x-terminal-emulator",
    "gnome-terminal",
    "kgx",
    "konsole",
    "xfce4-terminal",
    "kitty",
    "alacritty",
    "wezterm",
    "foot",
    "tilix",
    "mate-terminal",
    "lxterminal",
    "terminator",
    "xterm",
)

_DASHDASH_TERMINALS = {"gnome-terminal", "kgx", "mate-terminal"}
_DIRECT_TERMINALS = {"kitty", "foot"}
_WEZTERM_TERMINALS = {"wezterm"}
_REMAINDER_X_TERMINALS = {"xfce4-terminal", "terminator"}
_SINGLE_E_TERMINALS = {"lxterminal", "sakura"}

_FIELD_CODE_RE = re.compile(r"%[fFuUdDnNickvm]")


class ActionExecutionError(RuntimeError):
    """A user-presentable execution failure."""


@dataclass(frozen=True)
class ExecutionResult:
    ok: bool
    detail: str
    action: Action | None = None


@dataclass(frozen=True)
class _TerminalLaunch:
    argv: list[str]
    name: str


def build_terminal_script(command: str) -> str:
    """Wrap a command so its output stays visible in a new terminal."""

    return (
        'cd "$HOME" 2>/dev/null || true\n'
        f"{command}\n"
        "__jarvis_status=$?\n"
        "printf '\\n\\033[1;36mJarvisHUD\\033[0m · exit code %s — you can close this window.\\n' "
        '"$__jarvis_status"\n'
        'exec "${SHELL:-/bin/bash}" -l\n'
    )


def _terminal_argv_for(
    base_command: list[str], script: str
) -> list[str]:
    """Build terminal-specific argv for running ``script`` with bash."""

    name = Path(base_command[0]).name
    shell_cmd = ["bash", "-c", script]
    if name in _DASHDASH_TERMINALS:
        return [*base_command, "--", *shell_cmd]
    if name in _DIRECT_TERMINALS:
        return [*base_command, *shell_cmd]
    if name in _WEZTERM_TERMINALS:
        return [*base_command, "start", "--", *shell_cmd]
    if name in _REMAINDER_X_TERMINALS:
        return [*base_command, "-x", *shell_cmd]
    if name in _SINGLE_E_TERMINALS:
        quoted = "bash -c " + shlex.quote(script)
        return [*base_command, "-e", quoted]
    # xterm, konsole, alacritty, urxvt, st, tilix, x-terminal-emulator, ...
    return [*base_command, "-e", *shell_cmd]


class Executor:
    """Runs actions and reports one :class:`ExecutionResult` per action."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        env: Mapping[str, str] | None = None,
        which: Callable[[str], str | None] = shutil.which,
        popen: Callable[..., Any] = subprocess.Popen,
        terminal_check_delay: float = 0.18,
        youtube_timeout: float = 12.0,
    ) -> None:
        self.home = Path(home).expanduser() if home is not None else Path.home()
        self.env = os.environ if env is None else env
        self.which = which
        self.popen = popen
        self.terminal_check_delay = terminal_check_delay
        self.youtube_timeout = youtube_timeout

    # -- public API ---------------------------------------------------------

    def execute(self, actions: list[Action], *, confirmed: bool = False) -> list[ExecutionResult]:
        """Execute actions in order. A failure never stops the remaining ones."""

        results: list[ExecutionResult] = []
        for action in actions:
            risk = assess_action(action)
            if risk.blocked_reason:
                results.append(ExecutionResult(False, risk.blocked_reason, action))
                continue
            if risk.requires_confirmation and not confirmed:
                results.append(
                    ExecutionResult(
                        False,
                        "Confirmation required before running this command.",
                        action,
                    )
                )
                continue
            try:
                detail = self._execute_one(action)
                results.append(ExecutionResult(True, detail, action))
            except ActionExecutionError as exc:
                results.append(ExecutionResult(False, str(exc), action))
            except Exception as exc:  # keep the HUD alive on unexpected errors
                results.append(
                    ExecutionResult(False, f"Unexpected error: {exc}", action)
                )
        return results

    # -- dispatch -----------------------------------------------------------

    def _execute_one(self, action: Action) -> str:
        if action.kind == "open_app":
            return self._open_app(action.params["app"])
        if action.kind == "open_url":
            return self._open_url(normalize_url(action.params["url"]))
        if action.kind == "youtube_play":
            return self._youtube_play(action.params["query"])
        if action.kind == "create_structure":
            return self._create_structure(action.params["path"], action.params["structure"])
        if action.kind == "run_command":
            return self._run_command(action.params["command"])
        raise ActionExecutionError(f"Unsupported action: {action.kind}")

    # -- process helpers ----------------------------------------------------

    def _spawn(self, argv: list[str]) -> Any:
        return self.popen(
            argv,
            stdin=_DEVNULL,
            stdout=_DEVNULL,
            stderr=_DEVNULL,
            start_new_session=True,
            close_fds=True,
        )

    def _open_with_xdg(self, target: str) -> None:
        opener = self.which("xdg-open")
        if opener:
            self._spawn([opener, target])
            return
        gio = self.which("gio")
        if gio:
            self._spawn([gio, "open", target])
            return
        raise ActionExecutionError("Neither xdg-open nor gio is available to open that.")

    # -- open URL -----------------------------------------------------------

    def _open_url(self, url: str) -> str:
        self._open_with_xdg(url)
        return f"Opened {url}"

    # -- open app -----------------------------------------------------------

    def _open_app(self, app: str) -> str:
        query = " ".join(app.split()).strip()
        if not query:
            raise ActionExecutionError("No app name was given.")
        key = query.casefold().strip(" .")

        if key in (
            "browser",
            "my browser",
            "web browser",
            "default browser",
            "my web browser",
            "internet browser",
        ):
            self._open_with_xdg("https://www.google.com")
            return "Opened the default browser"

        if key in ("file manager", "files", "my files", "file browser", "explorer"):
            self._open_with_xdg(str(self.home))
            return "Opened the file manager"

        if key in (
            "terminal",
            "term",
            "shell",
            "console",
            "command prompt",
            "terminal window",
            "new terminal",
            "new terminal window",
        ):
            self._open_terminal_window(
                'cd "$HOME" 2>/dev/null || true\nexec "${SHELL:-/bin/bash}" -l\n'
            )
            return "Opened a terminal window"

        # 1) Direct executable name (single token only; no flags are accepted).
        if not any(ch.isspace() for ch in query):
            direct = self.which(query)
            if direct:
                self._spawn([direct])
                return f"Launched {query}"

        # 2) Friendly alias -> known executable candidates.
        candidates = _APP_ALIASES.get(key)
        if candidates is None and query.casefold().endswith(" browser"):
            base = query[: -len(" browser")].strip()
            candidates = _APP_ALIASES.get(base.casefold()) or [base]
        if candidates:
            for candidate in candidates:
                found = self.which(candidate)
                if found:
                    self._spawn([found])
                    return f"Launched {candidate}"

        # 3) Installed .desktop entries (matches file stem or display name).
        desktop = self._find_desktop_entry(query)
        if desktop is not None:
            argv, display_name = desktop
            self._spawn(argv)
            return f"Launched {display_name}"

        # 4) Flatpak application IDs such as org.mozilla.firefox.
        flatpak = self.which("flatpak")
        if flatpak and re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+", query):
            self._spawn([flatpak, "run", query])
            return f"Launched {query} via Flatpak"

        raise ActionExecutionError(
            f"No desktop app or executable named “{query}” was found."
        )

    def _desktop_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        data_home = self.env.get("XDG_DATA_HOME")
        dirs.append(
            Path(data_home).expanduser() / "applications"
            if data_home
            else self.home / ".local" / "share" / "applications"
        )
        data_dirs = self.env.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
        for entry in data_dirs.split(":"):
            if entry.strip():
                dirs.append(Path(entry).expanduser() / "applications")
        dirs.extend(
            [
                self.home / ".local/share/flatpak/exports/share/applications",
                Path("/var/lib/flatpak/exports/share/applications"),
            ]
        )
        seen: set[Path] = set()
        unique: list[Path] = []
        for directory in dirs:
            if directory not in seen and directory.is_dir():
                seen.add(directory)
                unique.append(directory)
        return unique

    def _find_desktop_entry(self, query: str) -> tuple[list[str], str] | None:
        wanted = query.casefold().strip()
        if wanted.endswith(".desktop"):
            wanted = wanted[: -len(".desktop")]
        stem_matches: list[tuple[list[str], str]] = []
        name_matches: list[tuple[list[str], str]] = []

        for directory in self._desktop_dirs():
            try:
                files = sorted(directory.rglob("*.desktop"))
            except OSError:
                continue
            for path in files:
                try:
                    raw = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                entry = _parse_desktop_entry(raw)
                if entry is None:
                    continue
                argv, name, generic, no_display, try_exec = entry
                if no_display:
                    continue
                if try_exec and not (Path(try_exec).is_file() or self.which(try_exec)):
                    continue
                if argv and not (Path(argv[0]).is_file() or self.which(argv[0])):
                    continue
                stem = path.stem.casefold()
                # Flatpak desktop files live in nested folders and use the app ID.
                names = {stem, name.casefold()}
                if generic:
                    names.add(generic.casefold())
                if wanted in (stem, name.casefold()):
                    stem_matches.append((argv, name))
                elif wanted in names:
                    name_matches.append((argv, name))
            if stem_matches:
                break
        if stem_matches:
            return stem_matches[0]
        if name_matches:
            return name_matches[0]
        return None

    # -- YouTube ------------------------------------------------------------

    def _youtube_play(self, query: str) -> str:
        result = resolve_video(query, timeout=self.youtube_timeout)
        self._open_with_xdg(result.url)
        if result.direct:
            label = result.title or result.query
            return f'Playing “{label}” on YouTube · {result.url}'
        return f'Could not pick the top result; opened YouTube search for “{query}”.'

    # -- create files/folders ----------------------------------------------

    def _create_structure(self, raw_path: str, structure: dict[str, Any]) -> str:
        try:
            root = resolve_target_path(raw_path, self.home)
        except ActionValidationError as exc:
            raise ActionExecutionError(str(exc)) from exc

        if root.exists() and not root.is_dir():
            raise ActionExecutionError(f"Target exists and is not a folder: {self._display_path(root)}")

        directories: list[Path] = [root]
        files: list[tuple[Path, str]] = []

        def walk(tree: dict[str, Any], base: Path) -> None:
            for name, value in tree.items():
                child = base / name
                if isinstance(value, dict):
                    directories.append(child)
                    walk(value, child)
                else:
                    files.append((child, value))

        walk(structure, root)

        for directory in directories:
            if directory.exists() and not directory.is_dir():
                raise ActionExecutionError(
                    f"Cannot create folder because a file is in the way: {self._display_path(directory)}"
                )
        for file_path, _ in files:
            if file_path.exists() and file_path.is_dir():
                raise ActionExecutionError(
                    f"Cannot write file because a folder is in the way: {self._display_path(file_path)}"
                )

        updated = sum(1 for file_path, _ in files if file_path.exists())
        try:
            for directory in sorted(directories, key=lambda p: len(p.parts)):
                directory.mkdir(parents=True, exist_ok=True)
            for file_path, content in files:
                file_path.write_text(content, encoding="utf-8")
        except OSError as exc:
            reason = exc.strerror or str(exc)
            raise ActionExecutionError(f"Could not create structure: {reason}") from exc

        files_count, folders_count = count_structure(structure)
        location = self._display_path(root)
        if files_count == 0 and folders_count == 0:
            return f"Created folder {location}"

        parts: list[str] = []
        if files_count:
            file_label = f"{files_count} file{'s' if files_count != 1 else ''}"
            if updated:
                file_label += f" ({updated} updated)"
            parts.append(file_label)
        if folders_count:
            parts.append(f"{folders_count} folder{'s' if folders_count != 1 else ''}")
        return f"Created {' and '.join(parts)} in {location}"

    def _display_path(self, path: Path) -> str:
        try:
            relative = path.relative_to(self.home)
        except ValueError:
            return str(path)
        return "~" if str(relative) == "." else f"~/{relative}"

    # -- shell commands in a terminal --------------------------------------

    def _run_command(self, command: str) -> str:
        script = build_terminal_script(command)
        name = self._open_terminal_window(script)
        first_line = command.strip().splitlines()[0]
        if len(first_line) > 60:
            first_line = first_line[:59] + "…"
        return f"Started in {name} · {first_line}"

    def _terminal_candidates(self) -> list[_TerminalLaunch]:
        candidates: list[_TerminalLaunch] = []
        seen: set[tuple[str, ...]] = set()

        def add(base_command: list[str]) -> None:
            if not base_command:
                return
            executable = self.which(base_command[0])
            if not executable:
                return
            resolved = [executable, *base_command[1:]]
            marker = tuple(resolved)
            if marker not in seen:
                seen.add(marker)
                candidates.append(
                    _TerminalLaunch(argv=resolved, name=Path(base_command[0]).name)
                )

        override = self.env.get("JARVIS_HUD_TERMINAL") or self.env.get("TERMINAL")
        if override:
            try:
                parts = shlex.split(override)
            except ValueError:
                parts = []
            if parts:
                add(parts)
        for name in _TERMINAL_CANDIDATES:
            add([name])
        return candidates

    def _open_terminal_window(self, script: str) -> str:
        candidates = self._terminal_candidates()
        if not candidates:
            raise ActionExecutionError(
                "No terminal emulator was found. Install one (for example gnome-terminal, "
                "konsole, xfce4-terminal, kitty, or xterm) or set $TERMINAL."
            )

        errors: list[str] = []
        for candidate in candidates:
            argv = _terminal_argv_for(candidate.argv, script)
            try:
                process = self._spawn(argv)
            except OSError as exc:
                errors.append(f"{candidate.name}: {exc.strerror or exc}")
                continue

            if self.terminal_check_delay > 0 and hasattr(process, "poll"):
                time.sleep(self.terminal_check_delay)
                returncode = process.poll()
                if returncode not in (None, 0):
                    errors.append(f"{candidate.name}: exited with status {returncode}")
                    continue
            return candidate.name

        detail = errors[-1] if errors else "unknown error"
        raise ActionExecutionError(f"Could not open a terminal window ({detail}).")


def _parse_desktop_entry(raw: str) -> tuple[list[str], str, str, bool, str] | None:
    """Return ``(argv, name, generic_name, no_display, try_exec)``."""

    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # type: ignore[assignment]
    try:
        parser.read_string(raw)
    except (configparser.Error, ValueError):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    section = parser["Desktop Entry"]
    if section.get("Type", "Application").strip() != "Application":
        return None
    exec_line = section.get("Exec", "").strip()
    if not exec_line:
        return None
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        return None
    argv: list[str] = []
    for token in tokens:
        if token == "%i":
            continue
        cleaned = _FIELD_CODE_RE.sub("", token).replace("%%", "%")
        if cleaned:
            argv.append(cleaned)
    if not argv:
        return None
    name = section.get("Name", "").strip() or Path(argv[0]).name
    generic = section.get("GenericName", "").strip()
    no_display = section.get("NoDisplay", "false").strip().lower() == "true"
    try_exec = section.get("TryExec", "").strip()
    return argv, name, generic, no_display, try_exec
