import os
import sys
from typing import Optional, Sequence

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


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
    raw_argv = list(sys.argv) if argv is None else list(argv)
    app = QApplication.instance()
    if app is None:
        app = QApplication(raw_argv)
    window = MainWindow()
    window.show()

    candidate_args = raw_argv if argv is not None else app.arguments()
    startup_path = extract_startup_file_path(candidate_args)
    if startup_path:
        QTimer.singleShot(0, lambda path=startup_path: window.open_startup_file(path))

    return app.exec()
