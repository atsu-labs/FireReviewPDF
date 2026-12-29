from unittest.mock import patch

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.preferences_dialog import PreferencesDialog


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def main_window(qapp):
    win = MainWindow()
    yield win
    win.set_dirty(False)
    win.close()


class _FakeMessageBoxController:
    """QMessageBox のボタン構成を記録し、指定ボタン押下またはキャンセルを再現する"""

    def __init__(self, action: str):
        # action: "open", "cancel", "close" (clickedButton() -> None)
        self.action = action
        self.instances = []

    def patch_exec(self):
        controller = self

        def _fake_exec(msg_box):
            controller.instances.append(msg_box)
            open_btn = None
            cancel_btn = None
            for btn in msg_box.buttons():
                if btn.text() == "キャリブレーションを開く":
                    open_btn = btn
                elif btn.text() == "キャンセル":
                    cancel_btn = btn
            if controller.action == "open":
                chosen = open_btn
            elif controller.action == "cancel":
                chosen = cancel_btn
            else:
                chosen = None
            # clickedButton() は内部状態に依存するためインスタンス上で差し替える
            msg_box.clickedButton = lambda: chosen
            return 0

        return _fake_exec


def _assert_warning_buttons(msg_box, expected_text: str):
    button_texts = [btn.text() for btn in msg_box.buttons()]
    assert msg_box.icon() == QMessageBox.Warning
    assert msg_box.windowTitle() == "警告"
    assert msg_box.text() == expected_text
    assert "キャリブレーションを開く" in button_texts
    assert "キャンセル" in button_texts
    assert msg_box.defaultButton() is not None
    assert msg_box.defaultButton().text() == "キャリブレーションを開く"
    assert msg_box.escapeButton() is not None
    assert msg_box.escapeButton().text() == "キャンセル"


def _capture_pref_dialog_exec():
    """PreferencesDialog.exec() をモックし、開かれたダイアログのタブインデックスを記録する"""
    opened_tabs = []

    def _fake_exec(dlg):
        opened_tabs.append(dlg.tabs.currentIndex())
        return 0

    return opened_tabs, _fake_exec


class TestCalibrationWarningShortcut:
    def test_on_calculate_requested_open_calibration(self, main_window):
        ann = main_window.canvas_controller.add_to_model(
            "polyline", [QPointF(0, 0), QPointF(100, 0)]
        )
        msg_ctrl = _FakeMessageBoxController("open")
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with (
            patch.object(QMessageBox, "exec", new=msg_ctrl.patch_exec()),
            patch.object(PreferencesDialog, "exec", new=fake_pref_exec),
        ):
            main_window.on_calculate_requested(ann.id)

        assert len(msg_ctrl.instances) == 1
        _assert_warning_buttons(
            msg_ctrl.instances[0],
            "キャリブレーションが完了していません。先にキャリブレーションを行ってください。",
        )
        assert opened_tabs == [PreferencesDialog.TAB_CALIBRATION]
        assert ann.is_calculated is False

    @pytest.mark.parametrize("action", ["cancel", "close"])
    def test_on_calculate_requested_cancel_or_close(self, main_window, action):
        ann = main_window.canvas_controller.add_to_model(
            "polyline", [QPointF(0, 0), QPointF(100, 0)]
        )
        msg_ctrl = _FakeMessageBoxController(action)
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with (
            patch.object(QMessageBox, "exec", new=msg_ctrl.patch_exec()),
            patch.object(PreferencesDialog, "exec", new=fake_pref_exec),
        ):
            main_window.on_calculate_requested(ann.id)

        assert len(msg_ctrl.instances) == 1
        _assert_warning_buttons(
            msg_ctrl.instances[0],
            "キャリブレーションが完了していません。先にキャリブレーションを行ってください。",
        )
        assert opened_tabs == []
        assert ann.is_calculated is False

    def test_on_circle_drag_complete_open_calibration(self, main_window):
        msg_ctrl = _FakeMessageBoxController("open")
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with (
            patch.object(QMessageBox, "exec", new=msg_ctrl.patch_exec()),
            patch.object(PreferencesDialog, "exec", new=fake_pref_exec),
        ):
            main_window.on_circle_drag_complete(QPointF(50, 50), radius_px=1)

        assert len(msg_ctrl.instances) == 1
        _assert_warning_buttons(
            msg_ctrl.instances[0],
            "半径を指定して円を描画するには、先にキャリブレーションを行ってください。",
        )
        assert opened_tabs == [PreferencesDialog.TAB_CALIBRATION]
        assert len(main_window.model.annotations) == 0

    @pytest.mark.parametrize("action", ["cancel", "close"])
    def test_on_circle_drag_complete_cancel_or_close(self, main_window, action):
        msg_ctrl = _FakeMessageBoxController(action)
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with (
            patch.object(QMessageBox, "exec", new=msg_ctrl.patch_exec()),
            patch.object(PreferencesDialog, "exec", new=fake_pref_exec),
        ):
            main_window.on_circle_drag_complete(QPointF(50, 50), radius_px=1)

        assert len(msg_ctrl.instances) == 1
        _assert_warning_buttons(
            msg_ctrl.instances[0],
            "半径を指定して円を描画するには、先にキャリブレーションを行ってください。",
        )
        assert opened_tabs == []
        assert len(main_window.model.annotations) == 0


class TestToolbarScaleStatusShortcut:
    def test_scale_status_widget_appearance_and_affordance(self, main_window):
        btn = main_window.toolbar.scale_status_label
        assert btn.objectName() == "ScaleStatusBtn"
        assert btn.isFlat() is True
        assert btn.focusPolicy() == Qt.NoFocus
        assert btn.cursor().shape() == Qt.PointingHandCursor
        assert btn.toolTip() == "クリックしてキャリブレーション設定を開く"
        stylesheet = btn.styleSheet()
        assert ":hover" in stylesheet
        assert "underline" in stylesheet

    def test_click_scale_status_when_uncalibrated_opens_calibration_tab(self, main_window):
        assert main_window._is_current_page_calibrated() is False
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
            main_window.toolbar.scale_status_label.click()

        assert opened_tabs == [PreferencesDialog.TAB_CALIBRATION]

    def test_click_scale_status_when_calibrated_opens_calibration_tab(self, main_window):
        main_window.model.set_calibration_by_ratio(
            100, dpi=main_window.PDF_RENDER_DPI, page_num=0, all_pages=False, total_pages=1
        )
        main_window._update_scale_status_label()
        assert main_window._is_current_page_calibrated() is True
        assert "1/100" in main_window.toolbar.scale_status_label.text()

        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
            main_window.toolbar.scale_status_label.click()

        assert opened_tabs == [PreferencesDialog.TAB_CALIBRATION]


class TestPreferencesDialogInitialTab:
    def test_default_open_uses_general_tab(self, main_window):
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
            main_window._open_preferences_dialog()

        assert opened_tabs == [PreferencesDialog.TAB_GENERAL]

    def test_menubar_signal_opens_general_tab(self, main_window):
        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()

        with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
            main_window.menubar.preferences_requested.emit()

        assert opened_tabs == [PreferencesDialog.TAB_GENERAL]

    @pytest.mark.parametrize("bad_tab", [True, False, -1, 99, "1"])
    def test_invalid_initial_tab_falls_back_to_general(self, main_window, bad_tab):
        dlg = PreferencesDialog(
            main_window,
            main_window.model,
            0,
            1,
            dpi=main_window.PDF_RENDER_DPI,
            initial_tab=bad_tab,
        )
        assert dlg.tabs.currentIndex() == PreferencesDialog.TAB_GENERAL
        dlg.close()

        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()
        with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
            main_window._open_preferences_dialog(initial_tab=bad_tab)
        assert opened_tabs == [PreferencesDialog.TAB_GENERAL]

    def test_reentry_while_calibration_dialog_active_reuses_existing_dialog(self, main_window):
        existing_dlg = PreferencesDialog(
            main_window,
            main_window.model,
            0,
            1,
            dpi=main_window.PDF_RENDER_DPI,
            initial_tab=PreferencesDialog.TAB_GENERAL,
        )
        existing_dlg.hide()
        main_window.pref_dialog = existing_dlg
        main_window._pref_dialog_active = True

        opened_tabs, fake_pref_exec = _capture_pref_dialog_exec()
        try:
            with patch.object(PreferencesDialog, "exec", new=fake_pref_exec):
                main_window._open_calibration_preferences()

            assert opened_tabs == []
            assert main_window.pref_dialog is existing_dlg
            assert existing_dlg.tabs.currentIndex() == PreferencesDialog.TAB_CALIBRATION
            assert existing_dlg.isVisible() is True
        finally:
            main_window._pref_dialog_active = False
            existing_dlg.close()

