"""Issue #113: オブジェクトパネル個別編集時の頂点編集・計算・選択同期の回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsItem, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CustomTextItem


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


def _setup_two_shapes(win):
    """ページ上に多角形(poly)と直線(line)を作成し、選択解除状態で返す。"""
    win.set_tool(ToolMode.SELECT)
    win.on_polygon_complete(
        [QPointF(200, 200), QPointF(500, 200), QPointF(500, 400), QPointF(200, 400)]
    )
    win.on_polyline_complete([QPointF(100, 500), QPointF(600, 500)])
    assert len(win.model.annotations) == 2
    poly_ann, line_ann = win.model.annotations[0], win.model.annotations[1]
    win.canvas.scene.clearSelection()
    win.on_selection_cleared()
    return poly_ann, line_ann


def _drag_scene(qtbot, canvas, start_scene: QPointF, delta: QPointF, steps: int = 5):
    v1 = canvas.mapFromScene(start_scene)
    v2 = canvas.mapFromScene(start_scene + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(round(v.x())), int(round(v.y()))))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(40)


def _drag_tolerance(canvas) -> float:
    return max(2.0, 1.5 / max(canvas.transform().m11(), 0.01))


def _find_label_child(shape_item):
    for child in shape_item.childItems():
        if isinstance(child, CustomTextItem) and child.data(3) == "label":
            return child
    return None


class TestIssue113ActiveEditMode:
    def test_edit_toggle_from_unselected_or_other_selected_syncs_panel_and_calculates(
        self, qtbot, window
    ):
        """未選択/別オブジェクト選択状態から個別編集を開始するとプロパティパネルが同期し計算できること"""
        poly_ann, line_ann = _setup_two_shapes(window)

        # 別オブジェクト (line) を選択した状態にしてから poly の ✏️ ボタンを押す
        window.on_object_selected_from_panel(line_ann.id)
        assert window.prop_panel.current_item_id == line_ann.id

        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)

        assert window.canvas.active_edit_mode is True
        assert window.canvas.editing_item_id == poly_ann.id
        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.navigator.selected_id == poly_ann.id
        assert window.prop_panel.calc_btn.isVisible() is True
        assert window.prop_panel.calc_btn.isEnabled() is True
        assert window.prop_panel.node_edit_btn.isEnabled() is True

        # 「📐 計算する」をクリックして面積が計算・反映されること
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.is_calculated is True
        assert poly_ann.text != ""

    def test_entering_active_edit_from_draw_tool_keeps_other_items_locked(self, qtbot, window):
        """DRAW_LINE 等から個別編集を開始してもツール切替後に他アイテムのロックが解除されないこと"""
        poly_ann, line_ann = _setup_two_shapes(window)
        window.set_tool(ToolMode.DRAW_LINE)
        assert window.canvas.tool_mode == ToolMode.DRAW_LINE

        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)

        assert window.canvas.tool_mode == ToolMode.SELECT
        assert window.canvas.active_edit_mode is True
        assert window.canvas.editing_item_id == poly_ann.id

        poly_item = window.canvas.annotation_items[poly_ann.id]
        line_item = window.canvas.annotation_items[line_ann.id]
        assert poly_item.opacity() == 1.0
        assert bool(poly_item.flags() & QGraphicsItem.ItemIsSelectable) is True
        assert bool(poly_item.flags() & QGraphicsItem.ItemIsMovable) is True

        assert line_item.opacity() == 0.25
        assert bool(line_item.flags() & QGraphicsItem.ItemIsSelectable) is False
        assert bool(line_item.flags() & QGraphicsItem.ItemIsMovable) is False

    def test_node_editing_drag_recalc_outside_click_and_escape_in_active_edit_mode(
        self, qtbot, window
    ):
        """個別編集モード中の頂点編集（ドラッグ・再計算・外側クリック終了・Esc終了）が機能すること"""
        poly_ann, line_ann = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        initial_text = poly_ann.text

        # プロパティパネルの「📐 頂点を編集」ボタンが有効で、押下で頂点編集を開始できること
        assert window.prop_panel.node_edit_btn.isEnabled() is True
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(30)

        assert window.canvas.editing_node_item_id == poly_ann.id
        assert len(window.canvas.vertex_handles) == 4
        assert window.prop_panel.node_edit_btn.isChecked() is True

        # 頂点ハンドル[2]を実マウスでドラッグ -> 座標・モデル・計算値が更新され Undo に積まれること
        orig_pt = QPointF(poly_ann.points[2])
        handle = window.canvas.vertex_handles[2]
        _drag_scene(qtbot, window.canvas, handle.scenePos(), QPointF(100, 50))

        tol = _drag_tolerance(window.canvas)
        assert abs(poly_ann.points[2].x() - (orig_pt.x() + 100)) < tol
        assert abs(poly_ann.points[2].y() - (orig_pt.y() + 50)) < tol
        assert poly_ann.text != initial_text
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "頂点の編集"
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert window.prop_panel.node_edit_btn.isChecked() is True

        # 対象外をクリック -> 頂点編集のみ終了し、個別編集モード・他オブジェクトロックは維持されること
        outside = window.canvas.mapFromScene(QPointF(50, 50))
        QTest.mouseClick(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, outside)
        qtbot.wait(30)

        assert window.canvas.editing_node_item_id is None
        assert window.canvas.vertex_handles == []
        assert window.prop_panel.node_edit_btn.isChecked() is False
        assert window.canvas.active_edit_mode is True
        assert window.canvas.editing_item_id == poly_ann.id
        assert window.canvas.annotation_items[poly_ann.id].isSelected() is True
        line_item = window.canvas.annotation_items[line_ann.id]
        assert line_item.opacity() == 0.25
        assert bool(line_item.flags() & QGraphicsItem.ItemIsSelectable) is False

        # 再度頂点編集を開始して Esc キー -> 頂点編集のみ終了すること
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id is None
        assert window.canvas.active_edit_mode is True
        assert window.prop_panel.node_edit_btn.isChecked() is False

    def test_node_editing_right_click_context_menus_in_active_edit_mode(
        self, qtbot, window, monkeypatch
    ):
        """個別編集モード＋頂点編集中の右クリックで頂点・辺・終了メニューが正しく呼び出されること"""
        poly_ann, _ = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(30)

        calls = []
        monkeypatch.setattr(
            window.canvas,
            "_show_vertex_context_menu",
            lambda _gpos, handle: calls.append(("vertex", handle.index)),
        )
        monkeypatch.setattr(
            window.canvas,
            "_show_edge_context_menu",
            lambda _gpos, _item, idx, _proj: calls.append(("edge", idx)),
        )
        monkeypatch.setattr(
            window.canvas,
            "_show_edit_exit_context_menu",
            lambda _gpos: calls.append(("exit", None)),
        )

        # 1. 頂点ハンドル上を右クリック
        h_pos = window.canvas.mapFromScene(window.canvas.vertex_handles[0].scenePos())
        QTest.mouseClick(window.canvas.viewport(), Qt.RightButton, Qt.NoModifier, h_pos)
        qtbot.wait(20)
        assert calls[-1] == ("vertex", 0)

        # 2. 上辺の中点付近を右クリック
        edge_mid = QPointF(350, 200)
        e_pos = window.canvas.mapFromScene(edge_mid)
        QTest.mouseClick(window.canvas.viewport(), Qt.RightButton, Qt.NoModifier, e_pos)
        qtbot.wait(20)
        assert calls[-1] == ("edge", 0)

        # 3. 対象外を右クリック
        out_pos = window.canvas.mapFromScene(QPointF(50, 50))
        QTest.mouseClick(window.canvas.viewport(), Qt.RightButton, Qt.NoModifier, out_pos)
        qtbot.wait(20)
        assert calls[-1] == ("exit", None)

    def test_label_editing_drag_and_outside_click_preserves_lock_in_active_edit_mode(
        self, qtbot, window
    ):
        """個別編集モード中のラベル位置編集（ドラッグ移動・外側クリック終了）で他アイテムのロックが保たれること"""
        poly_ann, line_ann = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)

        poly_item = window.canvas.annotation_items[poly_ann.id]
        label_item = _find_label_child(poly_item)
        assert label_item is not None

        window.canvas.start_label_editing(poly_ann.id)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id

        # ラベル中央を実マウスドラッグ
        label_center = label_item.mapToScene(label_item.boundingRect().center())
        _drag_scene(qtbot, window.canvas, label_center, QPointF(40, -25))
        tol = _drag_tolerance(window.canvas)
        assert abs(poly_ann.label_offset[0] - 40.0) < tol
        assert abs(poly_ann.label_offset[1] - (-25.0)) < tol

        # 外側クリックでラベル編集終了 -> 他アイテムは依然ロックされたまま
        outside = window.canvas.mapFromScene(QPointF(50, 50))
        QTest.mouseClick(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, outside)
        qtbot.wait(20)

        assert window.canvas.editing_label_item_id is None
        assert window.canvas.active_edit_mode is True
        assert window.canvas.annotation_items[poly_ann.id].isSelected() is True
        line_item = window.canvas.annotation_items[line_ann.id]
        assert bool(line_item.flags() & QGraphicsItem.ItemIsSelectable) is False
        assert bool(line_item.flags() & QGraphicsItem.ItemIsMovable) is False

    def test_exit_and_switch_active_edit_mode_cleans_up_node_and_label_editing(
        self, qtbot, window
    ):
        """個別編集終了および対象切替時に頂点ハンドル・ラベル編集状態がクリーンアップされること"""
        poly_ann, line_ann = _setup_two_shapes(window)

        # 1. poly を個別編集＋頂点編集中に個別編集を終了
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert len(window.canvas.vertex_handles) == 4

        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.active_edit_mode is False
        assert window.canvas.editing_item_id is None
        assert window.canvas.editing_node_item_id is None
        assert window.canvas.vertex_handles == []
        assert window.prop_panel.current_item_id is None
        for item in window.canvas.annotation_items.values():
            assert item.opacity() == 1.0
            assert bool(item.flags() & QGraphicsItem.ItemIsSelectable) is True
            assert bool(item.flags() & QGraphicsItem.ItemIsMovable) is True

        # 2. poly を個別編集＋ラベル編集中に個別編集を終了
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.calc_btn.click()
        window.canvas.start_label_editing(poly_ann.id)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id

        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.active_edit_mode is False
        assert window.canvas.editing_label_item_id is None

        # 3. poly を個別編集＋頂点編集中に直接 line へ切替
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id

        window.navigator.rows[line_ann.id].edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.active_edit_mode is True
        assert window.canvas.editing_item_id == line_ann.id
        assert window.canvas.editing_node_item_id is None
        assert window.canvas.vertex_handles == []
        assert window.prop_panel.current_item_id == line_ann.id
        poly_item = window.canvas.annotation_items[poly_ann.id]
        line_item = window.canvas.annotation_items[line_ann.id]
        assert poly_item.opacity() == 0.25
        assert bool(poly_item.flags() & QGraphicsItem.ItemIsSelectable) is False
        assert line_item.opacity() == 1.0
        assert bool(line_item.flags() & QGraphicsItem.ItemIsSelectable) is True

    def test_starting_node_edit_during_label_edit_is_mutually_exclusive(self, qtbot, window):
        """レビュー #1: ラベル編集中に頂点編集を開始するとラベル編集が解除され即座に頂点ドラッグできること"""
        poly_ann, _ = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)

        poly_item = window.canvas.annotation_items[poly_ann.id]
        label_item = _find_label_child(poly_item)
        assert label_item is not None

        window.canvas.start_label_editing(poly_ann.id)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert label_item.has_border is True

        # ラベル編集中に「📐 頂点を編集」ボタンを押下
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(30)

        assert window.canvas.editing_label_item_id is None
        assert label_item.has_border is False
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert len(window.canvas.vertex_handles) == 4

        # 初回ドラッグから頂点が即座に移動できること（ラベル外側クリックに奪われない）
        orig_pt = QPointF(poly_ann.points[2])
        handle = window.canvas.vertex_handles[2]
        _drag_scene(qtbot, window.canvas, handle.scenePos(), QPointF(30, 20))
        tol = _drag_tolerance(window.canvas)
        assert abs(poly_ann.points[2].x() - (orig_pt.x() + 30)) < tol
        assert abs(poly_ann.points[2].y() - (orig_pt.y() + 20)) < tol

    def test_navigator_other_row_click_is_blocked_and_same_row_keeps_node_edit_btn(
        self, qtbot, window
    ):
        """レビュー #2: 個別編集中に他行クリックが抑止され、自対象行クリック時は頂点編集ボタン状態が保たれること"""
        poly_ann, line_ann = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)

        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.prop_panel.node_edit_btn.isChecked() is True

        # 他オブジェクト行本体をクリックしても選択・プロパティパネルが切り替わらないこと
        QTest.mouseClick(window.navigator.rows[line_ann.id], Qt.LeftButton)
        qtbot.wait(20)
        assert window.canvas.active_edit_mode is True
        assert window.canvas.editing_item_id == poly_ann.id
        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.navigator.selected_id == poly_ann.id
        assert window.canvas.annotation_items[poly_ann.id].isSelected() is True
        assert window.canvas.annotation_items[line_ann.id].isSelected() is False

        # 自対象行をクリックして on_item_selected が走っても node_edit_btn のチェック状態が維持されること
        QTest.mouseClick(window.navigator.rows[poly_ann.id], Qt.LeftButton)
        qtbot.wait(20)
        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert window.prop_panel.node_edit_btn.isChecked() is True

    def test_label_inplace_text_editing_inside_active_edit_mode_does_not_drag(
        self, qtbot, window
    ):
        """レビュー #3: 個別編集＋ラベル編集中のインプレース文字編集時にクリックがドラッグに奪われないこと"""
        poly_ann, _ = _setup_two_shapes(window)
        window.navigator.rows[poly_ann.id].edit_btn.click()
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)

        poly_item = window.canvas.annotation_items[poly_ann.id]
        label_item = _find_label_child(poly_item)
        assert label_item is not None

        window.canvas.start_label_editing(poly_ann.id)
        qtbot.wait(20)

        # ラベルをダブルクリックしてインプレース編集を開始
        label_center = label_item.mapToScene(label_item.boundingRect().center())
        QTest.mouseDClick(
            window.canvas.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            window.canvas.mapFromScene(label_center),
        )
        qtbot.wait(20)
        assert bool(label_item.textInteractionFlags() & Qt.TextEditorInteraction) is True
        assert window.canvas.get_active_text_editor_item() is label_item

        # インプレース編集状態でラベル上をドラッグしても label_offset が動かず文字編集フォーカスが維持されること
        orig_offset = list(poly_ann.label_offset)
        v1 = window.canvas.mapFromScene(label_center)
        v2 = window.canvas.mapFromScene(label_center + QPointF(30, 15))
        QTest.mousePress(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
        assert window.canvas.tools[ToolMode.SELECT]._dragging_items is False
        QTest.mouseMove(window.canvas.viewport(), QPoint(int(round(v2.x())), int(round(v2.y()))))
        QTest.mouseRelease(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
        qtbot.wait(30)
        assert poly_ann.label_offset == orig_offset
        assert window.canvas.tools[ToolMode.SELECT]._dragging_items is False
        assert bool(label_item.textInteractionFlags() & Qt.TextEditorInteraction) is True
        assert window.canvas.get_active_text_editor_item() is label_item

        # Esc 1回目はインプレース編集をキャンセル、ラベル編集状態は終了せず残る
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert bool(label_item.textInteractionFlags() & Qt.TextEditorInteraction) is False
        assert window.canvas.editing_label_item_id == poly_ann.id

    def test_start_node_editing_ignores_text_without_leader(self, qtbot, window):
        """レビュー #4: 引き出し線なしテキストでは start_node_editing に入らず node_edit_started も発火しないこと"""
        text_ann = window._add_to_model("text", [QPointF(150, 150)], text="メモ")
        window.canvas_controller.render_single_annotation(text_ann)
        qtbot.wait(20)

        started_ids = []
        window.canvas.node_edit_started.connect(lambda iid: started_ids.append(iid))

        window.navigator.rows[text_ann.id].edit_btn.click()
        qtbot.wait(20)
        assert window.prop_panel.node_edit_container.isVisible() is False

        window.canvas.start_node_editing(text_ann.id)
        qtbot.wait(20)

        text_item = window.canvas.annotation_items[text_ann.id]
        assert window.canvas.editing_node_item_id is None
        assert window.canvas.vertex_handles == []
        assert started_ids == []
        assert bool(text_item.flags() & QGraphicsItem.ItemIsMovable) is True

    def test_passthrough_drag_context_menu_node_sync_space_pan_and_key_guards(
        self, qtbot, window, monkeypatch
    ):
        """レビュー #5: 貫通ドラッグ/右クリックメニュー・右クリック頂点編集同期・Spaceパン・Esc/キー切替抑止"""
        poly_ann, _ = _setup_two_shapes(window)
        # 上に重なる多角形を追加（描画順的に前面）
        window.on_polygon_complete(
            [QPointF(250, 220), QPointF(450, 220), QPointF(450, 380), QPointF(250, 380)]
        )
        overlap_ann = window.model.annotations[2]
        window.canvas.scene.clearSelection()
        window.on_selection_cleared()

        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)

        # 1. 重なっている別図形の下にある poly を貫通ドラッグできること
        orig_p0 = QPointF(poly_ann.points[0])
        orig_overlap_p0 = QPointF(overlap_ann.points[0])
        _drag_scene(qtbot, window.canvas, QPointF(350, 300), QPointF(40, 25))
        tol = _drag_tolerance(window.canvas)
        assert abs(poly_ann.points[0].x() - (orig_p0.x() + 40)) < tol
        assert abs(poly_ann.points[0].y() - (orig_p0.y() + 25)) < tol
        assert overlap_ann.points[0] == orig_overlap_p0
        assert window.canvas.scene.mouseGrabberItem() is None

        # 2. 重なっている位置で右クリック -> poly 向けのコンテキストメニューが貫通起動すること
        menu_calls = []
        monkeypatch.setattr(
            window.canvas,
            "_show_object_context_menu",
            lambda _gpos, iid: menu_calls.append(iid),
        )
        hit_pos = window.canvas.mapFromScene(QPointF(350, 300))
        QTest.mouseClick(window.canvas.viewport(), Qt.RightButton, Qt.NoModifier, hit_pos)
        qtbot.wait(20)
        assert menu_calls == [poly_ann.id]

        # 3. 右クリック経路等で start_node_editing を呼んだときも node_edit_started によりボタンが同期すること
        assert window.prop_panel.node_edit_btn.isChecked() is False
        window.canvas.start_node_editing(poly_ann.id)
        qtbot.wait(20)
        assert window.prop_panel.node_edit_btn.isChecked() is True
        window.canvas.end_node_editing()
        qtbot.wait(20)
        assert window.prop_panel.node_edit_btn.isChecked() is False

        # 4. 通常時の Esc で個別編集対象の選択・プロパティパネルが解除されないこと
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert window.canvas.annotation_items[poly_ann.id].isSelected() is True
        assert window.prop_panel.current_item_id == poly_ann.id

        # 5. シングルキー（L 等）でツールが SELECT から切り替わらないこと
        QTest.keyClick(window.canvas, Qt.Key_L)
        qtbot.wait(20)
        assert window.canvas.tool_mode == ToolMode.SELECT
        QTest.keyClick(window, Qt.Key_L)
        qtbot.wait(20)
        assert window.canvas.tool_mode == ToolMode.SELECT

        # 6. 個別編集モード中も Space 押下中の一時パンが動作すること
        window.canvas.zoom_in()
        window.canvas.zoom_in()
        window.canvas.zoom_in()
        qtbot.wait(20)
        hbar = window.canvas.horizontalScrollBar()
        vbar = window.canvas.verticalScrollBar()
        hbar.setValue((hbar.minimum() + hbar.maximum()) // 2)
        vbar.setValue((vbar.minimum() + vbar.maximum()) // 2)
        before_h, before_v = hbar.value(), vbar.value()

        QTest.keyPress(window.canvas, Qt.Key_Space)
        assert getattr(window.canvas, "_space_held", False) is True
        p1 = QPoint(150, 150)
        p2 = QPoint(100, 110)
        QTest.mousePress(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, p1)
        assert getattr(window.canvas, "_space_pan_active", False) is True
        QTest.mouseMove(window.canvas.viewport(), p2)
        QTest.mouseRelease(window.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, p2)
        QTest.keyRelease(window.canvas, Qt.Key_Space)
        qtbot.wait(20)

        assert hbar.value() != before_h or vbar.value() != before_v
        assert getattr(window.canvas, "_space_pan_active", False) is False
        assert getattr(window.canvas, "_space_held", False) is False

