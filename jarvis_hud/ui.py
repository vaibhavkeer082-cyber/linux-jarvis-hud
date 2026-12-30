"""The frameless Spotlight-style JarvisHUD window."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPixmap,
    QShortcut,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME
from .actions import Action, assess_action
from .config import Settings
from .executor import ExecutionResult, Executor
from .planner import Plan, Planner

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ICON_PATH = ASSETS_DIR / "jarvis.svg"

DESIRED_WIDTH = 860
SHADOW_MARGIN = 28
OUTER_PADDING = 28

_TAG_LABELS = {
    "open_app": "APP",
    "open_url": "URL",
    "youtube_play": "PLAY",
    "create_structure": "FILES",
    "run_command": "SHELL",
}

_TAG_KINDS = {
    "open_app": "app",
    "open_url": "url",
    "youtube_play": "youtube",
    "create_structure": "files",
    "run_command": "shell",
}


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class TaskRunner(QObject):
    """Run blocking planner/executor work off the Qt GUI thread.

    Python daemon threads are used instead of QThread so closing the HUD while
    a request is in flight can never destroy a still-running QThread.
    """

    succeeded = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._generation = 0

    def run(self, fn: Callable[[], object]) -> int:
        self._generation += 1
        generation = self._generation

        def target() -> None:
            try:
                result = fn()
            except Exception as exc:  # pragma: no cover - defensive boundary
                try:
                    self.failed.emit(generation, str(exc) or type(exc).__name__)
                except RuntimeError:
                    pass
            else:
                try:
                    self.succeeded.emit(generation, result)
                except RuntimeError:
                    pass

        threading.Thread(
            target=target, daemon=True, name=f"jarvis-task-{generation}"
        ).start()
        return generation


class ActionRow(QFrame):
    """One planned action, updated in place with its execution result."""

    def __init__(self, action: Action, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action = action
        self.risk = assess_action(action)
        self.setObjectName("actionRow")
        self.setProperty("state", "pending")
        if self.risk.requires_confirmation or self.risk.blocked_reason:
            self.setProperty("tone", "warn")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(11)

        tag = QLabel(_TAG_LABELS.get(action.kind, "ACTION"))
        tag.setObjectName("actionTag")
        tag.setProperty("kind", _TAG_KINDS.get(action.kind, "app"))
        tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        tag.setMinimumWidth(50)
        layout.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(2)

        self.title_label = QLabel(action.summary)
        self.title_label.setObjectName("actionTitle")
        self.title_label.setWordWrap(True)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        text_column.addWidget(self.title_label)

        self.detail_label = QLabel(action.detail)
        self.detail_label.setObjectName("actionDetail")
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text_column.addWidget(self.detail_label)
        layout.addLayout(text_column, 1)

        self.status_label = QLabel("…")
        self.status_label.setObjectName("rowStatus")
        self.status_label.setProperty("state", "pending")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.status_label.setFixedWidth(22)
        layout.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignTop)

    def set_pending(self) -> None:
        self.setProperty("state", "pending")
        self.status_label.setProperty("state", "pending")
        self.status_label.setText("…")
        _repolish(self)
        _repolish(self.status_label)

    def set_result(self, ok: bool, detail: str) -> None:
        state = "ok" if ok else "error"
        self.setProperty("state", state)
        self.status_label.setProperty("state", state)
        self.status_label.setText("✓" if ok else "✕")
        self.detail_label.setText(detail or self.action.detail)
        _repolish(self)
        _repolish(self.status_label)


class JarvisWindow(QWidget):
    """Frameless, dark, always-on-top command bar with an expanding body."""

    PLACEHOLDER_IDLE = "Ask Jarvis to open, play, create, or run anything…"
    PLACEHOLDER_NEXT = "Ask another command…"
    PLACEHOLDER_BUSY = "Working on it…"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        planner: Planner | None = None,
        executor: Executor | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings or Settings.from_env()
        self._planner = planner or Planner(self.settings)
        self._executor = executor or Executor()

        self._state = "idle"
        self._plan: Plan | None = None
        self._rows: list[ActionRow] = []
        self._generation = -1
        self._dot_base = ""
        self._dot_count = 0
        self._window_width = DESIRED_WIDTH

        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._build_ui()

        self._runner = TaskRunner(self)
        self._runner.succeeded.connect(self._on_task_succeeded)
        self._runner.failed.connect(self._on_task_failed)

        self._dot_timer = QTimer(self)
        self._dot_timer.setInterval(320)
        self._dot_timer.timeout.connect(self._tick_dots)

        self._setup_shortcuts()
        self._fit()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)
        root.setSpacing(0)

        self.card = QFrame(self)
        self.card.setObjectName("card")
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(54)
        shadow.setOffset(0, 16)
        shadow.setColor(QColor(0, 0, 0, 205))
        self.card.setGraphicsEffect(shadow)
        root.addWidget(self.card)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(22, 18, 22, 12)
        card_layout.setSpacing(0)

        # --- input row -----------------------------------------------------
        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(12)

        self.logo_label = self._build_logo()
        input_row.addWidget(self.logo_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.input = QLineEdit(self.card)
        self.input.setObjectName("promptInput")
        self.input.setPlaceholderText(self.PLACEHOLDER_IDLE)
        self.input.setFrame(False)
        self.input.setClearButtonEnabled(False)
        self.input.setMinimumHeight(46)
        self.input.setMaxLength(4000)
        self.input.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        palette = self.input.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#64748B"))
        self.input.setPalette(palette)
        self.input.returnPressed.connect(self._submit)
        input_row.addWidget(self.input, 1)

        esc_badge = QLabel("ESC", self.card)
        esc_badge.setObjectName("escBadge")
        esc_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        esc_badge.setToolTip("Close JarvisHUD")
        esc_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        input_row.addWidget(esc_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        card_layout.addLayout(input_row)

        # --- divider -------------------------------------------------------
        self.divider = QFrame(self.card)
        self.divider.setObjectName("divider")
        self.divider.setFixedHeight(1)
        self.divider.setVisible(False)
        card_layout.addWidget(self.divider)

        # --- expanding body ------------------------------------------------
        self.body = QWidget(self.card)
        self.body.setObjectName("body")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 14, 0, 2)
        body_layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(2, 0, 0, 0)
        header_row.setSpacing(8)

        self.status_dot = QLabel("●", self.body)
        self.status_dot.setObjectName("statusDot")
        self.status_dot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header_row.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignTop)

        self.message_label = QLabel("", self.body)
        self.message_label.setObjectName("messageLabel")
        self.message_label.setWordWrap(True)
        self.message_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header_row.addWidget(self.message_label, 1)

        self.backend_badge = QLabel("", self.body)
        self.backend_badge.setObjectName("backendBadge")
        self.backend_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.backend_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.backend_badge.setVisible(False)
        header_row.addWidget(self.backend_badge, 0, Qt.AlignmentFlag.AlignTop)

        body_layout.addLayout(header_row)

        self.notice_label = QLabel("", self.body)
        self.notice_label.setObjectName("noticeLabel")
        self.notice_label.setWordWrap(True)
        self.notice_label.setVisible(False)
        body_layout.addWidget(self.notice_label)

        self.actions_container = QWidget(self.body)
        self.actions_layout = QVBoxLayout(self.actions_container)
        self.actions_layout.setContentsMargins(0, 2, 0, 0)
        self.actions_layout.setSpacing(8)
        self.actions_container.setVisible(False)
        body_layout.addWidget(self.actions_container)

        self._build_confirm_box(body_layout)
        self.body.setVisible(False)
        card_layout.addWidget(self.body)

        # --- footer --------------------------------------------------------
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(4, 9, 4, 0)
        footer_row.setSpacing(10)

        self.footer_hint = QLabel("Enter to run  ·  Esc to close", self.card)
        self.footer_hint.setObjectName("footerHint")
        footer_row.addWidget(self.footer_hint, 0)

        footer_row.addStretch(1)

        self.footer_status = QLabel(self.settings.backend_summary(), self.card)
        self.footer_status.setObjectName("footerStatus")
        self.footer_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        footer_row.addWidget(self.footer_status, 0)

        card_layout.addLayout(footer_row)

    def _build_logo(self) -> QLabel:
        label = QLabel(self.card)
        label.setFixedSize(44, 44)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        renderer = QSvgRenderer(str(ICON_PATH))
        if renderer.isValid():
            dpr = float(self.devicePixelRatioF() or 1.0)
            pixmap = QPixmap(int(44 * dpr), int(44 * dpr))
            pixmap.setDevicePixelRatio(dpr)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter, QRectF(0, 0, 44 * dpr, 44 * dpr))
            painter.end()
            label.setPixmap(pixmap)
        else:  # pragma: no cover - only if the asset is missing
            label.setText("✦")
            label.setStyleSheet("color: #67E8F9; font-size: 30px;")
        glow = QGraphicsDropShadowEffect(label)
        glow.setBlurRadius(26)
        glow.setOffset(0, 0)
        glow.setColor(QColor(94, 231, 255, 115))
        label.setGraphicsEffect(glow)
        return label

    def _build_confirm_box(self, body_layout: QVBoxLayout) -> None:
        self.confirm_box = QFrame(self.body)
        self.confirm_box.setObjectName("confirmBox")
        self.confirm_box.setVisible(False)

        confirm_layout = QVBoxLayout(self.confirm_box)
        confirm_layout.setContentsMargins(14, 12, 14, 12)
        confirm_layout.setSpacing(8)

        self.confirm_title = QLabel("Confirm before running", self.confirm_box)
        self.confirm_title.setObjectName("confirmTitle")
        confirm_layout.addWidget(self.confirm_title)

        self.confirm_reason = QLabel("", self.confirm_box)
        self.confirm_reason.setObjectName("confirmReason")
        self.confirm_reason.setWordWrap(True)
        confirm_layout.addWidget(self.confirm_reason)

        self.confirm_commands_layout = QVBoxLayout()
        self.confirm_commands_layout.setContentsMargins(0, 2, 0, 0)
        self.confirm_commands_layout.setSpacing(6)
        confirm_layout.addLayout(self.confirm_commands_layout)

        note = QLabel(
            "Runs in a new terminal window. Nothing has been executed yet.",
            self.confirm_box,
        )
        note.setObjectName("confirmNote")
        note.setWordWrap(True)
        confirm_layout.addWidget(note)

        buttons_row = QHBoxLayout()
        buttons_row.setContentsMargins(0, 4, 0, 0)
        buttons_row.setSpacing(8)
        buttons_row.addStretch(1)

        self.cancel_button = QPushButton("Cancel", self.confirm_box)
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setDefault(False)
        self.cancel_button.setToolTip("Cancel (Alt+C)")
        self.cancel_button.clicked.connect(self._confirm_cancel)
        buttons_row.addWidget(self.cancel_button)

        self.run_button = QPushButton("Run command", self.confirm_box)
        self.run_button.setObjectName("runButton")
        self.run_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.run_button.setAutoDefault(False)
        self.run_button.setDefault(False)
        self.run_button.setToolTip("Run (Ctrl+Enter or Alt+R)")
        self.run_button.clicked.connect(self._confirm_run)
        buttons_row.addWidget(self.run_button)

        confirm_layout.addLayout(buttons_row)
        body_layout.addWidget(self.confirm_box)

    # ----------------------------------------------------------- shortcuts

    def _setup_shortcuts(self) -> None:
        def shortcut(sequence: str, slot: Callable[[], None]) -> None:
            sc = QShortcut(QKeySequence(sequence), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(slot)

        shortcut("Esc", self.close)
        shortcut("Ctrl+Return", self._confirm_run)
        shortcut("Ctrl+Enter", self._confirm_run)
        shortcut("Alt+R", self._confirm_run)
        shortcut("Alt+C", self._confirm_cancel)
        shortcut("Ctrl+L", self._focus_input)
        shortcut("Ctrl+Q", self.close)

    def keyPressEvent(self, event: QEvent) -> None:  # type: ignore[override]
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()  # type: ignore[attr-defined]
            if key == Qt.Key.Key_Escape:
                self.close()
                event.accept()
                return
        super().keyPressEvent(event)  # type: ignore[arg-type]

    def mousePressEvent(self, event: QEvent) -> None:  # type: ignore[override]
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton  # type: ignore[attr-defined]
        ):
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)  # type: ignore[arg-type]

    # ------------------------------------------------------- window layout

    def _target_screen(self):
        screen = QGuiApplication.screenAt(QCursor.pos())
        return screen or QGuiApplication.primaryScreen()

    def _fit(self) -> None:
        """Resize around the current content and keep the HUD centered."""

        screen = self._target_screen()
        available = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)
        width = min(DESIRED_WIDTH, max(600, available.width() - 48))
        self._window_width = width
        self.setFixedWidth(width)

        for layout in (self.layout(), self.card.layout(), self.body.layout(), self.actions_layout, self.confirm_commands_layout):
            if layout is not None:
                layout.activate()

        size_hint = self.sizeHint()
        height = size_hint.height()
        try:
            hfw = self.layout().totalHeightForWidth(width)
            if hfw > 0:
                height = max(height, hfw)
        except (AttributeError, TypeError):
            pass
        height = min(height, max(260, available.height() - 24))
        height = max(height, 120)

        x = available.x() + (available.width() - width) // 2
        y = available.y() + (available.height() - height) // 2
        self.setFixedSize(width, height)
        self.move(x, y)

    def show_centered(self) -> None:
        self._fit()
        self.show()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(0, self._focus_default)

    def present(self) -> None:
        """Bring an existing HUD window back to the front."""

        if not self.isVisible():
            self.show_centered()
            return
        self._fit()
        self.show()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(0, self._focus_default)

    def _focus_default(self) -> None:
        if self._state == "confirm" and self.confirm_box.isVisible():
            self.cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.input.isEnabled():
            self.input.setFocus(Qt.FocusReason.OtherFocusReason)
            self.input.selectAll()

    def _focus_input(self) -> None:
        if self.input.isEnabled():
            self.input.setFocus(Qt.FocusReason.OtherFocusReason)
            self.input.selectAll()

    # ------------------------------------------------------------- footer

    def _set_footer(self, hint: str) -> None:
        self.footer_hint.setText(hint)

    # ------------------------------------------------------- state helpers

    def _set_body_visible(self, visible: bool) -> None:
        self.body.setVisible(visible)
        self.divider.setVisible(visible)

    def _clear_actions(self) -> None:
        while self.actions_layout.count():
            item = self.actions_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._rows = []
        self.actions_container.setVisible(False)

    def _clear_confirm_commands(self) -> None:
        while self.confirm_commands_layout.count():
            item = self.confirm_commands_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _enable_input(self, placeholder: str = PLACEHOLDER_NEXT) -> None:
        self.input.setEnabled(True)
        self.input.setPlaceholderText(placeholder)
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _set_busy(self, busy: bool) -> None:
        self.input.setEnabled(not busy)
        if busy:
            # The message row already says "Thinking"/plan text; keep the input
            # visually quiet while it is locked.
            self.input.setPlaceholderText("")

    def _start_dots(self, base: str) -> None:
        self._dot_base = base
        self._dot_count = 0
        self.message_label.setText(base)
        self._dot_timer.start()

    def _stop_dots(self) -> None:
        self._dot_timer.stop()

    def _tick_dots(self) -> None:
        self._dot_count = (self._dot_count + 1) % 3
        self.message_label.setText(self._dot_base + "." * (self._dot_count + 1))

    def _set_backend_badge(self, backend: str, label: str) -> None:
        self.backend_badge.setText(label)
        self.backend_badge.setProperty("backend", backend)
        _repolish(self.backend_badge)
        self.backend_badge.setVisible(True)

    # ------------------------------------------------------------- submit

    def _submit(self) -> None:
        if self._state in ("thinking", "confirm", "executing"):
            return
        prompt = self.input.text().strip()
        if not prompt:
            return
        self._plan = None
        self.input.clear()
        self._state = "thinking"
        self._set_busy(True)
        self._show_thinking()
        self._generation = self._runner.run(lambda text=prompt: self._planner.plan(text))

    def _show_thinking(self) -> None:
        self._clear_actions()
        self._clear_confirm_commands()
        self.confirm_box.setVisible(False)
        self.notice_label.setVisible(False)
        self.backend_badge.setVisible(False)
        self.status_dot.setVisible(True)
        self._set_body_visible(True)
        self._start_dots("Thinking")
        self._set_footer("Planning…  ·  Esc to close")
        self._fit()

    # -------------------------------------------------------- task results

    def _on_task_succeeded(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        if self._state == "thinking" and isinstance(result, Plan):
            self._handle_plan(result)
        elif self._state == "executing" and isinstance(result, list):
            self._handle_results(result)

    def _on_task_failed(self, generation: int, error: str) -> None:
        if generation != self._generation:
            return
        self._stop_dots()
        self._state = "result"
        self._clear_actions()
        self._clear_confirm_commands()
        self.confirm_box.setVisible(False)
        self.backend_badge.setVisible(False)
        self.notice_label.setVisible(False)
        self.message_label.setText(f"Something went wrong: {error}")
        self._set_footer("Enter for another command  ·  Esc to close")
        self._set_body_visible(True)
        self._enable_input(self.PLACEHOLDER_NEXT)
        self._fit()

    def _handle_plan(self, plan: Plan) -> None:
        self._stop_dots()
        self._plan = plan
        self._clear_actions()
        self._clear_confirm_commands()
        self.confirm_box.setVisible(False)

        self.message_label.setText(plan.message)
        self._set_backend_badge(plan.backend, plan.backend_label)
        if plan.notice:
            self.notice_label.setText(plan.notice)
            self.notice_label.setVisible(True)
        else:
            self.notice_label.setVisible(False)

        for action in plan.actions:
            row = ActionRow(action, self.actions_container)
            self.actions_layout.addWidget(row)
            self._rows.append(row)
        self.actions_container.setVisible(bool(self._rows))
        self._set_body_visible(True)

        if not plan.actions:
            self._state = "result"
            self._set_footer("Enter for another command  ·  Esc to close")
            self._enable_input(self.PLACEHOLDER_NEXT)
            self._fit()
            return

        if plan.needs_confirmation:
            self._show_confirmation(plan)
            self._fit()
            self.cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)
            return

        self._state = "executing"
        for row in self._rows:
            row.set_pending()
        self._set_busy(True)
        self._set_footer("Running…  ·  Esc to close")
        self._fit()
        actions = plan.actions
        self._generation = self._runner.run(
            lambda items=actions: self._executor.execute(items, confirmed=False)
        )

    def _show_confirmation(self, plan: Plan) -> None:
        risky = [(action, risk) for action in plan.actions if (risk := assess_action(action)).requires_confirmation]
        if not risky:
            return
        self._state = "confirm"
        self._set_busy(True)
        self._set_footer("Ctrl+Enter to run  ·  Alt+C to cancel  ·  Esc to close")

        reasons: list[str] = []
        for _, risk in risky:
            for reason in risk.reasons:
                if reason not in reasons:
                    reasons.append(reason)
        self.confirm_title.setText(
            "Confirm before running" if len(risky) == 1 else f"Confirm {len(risky)} commands before running"
        )
        self.confirm_reason.setText("  ·  ".join(reasons))

        self._clear_confirm_commands()
        for action, _ in risky:
            command_label = QLabel(f"$ {action.params['command']}", self.confirm_box)
            command_label.setObjectName("confirmCommand")
            command_label.setWordWrap(True)
            command_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.confirm_commands_layout.addWidget(command_label)

        if len(plan.actions) == 1:
            self.run_button.setText("Run command")
        elif len(risky) == len(plan.actions):
            self.run_button.setText(f"Run {len(risky)} commands")
        else:
            self.run_button.setText("Run all actions")
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        self.confirm_box.setVisible(True)

    def _confirm_run(self) -> None:
        if self._state != "confirm" or self._plan is None:
            return
        plan = self._plan
        self._state = "executing"
        self.confirm_box.setVisible(False)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        for row in self._rows:
            row.set_pending()
        self._set_busy(True)
        self._set_footer("Running…  ·  Esc to close")
        self._fit()
        self._generation = self._runner.run(
            lambda: self._executor.execute(plan.actions, confirmed=True)
        )

    def _confirm_cancel(self) -> None:
        if self._state != "confirm":
            return
        self._clear_actions()
        self._clear_confirm_commands()
        self.confirm_box.setVisible(False)
        self.notice_label.setVisible(False)
        self.message_label.setText("Cancelled — nothing was executed.")
        self._state = "result"
        self._set_footer("Enter for another command  ·  Esc to close")
        self._set_body_visible(True)
        self._enable_input(self.PLACEHOLDER_NEXT)
        self._fit()

    def _handle_results(self, results: list[ExecutionResult]) -> None:
        self._stop_dots()
        self._state = "result"
        for row, result in zip(self._rows, results):
            row.set_result(result.ok, result.detail)
        self._set_footer("Enter for another command  ·  Esc to close")
        self._set_body_visible(True)
        self._enable_input(self.PLACEHOLDER_NEXT)
        self._fit()

    # ------------------------------------------------------------- closing

    def closeEvent(self, event: QEvent) -> None:  # type: ignore[override]
        self._stop_dots()
        super().closeEvent(event)  # type: ignore[arg-type]
