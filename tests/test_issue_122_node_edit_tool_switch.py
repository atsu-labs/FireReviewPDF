"""Issue #122: 非SELECTツールからの頂点編集開始時のツール自動切替とガード整理の回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsLineItem, QGraphicsView, QMenu, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CustomTextItem
from firereview.ui.panels.property_panel import PropertyPanel


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)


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


def _drag_vertex(qtbot, canvas, handle, delta: QPointF, steps: int = 5):
    v1 = canvas.mapFromScene(handle.scenePos())
    v2 = canvas.mapFromScene(handle.scenePos() + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(round(v.x())), int(round(v.y()))))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(40)


def _create_base_polygon(win):
    win.set_tool(ToolMode.SELECT)
    win.on_polygon_complete(
        [QPointF(200, 200), QPointF(500, 200), QPointF(500, 400), QPointF(200, 400)]
    )
    poly_ann = win.model.annotations[0]
    win.on_object_selected_from_panel(poly_ann.id)
    return poly_ann


class TestIssue122NodeEditToolSwitch:
    @pytest.mark.parametrize("initial_mode", [ToolMode.NONE, ToolMode.DRAW_LINE])
    def test_node_edit_button_switches_non_select_tool_to_select_and_drags(
        self, qtbot, window, initial_mode
    ):
        """ToolMode.NONE や作図ツール選択中に頂点編集を押すと SELECT へ切替わりドラッグ＆Undo できること"""
        poly_ann = _create_base_polygon(window)
        window.canvas.scene.clearSelection()
        window.on_selection_cleared()

        window.set_tool(initial_mode)
        assert window.canvas.tool_mode == initial_mode

        # 左ナビゲーターから図形を選択した直後は非 SELECT ツールのまま
        QTest.mouseClick(window.navigator.rows[poly_ann.id], Qt.LeftButton)
        qtbot.wait(20)
        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.canvas.tool_mode == initial_mode

        # 「📐 頂点を編集」押下で SELECT へ切替わり頂点ハンドルが表示・ドラッグ＆Undo できること
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.tool_mode == ToolMode.SELECT
        assert window.canvas.dragMode() == QGraphicsView.NoDrag
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert len(window.canvas.vertex_handles) == 4
        assert window.prop_panel.node_edit_btn.isChecked() is True
        assert window.prop_panel.node_edit_btn.text() == "✅ 編集完了"

        orig_p0 = QPointF(poly_ann.points[0])
        _drag_vertex(qtbot, window.canvas, window.canvas.vertex_handles[0], QPointF(30, -25))
        tol = max(2.0, 1.5 / max(window.canvas.transform().m11(), 0.01))
        assert abs(poly_ann.points[0].x() - (orig_p0.x() + 30.0)) < tol
        assert abs(poly_ann.points[0].y() - (orig_p0.y() - 25.0)) < tol
        assert len(window.model.annotations) == 1
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "頂点の編集"

        window.undo()
        qtbot.wait(20)
        assert abs(poly_ann.points[0].x() - orig_p0.x()) < tol
        assert abs(poly_ann.points[0].y() - orig_p0.y()) < tol

        # ボタン再押下で終了し、図形が選択状態に復帰すること
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        poly_item = window.canvas.annotation_items[poly_ann.id]
        assert window.canvas.editing_node_item_id is None
        assert window.prop_panel.node_edit_btn.isChecked() is False
        assert poly_item.isSelected() is True

        # 再開始後にキャンバス空白クリックで頂点編集終了＆選択解除へ遷移すること
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        QTest.mouseClick(
            window.canvas.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            window.canvas.mapFromScene(QPointF(50, 50)),
        )
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id is None
        assert window.prop_panel.node_edit_btn.isChecked() is False
        assert poly_item.isSelected() is False
        assert window.prop_panel.current_item_id is None

    @pytest.mark.parametrize("initial_mode", [ToolMode.NONE, ToolMode.DRAW_LINE])
    def test_on_node_edit_toggled_invalid_target_does_not_switch_tool(
        self, qtbot, window, initial_mode
    ):
        """頂点編集対象外アイテムに対する on_node_edit_toggled(True) でツールが切り替わらないこと"""
        circle_ann = window._add_to_model("circle", [QPointF(120, 120)], text="円")
        circle_ann.radius_px = 30.0
        window.canvas_controller.render_single_annotation(circle_ann)

        arc_ann = window._add_to_model("arc", [QPointF(240, 120)], text="円弧")
        arc_ann.radius_px = 35.0
        arc_ann.drag_angle = 0.0
        arc_ann.arc_span = 45.0
        window.canvas_controller.render_single_annotation(arc_ann)

        marker_ann = window._add_to_model("marker", [QPointF(360, 120)])
        window.canvas_controller.render_single_annotation(marker_ann)

        text_ann = window._add_to_model("text", [QPointF(120, 260)], text="単体テキスト")
        window.canvas_controller.render_single_annotation(text_ann)
        aux_line = QGraphicsLineItem(0, 0, 100, 100)
        window.canvas.scene.addItem(aux_line)
        qtbot.wait(20)

        window.set_tool(initial_mode)
        for invalid_id in (
            circle_ann.id,
            arc_ann.id,
            marker_ann.id,
            text_ann.id,
            "nonexistent",
            None,
            "",
        ):
            assert window.canvas._find_editable_node_target(invalid_id) == (None, [])
            window.on_node_edit_toggled(invalid_id, True)
            qtbot.wait(10)
            assert window.canvas.tool_mode == initial_mode
            assert window.canvas.editing_node_item_id is None
            assert window.canvas.vertex_handles == []
            assert window.prop_panel.node_edit_btn.isChecked() is False

    def test_start_node_editing_noop_preserves_ongoing_node_or_label_edit(self, qtbot, window):
        """他アイテムへの無効な start_node_editing 呼び出しが進行中の頂点編集・ラベル編集を解除しないこと"""
        poly_ann = _create_base_polygon(window)

        circle_ann = window._add_to_model("circle", [QPointF(120, 120)], text="円")
        circle_ann.radius_px = 30.0
        window.canvas_controller.render_single_annotation(circle_ann)

        arc_ann = window._add_to_model("arc", [QPointF(240, 120)], text="円弧")
        arc_ann.radius_px = 35.0
        arc_ann.drag_angle = 0.0
        arc_ann.arc_span = 45.0
        window.canvas_controller.render_single_annotation(arc_ann)

        marker_ann = window._add_to_model("marker", [QPointF(360, 120)])
        window.canvas_controller.render_single_annotation(marker_ann)

        text_ann = window._add_to_model("text", [QPointF(120, 260)], text="単体")
        window.canvas_controller.render_single_annotation(text_ann)
        aux_line = QGraphicsLineItem(0, 0, 100, 100)
        window.canvas.scene.addItem(aux_line)
        qtbot.wait(20)

        node_started = []
        node_ended = []
        label_ended = []
        window.canvas.node_edit_started.connect(lambda iid: node_started.append(iid))
        window.canvas.node_edit_ended.connect(lambda iid: node_ended.append(iid))
        window.canvas.label_edit_ended.connect(lambda iid: label_ended.append(iid))

        invalid_ids = (
            circle_ann.id,
            arc_ann.id,
            marker_ann.id,
            text_ann.id,
            "nonexistent",
            None,
            "",
        )

        # 1. 多角形を頂点編集中に無効対象へ start_node_editing を呼ぶ
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        node_started.clear()
        node_ended.clear()

        for invalid_id in invalid_ids:
            window.canvas.start_node_editing(invalid_id)
            qtbot.wait(10)
            assert window.canvas.editing_node_item_id == poly_ann.id
            assert len(window.canvas.vertex_handles) == 4
            assert window.prop_panel.node_edit_btn.isChecked() is True
            assert node_started == []
            assert node_ended == []

        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)

        # 2. 多角形を計算してラベル位置編集中に無効対象へ start_node_editing を呼ぶ
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        label_item = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        assert label_item is not None
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert label_item.has_border is True
        node_started.clear()
        label_ended.clear()

        for invalid_id in invalid_ids:
            window.canvas.start_node_editing(invalid_id)
            qtbot.wait(10)
            assert window.canvas.editing_label_item_id == poly_ann.id
            assert label_item.has_border is True
            assert window.prop_panel.label_edit_btn.isChecked() is True
            assert node_started == []
            assert label_ended == []

    def test_object_context_menu_node_action_matches_editable_node_availability(
        self, qtbot, window, monkeypatch
    ):
        """右クリックメニュー「📐 頂点を編集」が編集可能頂点を持つ対象のみに表示されること"""
        poly_ann = _create_base_polygon(window)

        polyline_ann = window._add_to_model("polyline", [QPointF(100, 480), QPointF(250, 480)])
        window.canvas_controller.render_single_annotation(polyline_ann)

        cloud_ann = window._add_to_model(
            "cloud",
            [QPointF(300, 420), QPointF(420, 420), QPointF(420, 500), QPointF(300, 500)],
        )
        window.canvas_controller.render_single_annotation(cloud_ann)

        leader_text_ann = window._add_to_model(
            "text", [QPointF(100, 320), QPointF(180, 360)], text="引出付き"
        )
        leader_text_ann.has_leader = True
        window.canvas_controller.render_single_annotation(leader_text_ann)

        circle_ann = window._add_to_model("circle", [QPointF(120, 120)], text="円")
        circle_ann.radius_px = 30.0
        window.canvas_controller.render_single_annotation(circle_ann)

        arc_ann = window._add_to_model("arc", [QPointF(240, 120)], text="円弧")
        arc_ann.radius_px = 35.0
        arc_ann.drag_angle = 0.0
        arc_ann.arc_span = 45.0
        window.canvas_controller.render_single_annotation(arc_ann)

        marker_ann = window._add_to_model("marker", [QPointF(360, 120)])
        window.canvas_controller.render_single_annotation(marker_ann)

        plain_text_ann = window._add_to_model("text", [QPointF(120, 250)], text="単体")
        window.canvas_controller.render_single_annotation(plain_text_ann)
        qtbot.wait(20)

        captured_menus = []

        class FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr("firereview.ui.canvas.view.QMenu", FakeMenu)

        def _menu_texts_for(item_id: str):
            captured_menus.clear()
            window.canvas._show_object_context_menu(QPoint(0, 0), item_id)
            assert len(captured_menus) == 1
            return [act.text() for act in captured_menus[0].actions() if act.text()]

        for editable_id in (poly_ann.id, polyline_ann.id, cloud_ann.id, leader_text_ann.id):
            assert "📐 頂点を編集" in _menu_texts_for(editable_id)

        for non_editable_id in (circle_ann.id, arc_ann.id, marker_ann.id, plain_text_ann.id):
            assert "📐 頂点を編集" not in _menu_texts_for(non_editable_id)

    def test_set_node_edit_active_false_resets_without_current_item_and_non_select_tool_switch_ends_node_edit(
        self, qtbot, window
    ):
        """PropertyPanel.set_node_edit_active(False) の無対象リセットと非SELECT切替時の頂点編集終了を検証"""
        panel = PropertyPanel()
        qtbot.addWidget(panel)

        emitted = []
        panel.node_edit_toggled.connect(lambda iid, checked: emitted.append((iid, checked)))

        panel.set_item_data("item_1", "polygon", "", "#7c4dff")
        panel.set_node_edit_active(True)
        assert panel.node_edit_btn.isChecked() is True
        assert panel.node_edit_btn.text() == "✅ 編集完了"

        # current_item_id が None の状態でチェック済みボタンを set_node_edit_active(False) で戻せること
        panel.current_item_id = None
        assert panel.node_edit_btn.isChecked() is True
        panel.set_node_edit_active(False)
        assert panel.node_edit_btn.isChecked() is False
        assert panel.node_edit_btn.text() == "📐 頂点を編集"

        # current_item_id が None の状態での set_node_edit_active(True) は無視されること
        panel.set_node_edit_active(True)
        assert panel.node_edit_btn.isChecked() is False
        assert panel.node_edit_btn.text() == "📐 頂点を編集"
        assert emitted == []

        poly_ann = _create_base_polygon(window)
        window.set_tool(ToolMode.NONE)
        window.canvas.start_node_editing(poly_ann.id)
        assert window.canvas.editing_node_item_id == poly_ann.id

        window.set_tool(ToolMode.DRAW_LINE)
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id is None
        assert window.canvas.vertex_handles == []
