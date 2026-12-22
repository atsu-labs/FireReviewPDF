import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ... import __version__

REPO_URL = "https://github.com/atsu-labs/FireReviewPDF"


def get_bundled_doc_path(filename: str) -> str:
    """同梱ドキュメント（LICENSE / THIRD_PARTY_NOTICES.md）の絶対パスを返す"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, filename)
    project_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
    )
    return os.path.join(project_root, filename)


def load_bundled_doc_text(filename: str) -> str:
    """同梱ドキュメントのテキストを読み込む（見つからない場合は案内文を返す）"""
    path = get_bundled_doc_path(filename)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    return f"{filename} を読み込めませんでした。\nリポジトリ ({REPO_URL}) を参照してください。"


class AboutDialog(QDialog):
    """アプリバージョンおよびライセンス情報を表示するダイアログ"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FireReviewPDF について")
        self.resize(620, 480)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        title_label = QLabel(f"<h2>FireReviewPDF</h2>")
        title_label.setTextFormat(Qt.RichText)
        layout.addWidget(title_label)

        info_label = QLabel(
            f"バージョン: <b>{__version__}</b><br>"
            "建築図面注釈・計測ソフトウェア<br>"
            "ライセンス: GNU Affero General Public License v3.0 (AGPL-3.0)<br>"
            f'リポジトリ: <a href="{REPO_URL}">{REPO_URL}</a>'
        )
        info_label.setTextFormat(Qt.RichText)
        info_label.setOpenExternalLinks(True)
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        tabs = QTabWidget(self)
        tabs.addTab(
            self._create_readonly_text_tab(load_bundled_doc_text("THIRD_PARTY_NOTICES.md")),
            "サードパーティライセンス",
        )
        tabs.addTab(
            self._create_readonly_text_tab(load_bundled_doc_text("LICENSE")),
            "LICENSE (AGPL-3.0)",
        )
        layout.addWidget(tabs, 1)

        button_layout = QHBoxLayout()
        about_qt_btn = QPushButton("Qt について", self)
        about_qt_btn.clicked.connect(lambda: QMessageBox.aboutQt(self, "Qt について"))
        button_layout.addWidget(about_qt_btn)

        button_layout.addStretch(1)

        close_btn = QPushButton("閉じる", self)
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        button_layout.addWidget(close_btn)

        layout.addLayout(button_layout)

    def _create_readonly_text_tab(self, text: str) -> QWidget:
        widget = QWidget(self)
        tab_layout = QVBoxLayout(widget)
        tab_layout.setContentsMargins(6, 6, 6, 6)

        editor = QPlainTextEdit(widget)
        editor.setReadOnly(True)
        editor.setPlainText(text)
        tab_layout.addWidget(editor)
        return widget
