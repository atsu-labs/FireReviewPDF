"""Issue #115: ファイルメニューのプロジェクト中心整理・ツールバー構成・表示重なり防止の回帰テスト。"""

from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QFontMetrics, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu

from firereview.main_window import MainWindow
from firereview.ui.components.main_menubar import MainMenuBar
from firereview.ui.components.main_toolbar import MainToolBar
from firereview.ui.styles import GLOBAL_STYLE


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _send_key(widget, key, modifiers=Qt.NoModifier):
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, modifiers)
    widget.keyPressEvent(ev)


class TestIssue115FileMenuAndToolbar:
    def test_file_menu_project_first_order_shortcuts_and_signals(self, qapp):
        """ファイルメニューがプロジェクト優先構成・正しいショートカット・区切り線順に整理されていること"""
        menubar = MainMenuBar()
        file_menu = menubar.file_menu
        assert file_menu is not None

        entries = [
            ("<sep>" if act.isSeparator() else act.text()) for act in file_menu.actions()
        ]
        assert entries == [
            "プロジェクトを開く",
            "プロジェクトを保存",
            "名前を付けて保存...",
            "<sep>",
            "PDF図面を開く",
            "背景PDFを差し替え",
            "<sep>",
            "PDFを書き出し",
        ]

        actions = {act.text(): act for act in file_menu.actions() if not act.isSeparator()}
        assert "プロジェクトを読み込み" not in actions
        assert actions["プロジェクトを開く"].shortcut() == QKeySequence("Ctrl+O")
        assert actions["プロジェクトを保存"].shortcut() == QKeySequence("Ctrl+S")
        assert actions["名前を付けて保存..."].shortcut() == QKeySequence("Ctrl+Shift+S")
        assert actions["PDF図面を開く"].shortcut() == QKeySequence("Ctrl+Shift+O")
        assert actions["背景PDFを差し替え"].shortcut() == QKeySequence()
        assert actions["PDFを書き出し"].shortcut() == QKeySequence("Ctrl+E")

        # 各アクションのトリガーで対応シグナルが発火すること
        signal_map = [
            ("プロジェクトを開く", menubar.load_project_requested),
            ("プロジェクトを保存", menubar.save_project_requested),
            ("名前を付けて保存...", menubar.save_project_as_requested),
            ("PDF図面を開く", menubar.open_pdf_requested),
            ("背景PDFを差し替え", menubar.swap_pdf_requested),
            ("PDFを書き出し", menubar.export_pdf_requested),
        ]
        for label, sig in signal_map:
            fired = []
            sig.connect(lambda: fired.append(True))
            actions[label].trigger()
            assert len(fired) == 1

    def test_toolbar_quick_actions_order_tooltips_icons_and_connections(self, qapp):
        """ツールバーのクイック操作が プロジェクトを開く→PDF図面を開く→保存→書き出し の4ボタン構成で接続されていること"""
        toolbar = MainToolBar()
        assert len(toolbar.quick_action_btns) == 4
        assert [btn.toolTip() for btn in toolbar.quick_action_btns] == [
            "プロジェクトを開く (Ctrl+O)",
            "PDF図面を開く (Ctrl+Shift+O)",
            "プロジェクトを保存 (Ctrl+S)",
            "PDFを書き出し (Ctrl+E)",
        ]
        for btn in toolbar.quick_action_btns:
            assert not btn.icon().isNull()

        win = MainWindow()
        try:
            load_mock = MagicMock()
            open_mock = MagicMock()
            save_mock = MagicMock()
            export_mock = MagicMock()
            win.load_project = load_mock
            win.open_pdf = open_mock
            win.save_project = save_mock
            win.export_pdf = export_mock

            win.toolbar.quick_action_btns[0].click()
            win.toolbar.quick_action_btns[1].click()
            win.toolbar.quick_action_btns[2].click()
            win.toolbar.quick_action_btns[3].click()

            assert load_mock.call_count == 1
            assert open_mock.call_count == 1
            assert save_mock.call_count == 1
            assert export_mock.call_count == 1
        finally:
            win.close()

    def test_main_window_ctrl_o_and_ctrl_shift_o_shortcuts(self, qapp):
        """Ctrl+O がプロジェクトを開く、Ctrl+Shift+O がPDF図面を開くへ一致してルーティングされること"""
        win = MainWindow()
        try:
            load_mock = MagicMock()
            open_mock = MagicMock()
            win.load_project = load_mock
            win.open_pdf = open_mock

            _send_key(win, Qt.Key_O, Qt.ControlModifier)
            assert load_mock.call_count == 1
            assert open_mock.call_count == 0

            _send_key(win, Qt.Key_O, Qt.ControlModifier | Qt.ShiftModifier)
            assert load_mock.call_count == 1
            assert open_mock.call_count == 1
        finally:
            win.close()

    def test_menu_min_width_and_global_style_prevent_text_shortcut_overlap(self, qapp):
        """各メニューの最小幅とスタイル余白により項目文字列とショートカット表記が重ならないこと"""
        assert "QMenu {{" not in GLOBAL_STYLE  # テンプレート波括弧の展開漏れがないこと
        assert "QMenu {" in GLOBAL_STYLE
        assert "QMenu::item {" in GLOBAL_STYLE
        assert "padding:" in GLOBAL_STYLE

        win = MainWindow()
        try:
            win.setStyleSheet(GLOBAL_STYLE)
            for menu in (
                win.menubar.file_menu,
                win.menubar.edit_menu,
                win.menubar.view_menu,
                win.menubar.settings_menu,
            ):
                menu.aboutToShow.emit()
                fm = QFontMetrics(menu.font())
                max_text_w = max(
                    (
                        fm.horizontalAdvance(a.text())
                        for a in menu.actions()
                        if not a.isSeparator()
                    ),
                    default=0,
                )
                max_sc_w = max(
                    (
                        fm.horizontalAdvance(a.shortcut().toString(QKeySequence.NativeText))
                        for a in menu.actions()
                        if not a.isSeparator() and not a.shortcut().isEmpty()
                    ),
                    default=0,
                )
                min_gap = 48 if max_sc_w > 0 else 0
                assert menu.minimumWidth() >= max_text_w + max_sc_w + min_gap
                assert menu.sizeHint().width() >= menu.minimumWidth()
        finally:
            win.close()

    def test_main_window_file_menu_actions_connected_to_handlers(self, qapp):
        """メニューバーのファイルメニュー各項目が MainWindow の対応ハンドラへ接続されていること"""
        win = MainWindow()
        try:
            load_mock = MagicMock()
            open_mock = MagicMock()
            save_mock = MagicMock()
            save_as_mock = MagicMock()
            swap_mock = MagicMock()
            export_mock = MagicMock()

            win.load_project = load_mock
            win.open_pdf = open_mock
            win.save_project = save_mock
            win.save_project_as = save_as_mock
            win.swap_pdf = swap_mock
            win.export_pdf = export_mock

            actions = {
                act.text(): act for act in win.menubar.file_menu.actions() if not act.isSeparator()
            }
            actions["プロジェクトを開く"].trigger()
            actions["PDF図面を開く"].trigger()
            actions["プロジェクトを保存"].trigger()
            actions["名前を付けて保存..."].trigger()
            actions["背景PDFを差し替え"].trigger()
            actions["PDFを書き出し"].trigger()

            assert load_mock.call_count == 1
            assert open_mock.call_count == 1
            assert save_mock.call_count == 1
            assert save_as_mock.call_count == 1
            assert swap_mock.call_count == 1
            assert export_mock.call_count == 1
        finally:
            win.close()

    def test_adjust_menu_min_width_ignores_hidden_actions_and_strips_mnemonics(self, qapp):
        """_adjust_menu_min_width が非表示アクション除外と & ニーモニック除去を行うこと"""
        menu = QMenu()
        open_act = QAction("開く", menu)
        open_act.setShortcut("Ctrl+O")
        menu.addAction(open_act)
        MainMenuBar._adjust_menu_min_width(menu)
        base_width = menu.minimumWidth()

        hidden_long_act = QAction("非常に長い非表示メニュー項目テキスト" * 3, menu)
        hidden_long_act.setVisible(False)
        menu.addAction(hidden_long_act)
        MainMenuBar._adjust_menu_min_width(menu)
        assert menu.minimumWidth() == base_width

        hidden_long_act.setVisible(True)
        MainMenuBar._adjust_menu_min_width(menu)
        assert menu.minimumWidth() > base_width

        # floor 幅 (220px) を超える文字列で単独 & ニーモニックが幅に含まれないことを確認
        menu_mnemonic = QMenu()
        act_mnemonic = QAction("&プロジェクト設定と&図面レイアウト詳細確認メニュー(&O)", menu_mnemonic)
        act_mnemonic.setShortcut("Ctrl+O")
        menu_mnemonic.addAction(act_mnemonic)
        MainMenuBar._adjust_menu_min_width(menu_mnemonic)

        menu_plain = QMenu()
        act_plain = QAction("プロジェクト設定と図面レイアウト詳細確認メニュー(O)", menu_plain)
        act_plain.setShortcut("Ctrl+O")
        menu_plain.addAction(act_plain)
        MainMenuBar._adjust_menu_min_width(menu_plain)

        assert menu_mnemonic.minimumWidth() > 220
        assert menu_mnemonic.minimumWidth() == menu_plain.minimumWidth()

        # エスケープされた && は実文字 & として幅計測されること (floor 幅 160px 超)
        menu_escaped = QMenu()
        act_escaped = QAction("プロジェクト保存 && 図面レイアウト確認および出力", menu_escaped)
        menu_escaped.addAction(act_escaped)
        MainMenuBar._adjust_menu_min_width(menu_escaped)

        fm_escaped = QFontMetrics(menu_escaped.font())
        single_amp_w = fm_escaped.horizontalAdvance("プロジェクト保存 & 図面レイアウト確認および出力")
        double_amp_w = fm_escaped.horizontalAdvance("プロジェクト保存 && 図面レイアウト確認および出力")
        no_amp_w = fm_escaped.horizontalAdvance("プロジェクト保存  図面レイアウト確認および出力")

        # アイコンなし・ショートカットなしのため padding(56) + gap(16) = 72
        assert menu_escaped.minimumWidth() > 160
        assert menu_escaped.minimumWidth() == single_amp_w + 72
        assert no_amp_w + 72 < menu_escaped.minimumWidth() < double_amp_w + 72

