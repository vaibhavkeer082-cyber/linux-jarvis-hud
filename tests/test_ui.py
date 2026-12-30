"""Headless smoke and interaction tests for the PyQt6 HUD."""

from __future__ import annotations

import time

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from jarvis_hud.actions import Action
from jarvis_hud.config import Settings
from jarvis_hud.executor import ExecutionResult
from jarvis_hud.planner import Plan
from jarvis_hud.theme import (
    MONO_FONT_CANDIDATES,
    UI_FONT_CANDIDATES,
    build_stylesheet,
    pick_font,
)
from jarvis_hud.ui import JarvisWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    ui_font = pick_font(UI_FONT_CANDIDATES, "DejaVu Sans")
    mono_font = pick_font(MONO_FONT_CANDIDATES, "DejaVu Sans Mono")
    app.setStyleSheet(build_stylesheet(ui_font, mono_font))
    yield app


class FakePlanner:
    def __init__(self, plan=None, error=None):
        self.result_plan = plan
        self.error = error
        self.prompts = []

    def plan(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.result_plan


class FakeExecutor:
    def __init__(self, results=None, error=None):
        self.calls = []
        self.results = results
        self.error = error

    def execute(self, actions, confirmed=False):
        self.calls.append((list(actions), confirmed))
        if self.error:
            raise self.error
        if self.results is not None:
            return self.results
        return [
            ExecutionResult(True, f"Done: {action.summary}", action) for action in actions
        ]


def wait_until(app, predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    app.processEvents()
    return predicate()


def make_window(qapp, plan, *, executor=None):
    settings = Settings(backend="offline")
    planner = FakePlanner(plan) if not isinstance(plan, FakePlanner) else plan
    executor = executor or FakeExecutor()
    window = JarvisWindow(settings, planner=planner, executor=executor)
    window.show_centered()
    qapp.processEvents()
    return window, planner, executor


def close_window(qapp, window):
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_idle_window_is_compact_and_shows_backend_status(qapp):
    window, _, _ = make_window(qapp, Plan("unused", [], "offline"))
    try:
        assert window.isVisible()
        assert not window.body.isVisible()
        assert not window.divider.isVisible()
        assert window.input.isEnabled()
        assert "Ask Jarvis" in window.input.placeholderText()
        assert window.footer_status.text() == "Offline mode · no key needed"
        assert window.width() <= 860
        assert window.width() >= 600
        # The card is centered inside the shadow margin on both sides.
        assert window.card.geometry().left() == 28
        assert window.card.geometry().right() == window.width() - 28 - 1
    finally:
        close_window(qapp, window)


def test_escape_closes_window(qapp):
    window, _, _ = make_window(qapp, Plan("unused", [], "offline"))
    assert window.isVisible()
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    window.keyPressEvent(event)
    qapp.processEvents()
    assert not window.isVisible()


def test_safe_plan_executes_and_updates_rows(qapp):
    action = Action.from_raw({"action": "open_app", "app": "firefox"})
    plan = Plan("Opening firefox.", [action], "offline")
    window, planner, executor = make_window(qapp, plan)
    try:
        window.input.setText("open firefox")
        window._submit()
        assert window._state == "thinking"
        assert not window.input.isEnabled()
        assert window.body.isVisible()
        assert wait_until(qapp, lambda: window._state == "result")

        assert planner.prompts == ["open firefox"]
        assert executor.calls == [([action], False)]
        assert len(window._rows) == 1
        row = window._rows[0]
        assert row.status_label.text() == "✓"
        assert row.status_label.property("state") == "ok"
        assert row.detail_label.text() == "Done: Open app · firefox"
        assert window.backend_badge.text() == "OFFLINE"
        assert window.backend_badge.isVisible()
        assert window.message_label.text() == "Opening firefox."
        assert not window.confirm_box.isVisible()
        assert not window.notice_label.isVisible()
        assert window.input.isEnabled()
        assert window.input.placeholderText() == JarvisWindow.PLACEHOLDER_NEXT
        assert window.footer_hint.text().startswith("Enter for another command")
    finally:
        close_window(qapp, window)


def test_enter_key_submits_prompt(qapp):
    action = Action.from_raw({"action": "open_url", "url": "https://example.com"})
    plan = Plan("Opening it.", [action], "gemini", notice="Gemini failed — used offline parser.")
    window, planner, executor = make_window(qapp, plan)
    try:
        window.input.setFocus()
        window.input.setText("open example.com")
        QTest.keyClick(window.input, Qt.Key.Key_Return)
        assert wait_until(qapp, lambda: window._state == "result")
        assert planner.prompts == ["open example.com"]
        assert executor.calls[0][0] == [action]
        assert window.backend_badge.text() == "GEMINI"
        assert window.notice_label.isVisible()
        assert "used offline parser" in window.notice_label.text()
    finally:
        close_window(qapp, window)


def test_risky_plan_waits_for_confirmation_then_runs(qapp):
    safe = Action.from_raw({"action": "open_app", "app": "firefox"})
    risky = Action.from_raw(
        {"action": "run_command", "command": "sudo apt-get install -y htop", "description": "Install htop"}
    )
    plan = Plan("Installing htop.", [safe, risky], "offline")
    window, planner, executor = make_window(qapp, plan)
    try:
        window.input.setText("open firefox and install htop")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "confirm")

        assert executor.calls == []
        assert window.confirm_box.isVisible()
        assert window.confirm_title.text() == "Confirm before running"
        assert "Uses sudo / elevated privileges" in window.confirm_reason.text()
        assert "Installs, removes, or upgrades software" in window.confirm_reason.text()
        assert window.run_button.text() == "Run all actions"
        assert not window.input.isEnabled()
        labels = [
            window.confirm_commands_layout.itemAt(i).widget().text()
            for i in range(window.confirm_commands_layout.count())
        ]
        assert labels == ["$ sudo apt-get install -y htop"]
        assert window.footer_hint.text().startswith("Ctrl+Enter to run")

        window._confirm_run()
        assert window._state == "executing"
        assert not window.confirm_box.isVisible()
        assert wait_until(qapp, lambda: window._state == "result")
        assert len(executor.calls) == 1
        actions, confirmed = executor.calls[0]
        assert actions == [safe, risky]
        assert confirmed is True
        assert [row.status_label.text() for row in window._rows] == ["✓", "✓"]
        assert window.input.isEnabled()
        assert window.confirm_box.isVisible() is False
    finally:
        close_window(qapp, window)


def test_confirmation_cancel_executes_nothing(qapp):
    risky = Action.from_raw({"action": "run_command", "command": "sudo apt update"})
    plan = Plan("Updating packages.", [risky], "offline")
    window, planner, executor = make_window(qapp, plan)
    try:
        window.input.setText("sudo apt update")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "confirm")
        assert window.run_button.text() == "Run command"

        window._confirm_cancel()
        qapp.processEvents()
        assert window._state == "result"
        assert executor.calls == []
        assert window.message_label.text() == "Cancelled — nothing was executed."
        assert window._rows == []
        assert not window.confirm_box.isVisible()
        assert window.input.isEnabled()
        assert window.input.placeholderText() == JarvisWindow.PLACEHOLDER_NEXT

        # A new command still works after cancelling.
        window.input.setText("install htop")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "confirm")
        assert planner.prompts == ["sudo apt update", "install htop"]
    finally:
        close_window(qapp, window)


def test_multiple_risky_commands_update_button_and_title(qapp):
    actions = [
        Action.from_raw({"action": "run_command", "command": "sudo apt update"}),
        Action.from_raw({"action": "run_command", "command": "sudo apt-get install -y htop"}),
    ]
    plan = Plan("Updating and installing.", actions, "offline")
    window, _, executor = make_window(qapp, plan)
    try:
        window.input.setText("update and install htop")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "confirm")
        assert window.confirm_title.text() == "Confirm 2 commands before running"
        assert window.run_button.text() == "Run 2 commands"
        assert window.confirm_commands_layout.count() == 2
        assert executor.calls == []
    finally:
        close_window(qapp, window)


def test_blocked_command_is_sent_to_executor_and_shown_as_error(qapp):
    blocked = Action.from_raw({"action": "run_command", "command": "rm -rf /"})
    plan = Plan("I can't do that.", [blocked], "offline")
    results = [ExecutionResult(False, "Blocked for safety: deleting the filesystem root", blocked)]
    executor = FakeExecutor(results=results)
    window, _, executor = make_window(qapp, plan, executor=executor)
    try:
        window.input.setText("rm -rf /")
        window._submit()
        # Blocked commands never wait for confirmation, and the executor refuses them.
        assert wait_until(qapp, lambda: window._state == "result")
        assert executor.calls == [([blocked], False)]
        assert window._rows[0].status_label.text() == "✕"
        assert window._rows[0].status_label.property("state") == "error"
        assert "Blocked for safety" in window._rows[0].detail_label.text()
        assert not window.confirm_box.isVisible()
    finally:
        close_window(qapp, window)


def test_empty_action_plan_shows_message_only(qapp):
    plan = Plan("Hello! I'm Jarvis.", [], "gemini")
    window, _, executor = make_window(qapp, plan)
    try:
        window.input.setText("who are you?")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "result")
        assert executor.calls == []
        assert window.message_label.text() == "Hello! I'm Jarvis."
        assert not window.actions_container.isVisible()
        assert window._rows == []
        assert window.backend_badge.text() == "GEMINI"
        assert window.input.isEnabled()
    finally:
        close_window(qapp, window)


def test_planner_failure_is_shown_and_input_recovers(qapp):
    window, _, executor = make_window(qapp, FakePlanner(error=RuntimeError("planner exploded")))
    try:
        window.input.setText("open firefox")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "result")
        assert window.message_label.text() == "Something went wrong: planner exploded"
        assert window._rows == []
        assert not window.confirm_box.isVisible()
        assert window.input.isEnabled()
        assert window.input.placeholderText() == JarvisWindow.PLACEHOLDER_NEXT
        assert executor.calls == []
    finally:
        close_window(qapp, window)


def test_executor_failure_is_shown_on_rows(qapp):
    action = Action.from_raw({"action": "open_url", "url": "https://example.com"})
    plan = Plan("Opening it.", [action], "offline")
    window, _, _ = make_window(qapp, plan, executor=FakeExecutor(error=RuntimeError("no opener")))
    try:
        window.input.setText("open example.com")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "result")
        assert window.message_label.text() == "Something went wrong: no opener"
        assert window._rows == []
        assert window.input.isEnabled()
    finally:
        close_window(qapp, window)


def test_empty_prompt_is_ignored(qapp):
    window, planner, executor = make_window(qapp, Plan("unused", [], "offline"))
    try:
        window.input.setText("   ")
        window._submit()
        qapp.processEvents()
        assert window._state == "idle"
        assert planner.prompts == []
        assert executor.calls == []
    finally:
        close_window(qapp, window)


def test_submit_is_ignored_while_busy_or_confirming(qapp):
    risky = Action.from_raw({"action": "run_command", "command": "sudo apt update"})
    window, planner, _ = make_window(qapp, Plan("Updating.", [risky], "offline"))
    try:
        window.input.setText("sudo apt update")
        window._submit()
        assert wait_until(qapp, lambda: window._state == "confirm")
        window._submit()
        qapp.processEvents()
        assert planner.prompts == ["sudo apt update"]
    finally:
        close_window(qapp, window)


def test_present_recenters_visible_window(qapp):
    window, _, _ = make_window(qapp, Plan("unused", [], "offline"))
    try:
        window.hide()
        window.present()
        qapp.processEvents()
        assert window.isVisible()
        window.present()
        qapp.processEvents()
        assert window.isVisible()
        assert window.width() <= 860
    finally:
        close_window(qapp, window)


def test_app_parser_version_and_flags():
    from jarvis_hud.app import build_parser

    parser = build_parser()
    args = parser.parse_args(["--offline", "--no-single-instance"])
    assert args.offline is True
    assert args.no_single_instance is True
    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["--version"])
    assert excinfo.value.code == 0
