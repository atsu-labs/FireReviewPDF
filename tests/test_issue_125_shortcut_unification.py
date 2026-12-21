"""Issue #125: MainMenuBar と MainWindow.keyPressEvent のショートカット定義一元化の回帰テスト。"""

from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from firereview.main_window import MainWindow
from firereview.ui.components.main_menubar import MainMenuBar


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _send_key(widget, key, modifiers=Qt.NoModifier):
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, modifiers)
    widget.keyPressEvent(ev)


class TestIssue125ShortcutUnification:
    def test_redo_action_defines_both_ctrl_y_and_ctrl_shift_z(self, qapp):
        """redo_action の主ショートカットは Ctrl+Y を保ちつつ Ctrl+Shift+Z も定義されていること"""
        menubar = MainMenuBar()
        assert menubar.redo_action.shortcut() == QKeySequence("Ctrl+Y")
        assert menubar.redo_action.shortcuts() == [
            QKeySequence("Ctrl+Y"),
            QKeySequence("Ctrl+Shift+Z"),
        ]

    def test_key_press_event_follows_menubar_action_shortcuts(self, qapp):
        """MainMenuBar のショートカット定義を変更すると MainWindow.keyPressEvent のルーティングも追従すること"""
        win = MainWindow()
        try:
            load_mock = MagicMock()
            open_mock = MagicMock()
            undo_mock = MagicMock()
            redo_mock = MagicMock()
            win.load_project = load_mock
            win.open_pdf = open_mock
            win.undo = undo_mock
            win.redo = redo_mock

            # 既定ショートカット（Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+O / Ctrl+Shift+O）が動作すること
            _send_key(win, Qt.Key_Z, Qt.ControlModifier)
            _send_key(win, Qt.Key_Y, Qt.ControlModifier)
            _send_key(win, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
            _send_key(win, Qt.Key_O, Qt.ControlModifier)
            _send_key(win, Qt.Key_O, Qt.ControlModifier | Qt.ShiftModifier)
            assert undo_mock.call_count == 1
            assert redo_mock.call_count == 2
            assert load_mock.call_count == 1
            assert open_mock.call_count == 1

            # MainMenuBar 側のショートカット定義を差し替えると keyPressEvent 側も単一ソースとして追従すること
            win.menubar.load_action.setShortcut("Ctrl+Alt+O")
            _send_key(win, Qt.Key_O, Qt.ControlModifier)
            assert load_mock.call_count == 1
            _send_key(win, Qt.Key_O, Qt.ControlModifier | Qt.AltModifier)
            assert load_mock.call_count == 2
        finally:
            win.close()

    def test_no_conflicting_qshortcut_for_ctrl_shift_z(self, qapp):
        """redo_action の Ctrl+Shift+Z と衝突する QShortcut が MainWindow に登録されていないこと"""
        win = MainWindow()
        try:
            assert not hasattr(win, "shortcut_redo_shift_z")
            ctrl_shift_z = QKeySequence("Ctrl+Shift+Z")
            qshortcuts = win.findChildren(QShortcut)
            assert not any(sc.key() == ctrl_shift_z for sc in qshortcuts)
            assert ctrl_shift_z in win.menubar.redo_action.shortcuts()
        finally:
            win.close()
