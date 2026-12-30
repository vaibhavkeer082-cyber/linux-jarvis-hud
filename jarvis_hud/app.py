"""Application entry point and single-instance handling for JarvisHUD."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from dataclasses import replace

from PyQt6.QtCore import QIODevice, Qt
from PyQt6.QtGui import QFont, QGuiApplication, QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from . import APP_NAME, __version__
from .config import Settings
from .theme import (
    MONO_FONT_CANDIDATES,
    UI_FONT_CANDIDATES,
    build_stylesheet,
    pick_font,
)
from .ui import ICON_PATH, JarvisWindow


def _server_name() -> str:
    return f"jarvis-hud-{getattr(os, 'getuid', lambda: 0)()}"


def _notify_existing(name: str) -> bool:
    """Ask an already-running instance to present itself."""

    socket = QLocalSocket()
    socket.connectToServer(name, QIODevice.OpenModeFlag.WriteOnly)
    if not socket.waitForConnected(250):
        return False
    socket.write(b"show\n")
    socket.flush()
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def _read_socket(socket: QLocalSocket, window: JarvisWindow) -> None:
    data = bytes(socket.readAll()).decode("utf-8", errors="ignore").strip()
    if data:
        window.present()


def _wire_server(server: QLocalServer, window: JarvisWindow) -> None:
    def on_connection() -> None:
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda s=socket: _read_socket(s, window))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                _read_socket(socket, window)

    server.newConnection.connect(on_connection)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis-hud",
        description="JarvisHUD — a Spotlight-style AI command launcher for Linux.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="force the built-in offline parser (no API calls)",
    )
    parser.add_argument(
        "--no-single-instance",
        action="store_true",
        help="always start a new process instead of focusing the running HUD",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.offline:
        settings = replace(settings, backend="offline")

    # Let Ctrl+C in a terminal terminate the app cleanly.
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("JarvisHUD")
    app.setDesktopFileName("jarvis-hud")
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    app.setQuitOnLastWindowClosed(True)
    QGuiApplication.setDesktopFileName("jarvis-hud")

    ui_font = pick_font(UI_FONT_CANDIDATES, "DejaVu Sans")
    mono_font = pick_font(MONO_FONT_CANDIDATES, "DejaVu Sans Mono")
    font = QFont(ui_font)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(build_stylesheet(ui_font, mono_font))

    server_name = _server_name()
    if not args.no_single_instance and _notify_existing(server_name):
        return 0

    window = JarvisWindow(settings)
    server: QLocalServer | None = None
    if not args.no_single_instance:
        QLocalServer.removeServer(server_name)
        server = QLocalServer(app)
        if server.listen(server_name):
            _wire_server(server, window)
            app.aboutToQuit.connect(lambda: QLocalServer.removeServer(server_name))

    window.show_centered()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
