import ctypes
import os
import sys
from typing import Optional, Sequence

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow

APP_USER_MODEL_ID = "AtsuLabs.FireReviewPDF"
APP_ICON_FILENAME = "app_icon.ico"


def get_app_icon_path() -> str:
    """アプリアイコンの絶対パスを返す（PyInstaller onefile / 通常実行の両対応）"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base_dir = os.path.join(sys._MEIPASS, "firereview", "ui", "assets")
    else:
        base_dir = os.path.join(os.path.dirname(__file__), "ui", "assets")
    return os.path.join(base_dir, APP_ICON_FILENAME)


def load_app_icon() -> QIcon:
    """アプリアイコンを QIcon として読み込む"""
    icon_path = get_app_icon_path()
    if os.path.isfile(icon_path):
        return QIcon(icon_path)
    return QIcon()


def _set_windows_app_user_model_id() -> None:
    """Windows タスクバーで Python 実行時も固有アイコンを表示できるよう AppUserModelID を設定する"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def extract_startup_file_path(args: Sequence[str]) -> Optional[str]:
    """コマンドライン引数から起動時に開く先頭ファイルパスを抽出する"""
    if not args or len(args) <= 1:
        return None
    for arg in args[1:]:
        if not arg:
            continue
        if arg.startswith("-") and not os.path.isfile(arg):
            continue
        return arg
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    _set_windows_app_user_model_id()
    raw_argv = list(sys.argv) if argv is None else list(argv)
    app = QApplication.instance()
    if app is None:
        app = QApplication(raw_argv)

    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    window = MainWindow()
    window.show()

    candidate_args = raw_argv if argv is not None else app.arguments()
    startup_path = extract_startup_file_path(candidate_args)
    if startup_path:
        QTimer.singleShot(0, lambda path=startup_path: window.open_startup_file(path))

    return app.exec()
