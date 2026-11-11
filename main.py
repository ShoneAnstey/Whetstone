"""Whetstone — a fast image viewer, quick editor, and web-asset tool.

Entry point: creates the Qt application and shows the main window, optionally
opening an image passed on the command line.

Single-instance behavior: a QLocalServer socket named per-user. A second
launch connects, hands its file path to the running process (which raises its
window and opens the image), and exits — so every open after the first is
effectively instant.
"""

from __future__ import annotations

import getpass
import os
import sys
from typing import TYPE_CHECKING

from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from version import __version__, version_line

# The theme and the main window (which pulls in Pillow, the editor, the panels,
# the AI client…) are imported inside main(), after the single-instance
# hand-off: a launch that only passes its file to the running window, and
# `--version`, never pay for them.
if TYPE_CHECKING:
    from viewer import MainWindow

SOCKET_NAME = f"whetstone-{getpass.getuser()}"


def _icon_path() -> str:
    # Works both from source (packaging/icon.png) and from a PyInstaller bundle,
    # where data files are unpacked next to the executable under sys._MEIPASS.
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for candidate in (
        os.path.join(base, "icon.png"),
        os.path.join(base, "packaging", "icon.png"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "packaging", "icon.png"),
    ):
        if os.path.exists(candidate):
            return candidate
    return ""


def _cli_image_path() -> str:
    for arg in sys.argv[1:]:
        if not arg.startswith("-"):
            return os.path.abspath(arg)
    return ""


def _hand_off_to_running_instance() -> bool:
    """True if an existing instance accepted this launch's file path."""
    socket = QLocalSocket()
    socket.connectToServer(SOCKET_NAME)
    if not socket.waitForConnected(150):
        return False
    socket.write((_cli_image_path() + "\n").encode())
    socket.flush()
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def _serve_single_instance(window: MainWindow) -> QLocalServer:
    QLocalServer.removeServer(SOCKET_NAME)  # clear a stale socket from a crash
    server = QLocalServer()
    server.listen(SOCKET_NAME)

    def handle_connection() -> None:
        connection = server.nextPendingConnection()

        def read() -> None:
            path = bytes(connection.readAll()).decode().strip()
            if path:
                window.open_image(path)
            window.show()
            window.raise_()
            window.activateWindow()

        connection.readyRead.connect(read)

    server.newConnection.connect(handle_connection)
    return server


def main() -> int:
    if "--version" in sys.argv[1:] or "-V" in sys.argv[1:]:
        print(version_line())
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("Whetstone")
    app.setApplicationDisplayName("Whetstone")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("XPC")

    if _hand_off_to_running_instance():
        return 0

    from theme import apply_theme
    from viewer import MainWindow

    apply_theme(app)
    icon = _icon_path()
    if icon:
        app.setWindowIcon(QIcon(icon))

    window = MainWindow()
    server = _serve_single_instance(window)  # noqa: F841 — keep the server alive
    path = _cli_image_path()
    if path:
        window.open_image(path)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
