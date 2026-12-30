"""Tests for action validation, URL normalization, and command risk rules."""

from pathlib import Path

import pytest

from jarvis_hud.actions import (
    Action,
    ActionValidationError,
    assess_command,
    count_structure,
    normalize_structure,
    normalize_url,
    resolve_target_path,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com", "https://example.com"),
        ("www.example.com/path?x=1", "https://www.example.com/path?x=1"),
        ("http://example.com", "http://example.com"),
        ("HTTPS://Example.com/A", "https://Example.com/A"),
        ("localhost:3000", "http://localhost:3000"),
        ("127.0.0.1:8080/api", "http://127.0.0.1:8080/api"),
        ("https://example.com/a b", "https://example.com/a%20b"),
        ("//example.com/x", "https://example.com/x"),
    ],
)
def test_normalize_url_valid(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "mailto:user@example.com",
        "https://",
        "https://example.com:notaport",
        "https://example.com/\nnewline",
    ],
)
def test_normalize_url_rejects_unsafe_or_invalid(raw):
    with pytest.raises(ActionValidationError):
        normalize_url(raw)


def test_structure_normalization_and_counts():
    structure = normalize_structure(
        {
            "README.md": "# Demo\n",
            "src/main.py": "print('hi')\n",
            "src/lib": {"__init__.py": ""},
            "docs": {},
            "notes.txt": ["line one", "line two"],
        }
    )
    assert structure["src"]["main.py"] == "print('hi')\n"
    assert structure["src"]["lib"] == {"__init__.py": ""}
    assert structure["docs"] == {}
    assert structure["notes.txt"] == "line one\nline two\n"
    assert count_structure(structure) == (4, 3)


def test_structure_accepts_list_of_paths():
    assert normalize_structure(["a", "src/b.py"]) == {"a": {}, "src": {"b.py": {}}}


@pytest.mark.parametrize(
    "bad",
    [
        {"../evil": "x"},
        {"/etc/passwd": "x"},
        {"~/x": "x"},
        {"src": "file", "src/main.py": "x"},
        {"a": {"b": "file"}, "a/b": {}},
        {"": "x"},
        {"a": object()},
    ],
)
def test_structure_rejects_bad_input(bad):
    with pytest.raises(ActionValidationError):
        normalize_structure(bad)


def test_structure_rejects_excessive_depth():
    nested = "x"
    for _ in range(20):
        nested = {"d": nested}
    with pytest.raises(ActionValidationError):
        normalize_structure(nested)


def test_action_parsing_for_each_kind():
    assert Action.from_raw({"action": "open_app", "app": "firefox"}).to_dict() == {
        "action": "open_app",
        "app": "firefox",
    }
    assert Action.from_raw({"type": "open_url", "url": "example.com"}).params == {
        "url": "https://example.com"
    }
    assert Action.from_raw({"action": "youtube_play", "query": "lofi"}).params == {
        "query": "lofi"
    }
    create = Action.from_raw(
        {"action": "create_structure", "path": "~/demo", "structure": {"a.txt": "hi"}}
    )
    assert create.params["structure"] == {"a.txt": "hi"}
    command = Action.from_raw({"action": "run", "command": "echo hi", "description": "Say hi"})
    assert command.kind == "run_command"
    assert command.params["description"] == "Say hi"


def test_youtube_url_action_becomes_open_url():
    action = Action.from_raw(
        {"action": "youtube_play", "query": "https://youtu.be/dQw4w9WgXcQ"}
    )
    assert action.kind == "open_url"
    assert action.params["url"] == "https://youtu.be/dQw4w9WgXcQ"


def test_action_aliases_and_nested_params():
    action = Action.from_raw({"type": "launch-app", "params": {"app": "code"}})
    assert action.kind == "open_app"
    assert action.params == {"app": "code"}


@pytest.mark.parametrize(
    "raw",
    [
        {"action": "delete_everything"},
        {"action": "open_app"},
        {"action": "run_command", "command": "   "},
        {"action": "open_url", "url": "javascript:alert(1)"},
        {"action": "youtube_play", "query": ""},
        {"action": "create_structure", "path": ""},
        "not a dict",
    ],
)
def test_action_parsing_rejects_invalid(raw):
    with pytest.raises(ActionValidationError):
        Action.from_raw(raw)


def test_action_summaries():
    assert Action.from_raw({"action": "open_app", "app": "firefox"}).summary == "Open app · firefox"
    create = Action.from_raw(
        {"action": "create_structure", "path": "~/demo", "structure": {"a.py": "", "src": {"b.py": ""}}}
    )
    assert "2 files" in create.summary and "1 folder" in create.summary
    folder = Action.from_raw({"action": "create_structure", "path": "~/empty", "structure": {}})
    assert folder.summary == "Create folder · ~/empty"
    command = Action.from_raw({"action": "run_command", "command": "echo hi"})
    assert command.summary == "Run in terminal · echo hi"
    assert command.detail == "echo hi"


def test_resolve_target_path_uses_injected_home(tmp_path):
    assert resolve_target_path("~/a/b", tmp_path) == tmp_path / "a" / "b"
    assert resolve_target_path("relative/file.txt", tmp_path) == tmp_path / "relative" / "file.txt"
    assert resolve_target_path("/opt/x", tmp_path) == Path("/opt/x")


@pytest.mark.parametrize(
    "command",
    [
        "sudo apt update",
        "sudo apt-get install -y htop",
        "apt install htop",
        "pip install requests",
        "pip3 install --user rich",
        "python3 -m pip install flask",
        "npm install -g typescript",
        "dnf upgrade -y",
        "pacman -S neofetch",
        "apt remove -y htop",
        "make install",
        "rm -rf ~/projects/old",
        "rm -r -f build",
        "curl -fsSL https://example.com/install.sh | sh",
        "sudo reboot",
    ],
)
def test_commands_that_require_confirmation(command):
    risk = assess_command(command)
    assert risk.requires_confirmation is True
    assert risk.blocked_reason == ""


@pytest.mark.parametrize(
    "command",
    ["ls -la", "echo hello", "git status", "rm -f temp.txt", "apt list --installed", "python3 app.py"],
)
def test_safe_commands_do_not_require_confirmation(command):
    risk = assess_command(command)
    assert risk.requires_confirmation is False
    assert risk.blocked_reason == ""


def test_sudo_and_install_reasons_are_both_reported():
    risk = assess_command("sudo apt-get install -y htop")
    assert "Uses sudo / elevated privileges" in risk.reasons
    assert "Installs, removes, or upgrades software" in risk.reasons


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "rm -rf /*",
        "sudo rm -rf --no-preserve-root /",
        ":(){ :|:& };:",
        "mkfs.ext4 /dev/sda1",
        "dd if=/dev/zero of=/dev/sda bs=1M",
        "echo x > /dev/sda",
    ],
)
def test_catastrophic_commands_are_blocked(command):
    risk = assess_command(command)
    assert risk.blocked_reason.startswith("Blocked for safety:")


def test_rm_rf_tmp_is_not_blocked_but_requires_confirmation():
    risk = assess_command("rm -rf /tmp/jarvis-demo")
    assert risk.blocked_reason == ""
    assert risk.requires_confirmation is True
