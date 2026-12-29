"""Issue #142: プロパティパネル「📐 計算値を表示」トグルボタン化の回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CustomTextItem
from firereview.ui.panels.property_panel import PropertyPanel
from firereview.ui.preferences_dialog import PreferencesDialog


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Cancel)


@pytest.fixture
def window(qtbot, tmp_path):
    pdf_path = str(tmp_path / "sample.pdf")
    doc = fitz.open()
    doc.new_page(width=800, height=600)
    doc.save(pdf_path)
    doc.close()

    win = MainWindow()
    qtbot.addWidget(win)
    win.resize(1200, 900)
    win.show()
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    win.fit_to_page()
    win.model.set_calibration(QPointF(0, 0), QPointF(100, 0), 1000.0, page_num=0)
    qtbot.wait(50)
    yield win
    win.set_dirty(False)
    win.document_manager.cleanup_temp_dir()


def _find_label_child(shape_item):
    for child in shape_item.childItems():
        if isinstance(child, CustomTextItem) and child.data(3) == "label":
            return child
    return None


def _drag_scene(qtbot, canvas, start_scene: QPointF, delta: QPointF, steps: int = 5):
    v1 = canvas.mapFromScene(start_scene)
    v2 = canvas.mapFromScene(start_scene + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(round(v.x())), int(round(v.y()))))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(40)


def _create_poly_and_line(win):
    win.set_tool(ToolMode.SELECT)
    win.on_polygon_complete(
        [QPointF(200, 200), QPointF(500, 200), QPointF(500, 400), QPointF(200, 400)]
    )
    win.on_polyline_complete([QPointF(100, 500), QPointF(600, 500)])
    poly_ann, line_ann = win.model.annotations[0], win.model.annotations[1]
    win.on_object_selected_from_panel(poly_ann.id)
    return poly_ann, line_ann


class TestIssue142CalcToggleButton:
    def test_calc_button_is_checkable_toggle_in_measurement_section(self, qtbot):
        """「計測値」セクションのボタンがチェック可能な「📐 計算値を表示」トグルボタンであること"""
        panel = PropertyPanel()
        qtbot.addWidget(panel)

        section_labels = [
            lbl.text() for lbl in panel.calc_container.findChildren(QLabel)
        ]
        assert "計測値" in section_labels
        assert panel.calc_btn.text() == "📐 計算値を表示"
        assert panel.calc_btn.isCheckable() is True
        assert panel.calc_btn.isChecked() is False
        assert "QPushButton:checked" in panel.calc_btn.styleSheet()
        assert "ON" in panel.calc_btn.toolTip()
        assert "OFF" in panel.calc_btn.toolTip()

    def test_toggle_on_and_off_shows_and_hides_measurement_label(self, qtbot, window):
        """ONで計測値が計算・表示され、OFFでモデル値・ラベル・label_edit_btnが非表示になること"""
        poly_ann, _ = _create_poly_and_line(window)
        panel = window.prop_panel

        assert poly_ann.is_calculated is False
        assert panel.calc_btn.isChecked() is False
        assert panel.label_edit_btn.isHidden() is True

        # ON: 計算実行・ラベルと label_edit_btn 表示
        panel.calc_btn.click()
        qtbot.wait(20)
        assert panel.calc_btn.isChecked() is True
        assert poly_ann.is_calculated is True
        assert poly_ann.real_value > 0
        assert poly_ann.text == "6.00 m²"
        assert window.canvas._find_label_item(poly_ann.id) is not None
        assert panel.text_container.isHidden() is False
        assert panel.label_edit_btn.isHidden() is False

        # ラベル編集中に OFF にした場合もラベル編集が終了して非表示になること
        panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id

        panel.calc_btn.click()
        qtbot.wait(20)
        assert panel.calc_btn.isChecked() is False
        assert poly_ann.is_calculated is False
        assert poly_ann.real_value == 0.0
        assert poly_ann.text == ""
        assert window.canvas.editing_label_item_id is None
        assert window.canvas._find_label_item(poly_ann.id) is None
        label_child = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        assert label_child is None or label_child.toPlainText() == ""
        assert panel.text_container.isHidden() is True
        assert panel.label_edit_btn.isHidden() is True

    def test_off_preserves_label_offset_same_page_and_after_redraw(self, qtbot, window):
        """OFFにしても label_offset が保持され、同一ページおよびページ再描画後の再ONで元位置に表示されること"""
        poly_ann, _ = _create_poly_and_line(window)
        panel = window.prop_panel

        # ON -> ラベル編集モードで実際にドラッグして位置を移動
        panel.calc_btn.click()
        qtbot.wait(20)
        panel.label_edit_btn.click()
        qtbot.wait(20)

        poly_item = window.canvas.annotation_items[poly_ann.id]
        orig_label = _find_label_child(poly_item)
        assert orig_label is not None
        center = orig_label.mapToScene(orig_label.boundingRect().center())
        _drag_scene(qtbot, window.canvas, center, QPointF(42.0, -28.0))
        panel.label_edit_btn.click()
        qtbot.wait(20)

        expected_offset = list(poly_ann.label_offset)
        tol = max(2.0, 1.5 / max(window.canvas.transform().m11(), 0.01))
        assert abs(expected_offset[0] - 42.0) < tol
        assert abs(expected_offset[1] - (-28.0)) < tol
        orig_pos = orig_label.pos()
        expected_qoffset = QPointF(expected_offset[0], expected_offset[1])

        # 1. 同一ページで OFF -> ON
        panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is False
        assert poly_ann.text == ""
        assert poly_ann.label_offset == expected_offset

        panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert poly_ann.text == "6.00 m²"
        assert poly_ann.label_offset == expected_offset
        restored_same_page = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        assert restored_same_page is not None
        assert restored_same_page.label_offset == expected_qoffset
        assert restored_same_page.pos() == orig_pos

        # 2. OFF 後にページ再描画 -> 再選択 -> ON
        panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is False
        assert poly_ann.label_offset == expected_offset

        window.update_page_view()
        qtbot.wait(20)
        assert _find_label_child(window.canvas.annotation_items[poly_ann.id]) is None

        window.on_object_selected_from_panel(poly_ann.id)
        assert panel.calc_btn.isChecked() is False

        panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert poly_ann.text == "6.00 m²"
        assert poly_ann.label_offset == expected_offset
        restored_after_redraw = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        assert restored_after_redraw is not None
        assert restored_after_redraw.label_offset == expected_qoffset
        assert restored_after_redraw.pos() == orig_pos

    def test_undo_redo_syncs_model_and_toggle_state(self, qtbot, window):
        """ON/OFF の切り替えが Undo/Redo で復元され、トグル状態も同期すること"""
        poly_ann, _ = _create_poly_and_line(window)
        panel = window.prop_panel

        # ON -> OFF
        panel.calc_btn.click()
        qtbot.wait(20)
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "計測値の計算"
        assert panel.calc_btn.isChecked() is True
        assert poly_ann.is_calculated is True

        panel.calc_btn.click()
        qtbot.wait(20)
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "計測値の非表示"
        assert panel.calc_btn.isChecked() is False
        assert poly_ann.is_calculated is False
        assert poly_ann.text == ""

        # Undo (OFF -> ON)
        window.undo()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert poly_ann.text == "6.00 m²"
        assert panel.calc_btn.isChecked() is True
        assert panel.label_edit_btn.isHidden() is False

        # Undo (ON -> 未計算)
        window.undo()
        qtbot.wait(20)
        assert poly_ann.is_calculated is False
        assert poly_ann.real_value == 0.0
        assert poly_ann.text == ""
        assert panel.calc_btn.isChecked() is False
        assert panel.label_edit_btn.isHidden() is True

        # Redo (未計算 -> ON)
        window.redo()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert poly_ann.text == "6.00 m²"
        assert panel.calc_btn.isChecked() is True
        assert panel.label_edit_btn.isHidden() is False

        # Redo (ON -> OFF)
        window.redo()
        qtbot.wait(20)
        assert poly_ann.is_calculated is False
        assert poly_ann.real_value == 0.0
        assert poly_ann.text == ""
        assert panel.calc_btn.isChecked() is False
        assert panel.label_edit_btn.isHidden() is True

    def test_uncalibrated_toggle_on_reverts_and_warns(self, qtbot, window, monkeypatch):
        """未キャリブレーション状態でONにすると先にトグルがOFFに戻り、警告からキャリブレーションを開けること"""
        warnings = []
        opened_tabs = []

        def fake_msg_exec(msg_box):
            warnings.append((msg_box.text(), window.prop_panel.calc_btn.isChecked()))
            for btn in msg_box.buttons():
                if btn.text() == "キャリブレーションを開く":
                    monkeypatch.setattr(msg_box, "clickedButton", lambda b=btn: b)
                    break
            return 0

        def fake_pref_exec(dlg):
            opened_tabs.append(dlg.tabs.currentIndex())
            return 0

        monkeypatch.setattr(QMessageBox, "exec", fake_msg_exec)
        monkeypatch.setattr(PreferencesDialog, "exec", fake_pref_exec)

        # キャリブレーション情報をクリア
        window.model.page_calibrations.clear()
        window.model.is_calibrated = False
        window.model.scale_factor = 0.0
        poly_ann, _ = _create_poly_and_line(window)
        panel = window.prop_panel

        emitted = []
        panel.calculate_requested.connect(lambda iid, enabled: emitted.append((iid, enabled)))

        panel.calc_btn.click()
        qtbot.wait(20)

        assert len(warnings) == 1
        assert "キャリブレーション" in warnings[0][0]
        # 警告ダイアログ表示時点で既にトグルがOFFへ復帰していること
        assert warnings[0][1] is False
        assert opened_tabs == [PreferencesDialog.TAB_CALIBRATION]
        assert panel.calc_btn.isChecked() is False
        assert poly_ann.is_calculated is False
        assert poly_ann.text == ""
        # set_calculated_state(False) による復帰時は calculate_requested が再発火しないこと
        assert emitted == [(poly_ann.id, True)]

    def test_toggle_state_syncs_on_selection_switch_clear_and_multi_select(self, qtbot, window):
        """要素切替・clear_panel()・set_multi_selection() でトグル状態が正しく反映され誤発火しないこと"""
        poly_ann, line_ann = _create_poly_and_line(window)
        panel = window.prop_panel

        # poly のみ計算済み ON
        panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert line_ann.is_calculated is False
        assert panel.calc_btn.isChecked() is True

        emitted = []
        panel.calculate_requested.connect(lambda iid, enabled: emitted.append((iid, enabled)))

        # 未計算の line に切替 -> OFF
        window.on_object_selected_from_panel(line_ann.id)
        qtbot.wait(20)
        assert panel.calc_btn.isChecked() is False

        # 計算済みの poly に戻す -> ON
        window.on_object_selected_from_panel(poly_ann.id)
        qtbot.wait(20)
        assert panel.calc_btn.isChecked() is True

        # 複数選択 -> OFF & 非表示
        panel.set_multi_selection([poly_ann.id, line_ann.id])
        assert panel.calc_btn.isChecked() is False
        assert panel.calc_container.isHidden() is True

        # 再び poly を選択 -> ON
        window.on_object_selected_from_panel(poly_ann.id)
        assert panel.calc_btn.isChecked() is True

        # clear_panel() -> OFF & 非表示
        panel.clear_panel()
        assert panel.calc_btn.isChecked() is False
        assert panel.calc_container.isHidden() is True

        # 選択同期・クリア操作でシグナルが誤発火していないこと
        assert emitted == []
        assert poly_ann.is_calculated is True
        assert line_ann.is_calculated is False
