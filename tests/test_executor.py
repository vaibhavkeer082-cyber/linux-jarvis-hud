"""Tests for action execution, terminal launch argv, and file creation."""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from jarvis_hud.actions import Action, ActionValidationError
from jarvis_hud.executor import (
    Executor,
    _parse_desktop_entry,
    _terminal_argv_for,
    build_terminal_script,
)
from jarvis_hud.youtube import YouTubeResult


class FakeProcess:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.polled = False

    def poll(self):
        self.polled = True
        return self.returncode


class FakePopen:
    """Record spawn calls and hand out scripted processes."""

    def __init__(self, processes=None):
        self.calls: list[tuple[list[str], dict]] = []
        self.processes = list(processes or [])

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if self.processes:
            return self.processes.pop(0)
        return FakeProcess(None)


def make_executor(tmp_path: Path, *, which_map=None, processes=None, env=None, **kwargs) -> tuple[Executor, FakePopen]:
    which_map = which_map or {}
    popen = FakePopen(processes)
    kwargs.setdefault("terminal_check_delay", 0)
    kwargs.setdefault("youtube_timeout", 1)
    executor = Executor(
        home=tmp_path,
        env={} if env is None else env,
        which=lambda name: which_map.get(name),
        popen=popen,
        **kwargs,
    )
    return executor, popen


# ---------------------------------------------------------------------------
# Terminal command construction
# ---------------------------------------------------------------------------


def test_build_terminal_script_runs_command_then_keeps_shell_open():
    script = build_terminal_script("sudo apt-get install -y htop")
    lines = script.splitlines()
    assert lines[0] == 'cd "$HOME" 2>/dev/null || true'
    assert lines[1] == "sudo apt-get install -y htop"
    assert "__jarvis_status=$?" in script
    assert "exit code" in script
    assert 'exec "${SHELL:-/bin/bash}" -l' in script


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        (["/usr/bin/gnome-terminal"], ["/usr/bin/gnome-terminal", "--", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/kgx"], ["/usr/bin/kgx", "--", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/mate-terminal"], ["/usr/bin/mate-terminal", "--", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/kitty"], ["/usr/bin/kitty", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/foot"], ["/usr/bin/foot", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/wezterm"], ["/usr/bin/wezterm", "start", "--", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/xfce4-terminal"], ["/usr/bin/xfce4-terminal", "-x", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/terminator"], ["/usr/bin/terminator", "-x", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/xterm"], ["/usr/bin/xterm", "-e", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/konsole"], ["/usr/bin/konsole", "-e", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/alacritty"], ["/usr/bin/alacritty", "-e", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/x-terminal-emulator"], ["/usr/bin/x-terminal-emulator", "-e", "bash", "-c", "SCRIPT"]),
        (["/usr/bin/tilix"], ["/usr/bin/tilix", "-e", "bash", "-c", "SCRIPT"]),
    ],
)
def test_terminal_argv_variants(base, expected):
    assert _terminal_argv_for(base, "SCRIPT") == expected


@pytest.mark.parametrize("name", ["lxterminal", "sakura"])
def test_single_e_terminals_receive_one_quoted_command_string(name):
    script = "echo 'hi there'"
    argv = _terminal_argv_for([f"/usr/bin/{name}"], script)
    assert argv[:2] == [f"/usr/bin/{name}", "-e"]
    assert len(argv) == 3
    assert argv[2].startswith("bash -c ")
    # The whole script is safely quoted as a single shell argument.
    assert shlex.split(argv[2]) == ["bash", "-c", script]


def test_custom_override_name_uses_default_e_form():
    argv = _terminal_argv_for(["/opt/bin/myterm", "--flag"], "SCRIPT")
    assert argv == ["/opt/bin/myterm", "--flag", "-e", "bash", "-c", "SCRIPT"]


# ---------------------------------------------------------------------------
# Desktop entry parsing
# ---------------------------------------------------------------------------


def test_parse_desktop_entry_strips_field_codes_and_handles_percent_escape():
    entry = _parse_desktop_entry(
        """
[Desktop Entry]
Type=Application
Name=Example App
GenericName=Example Viewer
Exec=/usr/bin/example --new-window %U --label=100%% %i
NoDisplay=false
"""
    )
    assert entry == (
        ["/usr/bin/example", "--new-window", "--label=100%"],
        "Example App",
        "Example Viewer",
        False,
        "",
    )


@pytest.mark.parametrize(
    "raw",
    [
        "[Desktop Entry]\nType=Link\nName=Site\nURL=https://example.com\n",
        "[Desktop Entry]\nType=Application\nName=No Exec\n",
        "not an ini file",
        "[Other]\nKey=Value\n",
    ],
)
def test_parse_desktop_entry_rejects_non_application_entries(raw):
    assert _parse_desktop_entry(raw) is None


# ---------------------------------------------------------------------------
# open_url / open_app
# ---------------------------------------------------------------------------


def test_open_url_uses_xdg_open_and_detaches(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"xdg-open": "/usr/bin/xdg-open"})
    results = executor.execute([Action.from_raw({"action": "open_url", "url": "example.com"})])
    assert results[0].ok
    assert results[0].detail == "Opened https://example.com"
    argv, kwargs = popen.calls[0]
    assert argv == ["/usr/bin/xdg-open", "https://example.com"]
    assert kwargs["start_new_session"] is True
    assert kwargs["stdin"] is not None  # DEVNULL
    assert "shell" not in kwargs


def test_open_url_falls_back_to_gio(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"gio": "/usr/bin/gio"})
    results = executor.execute([Action.from_raw({"action": "open_url", "url": "https://example.com"})])
    assert results[0].ok
    assert popen.calls[0][0] == ["/usr/bin/gio", "open", "https://example.com"]


def test_open_url_without_opener_reports_error(tmp_path):
    executor, popen = make_executor(tmp_path)
    results = executor.execute([Action.from_raw({"action": "open_url", "url": "https://example.com"})])
    assert not results[0].ok
    assert "Neither xdg-open nor gio" in results[0].detail
    assert popen.calls == []


def test_open_app_direct_executable(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"firefox": "/usr/bin/firefox", "xdg-open": "/usr/bin/xdg-open"},
    )
    results = executor.execute([Action.from_raw({"action": "open_app", "app": "firefox"})])
    assert results[0].ok
    assert results[0].detail == "Launched firefox"
    assert popen.calls[0][0] == ["/usr/bin/firefox"]


def test_open_app_alias_uses_candidate_list(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"code": "/usr/bin/code"},
    )
    results = executor.execute(
        [Action.from_raw({"action": "open_app", "app": "Visual Studio Code"})]
    )
    assert results[0].ok
    assert results[0].detail == "Launched code"
    assert popen.calls[0][0] == ["/usr/bin/code"]


def test_open_app_browser_and_file_manager_shortcuts(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"xdg-open": "/usr/bin/xdg-open"})
    results = executor.execute(
        [
            Action.from_raw({"action": "open_app", "app": "my browser"}),
            Action.from_raw({"action": "open_app", "app": "file manager"}),
        ]
    )
    assert [r.ok for r in results] == [True, True]
    assert popen.calls[0][0] == ["/usr/bin/xdg-open", "https://www.google.com"]
    assert popen.calls[1][0] == ["/usr/bin/xdg-open", str(tmp_path)]


def test_open_app_desktop_entry(tmp_path):
    data_home = tmp_path / "share"
    applications = data_home / "applications"
    applications.mkdir(parents=True)
    (applications / "custom.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Custom App\n"
        "Exec=/usr/bin/customapp --flag %U\n",
        encoding="utf-8",
    )
    executor, popen = make_executor(
        tmp_path,
        which_map={"/usr/bin/customapp": "/usr/bin/customapp"},
        env={"XDG_DATA_HOME": str(data_home), "XDG_DATA_DIRS": ""},
    )
    results = executor.execute([Action.from_raw({"action": "open_app", "app": "custom app"})])
    assert results[0].ok
    assert results[0].detail == "Launched Custom App"
    assert popen.calls[0][0] == ["/usr/bin/customapp", "--flag"]


def test_open_app_ignores_hidden_and_broken_desktop_entries(tmp_path):
    data_home = tmp_path / "share"
    applications = data_home / "applications"
    applications.mkdir(parents=True)
    (applications / "hidden.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Hidden\nExec=/usr/bin/hidden\nNoDisplay=true\n",
        encoding="utf-8",
    )
    (applications / "broken.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Broken\nExec=/usr/bin/broken\nTryExec=/missing/tryexec\n",
        encoding="utf-8",
    )
    (applications / "missing.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Missing\nExec=/usr/bin/not-installed\n",
        encoding="utf-8",
    )
    executor, popen = make_executor(
        tmp_path,
        env={"XDG_DATA_HOME": str(data_home), "XDG_DATA_DIRS": ""},
    )
    for app in ("hidden", "broken", "missing"):
        result = executor.execute([Action.from_raw({"action": "open_app", "app": app})])[0]
        assert not result.ok
        assert "No desktop app or executable" in result.detail
    assert popen.calls == []


def test_open_app_flatpak_id(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"flatpak": "/usr/bin/flatpak"})
    results = executor.execute(
        [Action.from_raw({"action": "open_app", "app": "org.mozilla.firefox"})]
    )
    assert results[0].ok
    assert results[0].detail == "Launched org.mozilla.firefox via Flatpak"
    assert popen.calls[0][0] == ["/usr/bin/flatpak", "run", "org.mozilla.firefox"]


def test_open_app_unknown_reports_friendly_error(tmp_path):
    executor, popen = make_executor(tmp_path)
    results = executor.execute([Action.from_raw({"action": "open_app", "app": "definitely-not-installed"})])
    assert not results[0].ok
    assert "No desktop app or executable" in results[0].detail
    assert popen.calls == []


def test_open_app_terminal_uses_terminal_emulator(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"kitty": "/usr/bin/kitty"},
        env={"TERMINAL": "kitty"},
    )
    results = executor.execute([Action.from_raw({"action": "open_app", "app": "terminal"})])
    assert results[0].ok
    assert results[0].detail == "Opened a terminal window"
    argv = popen.calls[0][0]
    assert argv[:2] == ["/usr/bin/kitty", "bash"]
    assert argv[2] == "-c"
    assert 'exec "${SHELL:-/bin/bash}" -l' in argv[3]


# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------


def test_youtube_play_opens_watch_url_for_direct_result(tmp_path, monkeypatch):
    executor, popen = make_executor(tmp_path, which_map={"xdg-open": "/usr/bin/xdg-open"})
    monkeypatch.setattr(
        "jarvis_hud.executor.resolve_video",
        lambda query, timeout: YouTubeResult(
            query=query,
            url="https://www.youtube.com/watch?v=kQMaJqAVNxk",
            video_id="kQMaJqAVNxk",
            title="lofi hip hop radio",
            direct=True,
        ),
    )
    results = executor.execute([Action.from_raw({"action": "youtube_play", "query": "lofi"})])
    assert results[0].ok
    assert "Playing “lofi hip hop radio”" in results[0].detail
    assert popen.calls[0][0] == [
        "/usr/bin/xdg-open",
        "https://www.youtube.com/watch?v=kQMaJqAVNxk",
    ]


def test_youtube_play_falls_back_to_search_page(tmp_path, monkeypatch):
    executor, popen = make_executor(tmp_path, which_map={"xdg-open": "/usr/bin/xdg-open"})
    monkeypatch.setattr(
        "jarvis_hud.executor.resolve_video",
        lambda query, timeout: YouTubeResult(
            query=query,
            url="https://www.youtube.com/results?search_query=lofi",
            direct=False,
        ),
    )
    results = executor.execute([Action.from_raw({"action": "youtube_play", "query": "lofi"})])
    assert results[0].ok
    assert "opened YouTube search" in results[0].detail
    assert popen.calls[0][0][1] == "https://www.youtube.com/results?search_query=lofi"


# ---------------------------------------------------------------------------
# create_structure
# ---------------------------------------------------------------------------


def test_create_structure_creates_nested_files_and_folders(tmp_path):
    executor, popen = make_executor(tmp_path)
    action = Action.from_raw(
        {
            "action": "create_structure",
            "path": "~/projects/demo",
            "structure": {
                "README.md": "# Demo\n",
                "src": {"main.py": "print('hi')\n", "lib": {"__init__.py": ""}},
                "docs": {},
            },
        }
    )
    result = executor.execute([action])[0]
    assert result.ok
    root = tmp_path / "projects" / "demo"
    assert (root / "README.md").read_text(encoding="utf-8") == "# Demo\n"
    assert (root / "src" / "main.py").read_text(encoding="utf-8") == "print('hi')\n"
    assert (root / "src" / "lib" / "__init__.py").read_text(encoding="utf-8") == ""
    assert (root / "docs").is_dir()
    assert "3 files" in result.detail
    assert "3 folders" in result.detail
    assert "~/projects/demo" in result.detail
    assert popen.calls == []


def test_create_structure_counts_updated_files(tmp_path):
    root = tmp_path / "demo"
    root.mkdir()
    (root / "a.txt").write_text("old", encoding="utf-8")
    executor, _ = make_executor(tmp_path)
    action = Action.from_raw(
        {"action": "create_structure", "path": "~/demo", "structure": {"a.txt": "new", "b.txt": "x"}}
    )
    result = executor.execute([action])[0]
    assert result.ok
    assert (root / "a.txt").read_text(encoding="utf-8") == "new"
    assert "2 files (1 updated)" in result.detail


def test_create_empty_folder(tmp_path):
    executor, _ = make_executor(tmp_path)
    action = Action.from_raw({"action": "create_structure", "path": "~/empty/dir", "structure": {}})
    result = executor.execute([action])[0]
    assert result.ok
    assert (tmp_path / "empty" / "dir").is_dir()
    assert result.detail == "Created folder ~/empty/dir"


def test_create_structure_conflict_with_existing_file_does_not_write_anything(tmp_path):
    root = tmp_path / "demo"
    root.mkdir()
    (root / "src").write_text("I am a file", encoding="utf-8")
    executor, _ = make_executor(tmp_path)
    action = Action.from_raw(
        {
            "action": "create_structure",
            "path": "~/demo",
            "structure": {"README.md": "hi", "src": {"main.py": "x"}},
        }
    )
    result = executor.execute([action])[0]
    assert not result.ok
    assert "file is in the way" in result.detail
    assert not (root / "README.md").exists()


def test_create_structure_rejects_target_that_is_a_file(tmp_path):
    (tmp_path / "demo").write_text("file", encoding="utf-8")
    executor, _ = make_executor(tmp_path)
    action = Action.from_raw({"action": "create_structure", "path": "~/demo", "structure": {}})
    result = executor.execute([action])[0]
    assert not result.ok
    assert "Target exists and is not a folder" in result.detail


def test_create_structure_reports_os_errors(tmp_path):
    executor, _ = make_executor(tmp_path)
    # A read-only parent makes mkdir fail for non-root users; skip if running as root.
    if hasattr(__import__("os"), "geteuid") and __import__("os").geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    readonly = tmp_path / "readonly"
    readonly.mkdir(mode=0o500)
    action = Action.from_raw({"action": "create_structure", "path": "~/readonly/x", "structure": {}})
    result = executor.execute([action])[0]
    assert not result.ok
    assert "Could not create structure" in result.detail


def test_create_structure_relative_path_resolves_against_home(tmp_path):
    executor, _ = make_executor(tmp_path)
    action = Action.from_raw({"action": "create_structure", "path": "relative/demo", "structure": {}})
    result = executor.execute([action])[0]
    assert result.ok
    assert (tmp_path / "relative" / "demo").is_dir()


# ---------------------------------------------------------------------------
# run_command confirmation, blocking, and terminal launch
# ---------------------------------------------------------------------------


def test_risky_command_without_confirmation_is_refused(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"kitty": "/usr/bin/kitty"}, env={"TERMINAL": "kitty"})
    action = Action.from_raw({"action": "run_command", "command": "sudo apt-get install -y htop"})
    result = executor.execute([action])[0]
    assert not result.ok
    assert result.detail == "Confirmation required before running this command."
    assert popen.calls == []


def test_risky_command_after_confirmation_runs_in_new_terminal(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"kitty": "/usr/bin/kitty"}, env={"TERMINAL": "kitty"})
    action = Action.from_raw(
        {"action": "run_command", "command": "sudo apt-get install -y htop", "description": "Install htop"}
    )
    result = executor.execute([action], confirmed=True)[0]
    assert result.ok
    assert result.detail == "Started in kitty · sudo apt-get install -y htop"
    argv = popen.calls[0][0]
    assert argv[:3] == ["/usr/bin/kitty", "bash", "-c"]
    assert "sudo apt-get install -y htop" in argv[3]
    assert kwargs_is_detached(popen.calls[0][1])


def kwargs_is_detached(kwargs: dict) -> bool:
    return kwargs.get("start_new_session") is True and "shell" not in kwargs


def test_blocked_command_is_never_run_even_when_confirmed(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"kitty": "/usr/bin/kitty"}, env={"TERMINAL": "kitty"})
    action = Action.from_raw({"action": "run_command", "command": "rm -rf /"})
    result = executor.execute([action], confirmed=True)[0]
    assert not result.ok
    assert result.detail.startswith("Blocked for safety:")
    assert popen.calls == []


def test_safe_command_runs_without_confirmation(tmp_path):
    executor, popen = make_executor(tmp_path, which_map={"xterm": "/usr/bin/xterm"}, env={"TERMINAL": "xterm"})
    action = Action.from_raw({"action": "run_command", "command": "echo hello"})
    result = executor.execute([action])[0]
    assert result.ok
    assert result.detail == "Started in xterm · echo hello"
    assert popen.calls[0][0][:2] == ["/usr/bin/xterm", "-e"]


def test_long_commands_are_truncated_in_result_detail(tmp_path):
    executor, _ = make_executor(tmp_path, which_map={"kitty": "/usr/bin/kitty"}, env={"TERMINAL": "kitty"})
    command = "echo " + "x" * 100
    result = executor.execute([Action.from_raw({"action": "run_command", "command": command})])[0]
    assert result.ok
    assert result.detail.endswith("…")
    assert len(result.detail) < len(command) + 20


def test_terminal_fallback_when_first_candidate_exits_with_error(tmp_path):
    first = FakeProcess(1)
    second = FakeProcess(None)
    executor, popen = make_executor(
        tmp_path,
        which_map={
            "x-terminal-emulator": "/usr/bin/x-terminal-emulator",
            "gnome-terminal": "/usr/bin/gnome-terminal",
        },
        processes=[first, second],
        env={},
        terminal_check_delay=0.001,
    )
    result = executor.execute([Action.from_raw({"action": "run_command", "command": "echo hi"})])[0]
    assert result.ok
    assert result.detail == "Started in gnome-terminal · echo hi"
    assert len(popen.calls) == 2
    assert popen.calls[0][0][:2] == ["/usr/bin/x-terminal-emulator", "-e"]
    assert popen.calls[1][0][:3] == ["/usr/bin/gnome-terminal", "--", "bash"]


def test_terminal_spawn_oserror_falls_back_to_next_candidate(tmp_path):
    class FailingPopen(FakePopen):
        def __call__(self, argv, **kwargs):
            self.calls.append((list(argv), kwargs))
            if len(self.calls) == 1:
                raise FileNotFoundError(2, "No such file or directory")
            return FakeProcess(None)

    popen = FailingPopen()
    executor = Executor(
        home=tmp_path,
        env={},
        which=lambda name: {
            "x-terminal-emulator": "/usr/bin/x-terminal-emulator",
            "xterm": "/usr/bin/xterm",
        }.get(name),
        popen=popen,
        terminal_check_delay=0,
    )
    result = executor.execute([Action.from_raw({"action": "run_command", "command": "echo hi"})])[0]
    assert result.ok
    assert "xterm" in result.detail
    assert len(popen.calls) == 2


def test_all_terminal_candidates_failing_reports_error(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"xterm": "/usr/bin/xterm"},
        processes=[FakeProcess(1)],
        env={},
        terminal_check_delay=0.001,
    )
    result = executor.execute([Action.from_raw({"action": "run_command", "command": "echo hi"})])[0]
    assert not result.ok
    assert "Could not open a terminal window" in result.detail
    assert "exited with status 1" in result.detail


def test_no_terminal_available_reports_actionable_error(tmp_path):
    executor, popen = make_executor(tmp_path, env={})
    result = executor.execute([Action.from_raw({"action": "run_command", "command": "echo hi"})])[0]
    assert not result.ok
    assert "No terminal emulator was found" in result.detail
    assert "set $TERMINAL" in result.detail
    assert popen.calls == []


def test_terminal_override_can_include_arguments(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"/usr/bin/kitty": "/usr/bin/kitty"},
        env={"JARVIS_HUD_TERMINAL": "/usr/bin/kitty --single-instance"},
    )
    result = executor.execute([Action.from_raw({"action": "run_command", "command": "echo hi"})])[0]
    assert result.ok
    assert popen.calls[0][0][:3] == ["/usr/bin/kitty", "--single-instance", "bash"]


def test_failure_of_one_action_does_not_stop_remaining_actions(tmp_path):
    executor, popen = make_executor(
        tmp_path,
        which_map={"xdg-open": "/usr/bin/xdg-open", "kitty": "/usr/bin/kitty"},
        env={"TERMINAL": "kitty"},
    )
    actions = [
        Action.from_raw({"action": "open_app", "app": "missing-app"}),
        Action.from_raw({"action": "open_url", "url": "https://example.com"}),
        Action.from_raw({"action": "run_command", "command": "echo hi"}),
    ]
    results = executor.execute(actions)
    assert [r.ok for r in results] == [False, True, True]
    assert [r.action for r in results] == actions
    assert len(popen.calls) == 2


def test_unexpected_exception_is_captured_per_action(tmp_path):
    class ExplodingPopen(FakePopen):
        def __call__(self, argv, **kwargs):
            raise RuntimeError("boom")

    executor = Executor(
        home=tmp_path,
        env={},
        which=lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None,
        popen=ExplodingPopen(),
        terminal_check_delay=0,
    )
    result = executor.execute([Action.from_raw({"action": "open_url", "url": "https://example.com"})])[0]
    assert not result.ok
    assert "Unexpected error: boom" in result.detail


def test_unsupported_action_kind_is_reported(tmp_path):
    executor, _ = make_executor(tmp_path)
    # Bypass Action.from_raw to exercise the defensive dispatch fallback.
    result = executor.execute([Action("teleport", {})])[0]
    assert not result.ok
    assert "Unsupported action" in result.detail
