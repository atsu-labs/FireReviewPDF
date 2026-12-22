import re

from PySide6.QtWidgets import QMenuBar, QMenu
from PySide6.QtGui import QAction, QFontMetrics, QKeySequence
from PySide6.QtCore import Signal
import qtawesome as qta


class MainMenuBar(QMenuBar):
    open_pdf_requested = Signal()
    swap_pdf_requested = Signal()
    save_project_requested = Signal()
    save_project_as_requested = Signal()
    load_project_requested = Signal()
    export_pdf_requested = Signal()
    preferences_requested = Signal()

    # 編集操作シグナル
    undo_requested = Signal()
    redo_requested = Signal()
    cut_requested = Signal()
    copy_requested = Signal()
    paste_requested = Signal()

    # ビュー・ページ操作シグナル
    zoom_in_requested = Signal()
    zoom_out_requested = Signal()
    fit_to_page_requested = Signal()
    actual_size_requested = Signal()
    prev_page_requested = Signal()
    next_page_requested = Signal()

    # ヘルプ操作シグナル
    about_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(
            "QMenuBar { background-color: #151521; color: #ffffff; border-bottom: 1px solid #333344; } "
            "QMenuBar::item:selected { background-color: #2a2a3d; }"
        )
        self._setup_menus()

    def _setup_menus(self):
        self.file_menu = self.addMenu("ファイル")

        self.load_action = QAction("プロジェクトを開く", self)
        self.load_action.setShortcut("Ctrl+O")
        self.load_action.triggered.connect(self.load_project_requested.emit)
        self.file_menu.addAction(self.load_action)

        save_action = QAction("プロジェクトを保存", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_project_requested.emit)
        self.file_menu.addAction(save_action)

        save_as_action = QAction("名前を付けて保存...", self)
        save_as_action.setShortcut("Ctrl+Shift+S")
        save_as_action.triggered.connect(self.save_project_as_requested.emit)
        self.file_menu.addAction(save_as_action)

        self.file_menu.addSeparator()

        self.open_action = QAction("PDF図面を開く", self)
        self.open_action.setShortcut("Ctrl+Shift+O")
        self.open_action.triggered.connect(self.open_pdf_requested.emit)
        self.file_menu.addAction(self.open_action)

        swap_action = QAction("背景PDFを差し替え", self)
        swap_action.triggered.connect(self.swap_pdf_requested.emit)
        self.file_menu.addAction(swap_action)

        self.file_menu.addSeparator()

        export_action = QAction("PDFを書き出し", self)
        export_action.setShortcut("Ctrl+E")
        export_action.triggered.connect(self.export_pdf_requested.emit)
        self.file_menu.addAction(export_action)

        # 編集メニュー
        self.edit_menu = self.addMenu("編集")

        self.undo_action = QAction("元に戻す", self)
        self.undo_action.setShortcut("Ctrl+Z")
        self.undo_action.setEnabled(False)
        self.undo_action.triggered.connect(self.undo_requested.emit)
        self.edit_menu.addAction(self.undo_action)

        self.redo_action = QAction("やり直す", self)
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.redo_action.setEnabled(False)
        self.redo_action.triggered.connect(self.redo_requested.emit)
        self.edit_menu.addAction(self.redo_action)

        self.edit_menu.addSeparator()

        self.cut_action = QAction("切り取り", self)
        self.cut_action.setShortcut("Ctrl+X")
        self.cut_action.setEnabled(False)
        self.cut_action.triggered.connect(self.cut_requested.emit)
        self.edit_menu.addAction(self.cut_action)

        self.copy_action = QAction("コピー", self)
        self.copy_action.setShortcut("Ctrl+C")
        self.copy_action.setEnabled(False)
        self.copy_action.triggered.connect(self.copy_requested.emit)
        self.edit_menu.addAction(self.copy_action)

        self.paste_action = QAction("貼り付け", self)
        self.paste_action.setShortcut("Ctrl+V")
        self.paste_action.setEnabled(False)
        self.paste_action.triggered.connect(self.paste_requested.emit)
        self.edit_menu.addAction(self.paste_action)

        # 表示メニュー
        self.view_menu = self.addMenu("表示")

        zoom_in_action = QAction("拡大", self)
        zoom_in_action.setShortcut("Ctrl++")
        zoom_in_action.triggered.connect(self.zoom_in_requested.emit)
        self.view_menu.addAction(zoom_in_action)

        zoom_out_action = QAction("縮小", self)
        zoom_out_action.setShortcut("Ctrl+-")
        zoom_out_action.triggered.connect(self.zoom_out_requested.emit)
        self.view_menu.addAction(zoom_out_action)

        self.view_menu.addSeparator()

        fit_page_action = QAction("ページ全体を表示", self)
        fit_page_action.setShortcut("Ctrl+0")
        fit_page_action.triggered.connect(self.fit_to_page_requested.emit)
        self.view_menu.addAction(fit_page_action)

        actual_size_action = QAction("100% 実寸大表示", self)
        actual_size_action.setShortcut("Ctrl+1")
        actual_size_action.triggered.connect(self.actual_size_requested.emit)
        self.view_menu.addAction(actual_size_action)

        self.view_menu.addSeparator()

        prev_page_action = QAction("前のページ", self)
        prev_page_action.setShortcut("PageUp")
        prev_page_action.triggered.connect(self.prev_page_requested.emit)
        self.view_menu.addAction(prev_page_action)

        next_page_action = QAction("次のページ", self)
        next_page_action.setShortcut("PageDown")
        next_page_action.triggered.connect(self.next_page_requested.emit)
        self.view_menu.addAction(next_page_action)

        # 設定メニュー
        self.settings_menu = self.addMenu("設定")
        pref_action = QAction(qta.icon('fa5s.cog', color='white'), "環境設定...", self)
        pref_action.setShortcut("Ctrl+,")
        pref_action.triggered.connect(self.preferences_requested.emit)
        self.settings_menu.addAction(pref_action)

        # ヘルプメニュー
        self.help_menu = self.addMenu("ヘルプ")
        self.about_action = QAction("バージョン情報...", self)
        self.about_action.triggered.connect(self.about_requested.emit)
        self.help_menu.addAction(self.about_action)

        for menu in (
            self.file_menu,
            self.edit_menu,
            self.view_menu,
            self.settings_menu,
            self.help_menu,
        ):
            self._adjust_menu_min_width(menu)
            menu.aboutToShow.connect(lambda m=menu: self._adjust_menu_min_width(m))

    @staticmethod
    def _adjust_menu_min_width(menu: QMenu):
        """メニュー項目テキストとショートカット列が重ならないよう最小幅を算出・設定する"""
        fm = QFontMetrics(menu.font())
        max_text_width = 0
        max_shortcut_width = 0
        has_icon = False
        for act in menu.actions():
            if act.isSeparator() or not act.isVisible():
                continue
            display_text = re.sub(r"&(.)", r"\1", act.text())
            max_text_width = max(max_text_width, fm.horizontalAdvance(display_text))
            sc_text = act.shortcut().toString(QKeySequence.NativeText)
            if sc_text:
                max_shortcut_width = max(max_shortcut_width, fm.horizontalAdvance(sc_text))
            if not act.icon().isNull():
                has_icon = True

        horizontal_padding = 56 + (24 if has_icon else 0)
        column_gap = 48 if max_shortcut_width > 0 else 16
        required_width = max_text_width + max_shortcut_width + horizontal_padding + column_gap
        floor_width = 220 if max_shortcut_width > 0 else 160
        menu.setMinimumWidth(max(required_width, floor_width))

    def set_undo_enabled(self, enabled: bool):
        self.undo_action.setEnabled(enabled)

    def set_redo_enabled(self, enabled: bool):
        self.redo_action.setEnabled(enabled)

    def set_cut_enabled(self, enabled: bool):
        self.cut_action.setEnabled(enabled)

    def set_copy_enabled(self, enabled: bool):
        self.copy_action.setEnabled(enabled)

    def set_paste_enabled(self, enabled: bool):
        self.paste_action.setEnabled(enabled)

