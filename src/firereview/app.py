import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import traceback
from typing import Optional, Sequence

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .main_window import MainWindow

APP_USER_MODEL_ID = "AtsuLabs.FireReviewPDF"
APP_ICON_FILENAME = "app_icon.ico"
LOG_FILENAME = "firereview.log"
LOGGER_NAME = "firereview"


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


def get_log_file_path() -> str:
    """ログファイルの保存先パスを返す（OS標準のユーザー領域を使用）"""
    if sys.platform == "win32":
        base_dir = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base_dir = os.environ.get("XDG_STATE_HOME") or os.path.join(
            os.path.expanduser("~"), ".local", "share"
        )
    return os.path.join(base_dir, "FireReviewPDF", "logs", LOG_FILENAME)


def setup_logging(log_path: Optional[str] = None) -> logging.Logger:
    """ファイル出力ロガーを初期化する（console=False の EXE 実行時の調査用）"""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    target_path = log_path or get_log_file_path()

    # 多重初期化を防止
    if any(
        isinstance(handler, RotatingFileHandler)
        and os.path.abspath(getattr(handler, "baseFilename", "")) == os.path.abspath(target_path)
        for handler in logger.handlers
    ):
        return logger

    try:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        handler = RotatingFileHandler(
            target_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    except OSError:
        # ログ出力先に書き込めない場合でもアプリ起動は継続する
        pass

    return logger


def _format_unhandled_exception(exc_type, exc_value, exc_tb) -> str:
    return "".join(traceback.format_exception(exc_type, exc_value, exc_tb))


def install_excepthook(logger: Optional[logging.Logger] = None, log_path: Optional[str] = None) -> None:
    """未捕捉例外をログファイルへ記録し、可能であればダイアログで通知するフックを設定する"""
    target_logger = logger or logging.getLogger(LOGGER_NAME)
    target_log_path = log_path or get_log_file_path()
    original_hook = sys.__excepthook__

    def _excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            original_hook(exc_type, exc_value, exc_tb)
            return

        detail = _format_unhandled_exception(exc_type, exc_value, exc_tb)
        target_logger.critical("Unhandled exception occurred:\n%s", detail)

        app = QApplication.instance()
        if app is not None and not app.closingDown():
            try:
                QMessageBox.critical(
                    None,
                    "予期しないエラー",
                    "予期しないエラーが発生しました。\n"
                    "問題が続く場合は以下のログファイルを添えて報告してください。\n\n"
                    f"エラー: {exc_value}\n"
                    f"ログファイル: {target_log_path}",
                )
            except Exception:
                pass

        original_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook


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
    log_path = get_log_file_path()
    logger = setup_logging(log_path)
    install_excepthook(logger=logger, log_path=log_path)
    logger.info("FireReviewPDF v%s starting", __version__)

    raw_argv = list(sys.argv) if argv is None else list(argv)
    app = QApplication.instance()
    if app is None:
        app = QApplication(raw_argv)
    app.setApplicationName("FireReviewPDF")
    app.setApplicationVersion(__version__)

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
