"""Issue #114: プロパティパネルの項目順序見直しと「ラベル位置を編集」ボタンの回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsItem, QGraphicsView, QMenu, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CloudItem, CustomTextItem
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


def _drag_scene(qtbot, canvas, start_scene: QPointF, delta: QPointF, steps: int = 5):
    v1 = canvas.mapFromScene(start_scene)
    v2 = canvas.mapFromScene(start_scene + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(round(v.x())), int(round(v.y()))))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(40)


def _create_poly_and_other(win):
    win.set_tool(ToolMode.SELECT)
    win.on_polygon_complete(
        [QPointF(200, 200), QPointF(500, 200), QPointF(500, 400), QPointF(200, 400)]
    )
    win.on_polyline_complete([QPointF(100, 500), QPointF(600, 500)])
    poly_ann, line_ann = win.model.annotations[0], win.model.annotations[1]
    win.on_object_selected_from_panel(poly_ann.id)
    return poly_ann, line_ann


class TestIssue114PropertyPanelOrderAndLabelEdit:
    def test_section_layout_order_and_label_edit_button_placement(self, qtbot):
        """セクション順が 線の設定→ノード編集→円弧の設定→計測値→タイポグラフィ であり、ラベル位置編集ボタンがテキスト入力直下にあること"""
        panel = PropertyPanel()
        qtbot.addWidget(panel)

        idx_line = panel.main_layout.indexOf(panel.line_container)
        idx_node = panel.main_layout.indexOf(panel.node_edit_container)
        idx_arc = panel.main_layout.indexOf(panel.arc_container)
        idx_calc = panel.main_layout.indexOf(panel.calc_container)
        idx_text = panel.main_layout.indexOf(panel.text_container)
        assert idx_line < idx_node < idx_arc < idx_calc < idx_text

        text_layout = panel.text_container.layout()
        assert text_layout.indexOf(panel.text_edit) < text_layout.indexOf(panel.label_edit_btn)

    @pytest.mark.parametrize("item_type", ["line", "polyline", "polygon", "circle", "arc"])
    def test_label_edit_button_visibility_for_label_editable_shapes(self, qtbot, item_type):
        """line/polyline/polygon/circle/arc では非空ラベル時のみ表示され、空文字・空白のみでは非表示になること"""
        panel = PropertyPanel()
        qtbot.addWidget(panel)

        panel.set_item_data("id_1", item_type, "10.0m", "#7c4dff")
        assert panel.label_edit_btn.isHidden() is False

        panel.set_item_data("id_1", item_type, "", "#7c4dff")
        assert panel.label_edit_btn.isHidden() is True

        panel.set_item_data("id_1", item_type, "   \n  ", "#7c4dff")
        assert panel.label_edit_btn.isHidden() is True

    @pytest.mark.parametrize(
        ("item_type", "text", "extra"),
        [
            ("cloud", "雲注記", {}),
            ("text", "テキスト単体", {"has_border": True, "has_leader": True}),
            ("marker", "マーカー", {}),
        ],
    )
    def test_label_edit_button_hidden_for_non_label_types(self, qtbot, item_type, text, extra):
        """cloud・text単体・marker 等ではテキスト有無にかかわらず非表示であること"""
        panel = PropertyPanel()
        qtbot.addWidget(panel)

        panel.set_item_data("id_x", item_type, text, "#ff0000", **extra)
        assert panel.label_edit_btn.isHidden() is True

        panel.set_multi_selection(["id_1", "id_2"])
        assert panel.label_edit_btn.isHidden() is True

        panel.clear_panel()
        assert panel.label_edit_btn.isHidden() is True

    def test_dynamic_visibility_on_calculate_text_edit_and_undo_redo(self, qtbot, window):
        """計算実行・テキスト入力/クリア・Undo/Redo に応じてラベル位置編集ボタンと編集モードが同期すること"""
        poly_ann, _ = _create_poly_and_other(window)

        # 未計算（ラベル空）の多角形では非表示
        assert poly_ann.text == ""
        assert window.prop_panel.label_edit_btn.isHidden() is True

        # 「📐 計算する」押下でラベル生成と同時に即座に表示されること
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        assert poly_ann.text != ""
        assert window.prop_panel.text_container.isHidden() is False
        assert window.prop_panel.label_edit_btn.isHidden() is False

        # ラベル編集中にテキストを空へクリアすると自動で編集終了しボタンも非表示になること
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is True

        window.prop_panel.text_edit.setPlainText("")
        qtbot.wait(20)
        assert poly_ann.text == ""
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isHidden() is True
        assert window.prop_panel.label_edit_btn.isChecked() is False

        # テキストを再入力するとボタンが再表示されること
        window.prop_panel.text_edit.setPlainText("区画A")
        qtbot.wait(20)
        assert poly_ann.text == "区画A"
        assert window.prop_panel.label_edit_btn.isHidden() is False

        # Undo で計算前（空文字）へ戻ると非表示、Redo で再表示されること
        # （text の連続変更コマンドは QUndoStack で1件にマージされるため2回 Undo で空文字へ戻る）
        window.undo()
        qtbot.wait(20)
        assert poly_ann.text == "6.00 m²"
        assert window.prop_panel.label_edit_btn.isHidden() is False

        window.undo()
        qtbot.wait(20)
        assert poly_ann.text == ""
        assert window.prop_panel.label_edit_btn.isHidden() is True

        window.redo()
        qtbot.wait(20)
        assert poly_ann.text == "6.00 m²"
        assert window.prop_panel.label_edit_btn.isHidden() is False

        window.redo()
        qtbot.wait(20)
        assert poly_ann.text == "区画A"
        assert window.prop_panel.label_edit_btn.isHidden() is False

    def test_label_edit_toggle_drag_and_canvas_exit_sync(self, qtbot, window):
        """トグルON/OFF・実マウスドラッグ・キャンバス側の全終了経路（外側クリック/Esc/ツール切替/他選択/右クリック開始）でボタンが同期すること"""
        poly_ann, line_ann = _create_poly_and_other(window)
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)

        poly_item = window.canvas.annotation_items[poly_ann.id]
        label_item = _find_label_child(poly_item)
        assert label_item is not None

        # 1. プロパティパネルからON -> 実ドラッグで移動 -> パネルからOFFで図形選択に復帰
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is True
        assert window.prop_panel.label_edit_btn.text() == "✅ 編集完了"

        center = label_item.mapToScene(label_item.boundingRect().center())
        _drag_scene(qtbot, window.canvas, center, QPointF(45, -30))
        tol = max(2.0, 1.5 / max(window.canvas.transform().m11(), 0.01))
        assert abs(poly_ann.label_offset[0] - 45.0) < tol
        assert abs(poly_ann.label_offset[1] - (-30.0)) < tol

        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False
        assert window.prop_panel.label_edit_btn.text() == "🏷️ ラベル位置を編集"
        assert poly_item.isSelected() is True
        assert window.prop_panel.current_item_id == poly_ann.id

        # 2. 外側クリックで終了同期
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        QTest.mouseClick(
            window.canvas.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            window.canvas.mapFromScene(QPointF(50, 50)),
        )
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False
        assert window.prop_panel.label_edit_btn.text() == "🏷️ ラベル位置を編集"

        # 3. Esc キーで終了同期
        window.on_object_selected_from_panel(poly_ann.id)
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False
        assert poly_item.isSelected() is True
        assert window.prop_panel.current_item_id == poly_ann.id

        # 4. ツール切替で終了同期
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        window.set_tool(ToolMode.DRAW_LINE)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False

        # 5. 別オブジェクト選択で終了同期 & 右クリックメニュー経路（start_label_editing）でON同期
        window.set_tool(ToolMode.SELECT)
        window.on_object_selected_from_panel(poly_ann.id)
        window.canvas.start_label_editing(poly_ann.id)
        qtbot.wait(20)
        assert window.prop_panel.label_edit_btn.isChecked() is True
        assert window.prop_panel.label_edit_btn.text() == "✅ 編集完了"

        window.on_object_selected_from_panel(line_ann.id)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.current_item_id == line_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is False

    def test_mutual_exclusion_with_node_edit_in_normal_and_active_edit_mode(self, qtbot, window):
        """ノード編集とラベル位置編集の排他切り替えが通常モード・個別編集モードの両方で同期すること"""
        poly_ann, line_ann = _create_poly_and_other(window)
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)

        # 通常モード: ノード編集 ON -> ラベル位置編集クリック -> ノード編集解除
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert window.prop_panel.node_edit_btn.isChecked() is True

        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id is None
        assert window.prop_panel.node_edit_btn.isChecked() is False
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is True

        # ラベル位置編集 ON -> ノード編集クリック -> ラベル位置編集解除
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert window.prop_panel.node_edit_btn.isChecked() is True
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)

        # 個別編集モード (✏️) 中もボタンからの開始・ドラッグ・排他・終了が機能し他アイテムのロックが保たれること
        window.navigator.rows[poly_ann.id].edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.active_edit_mode is True
        assert window.prop_panel.label_edit_btn.isHidden() is False

        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is True

        label_item = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        center = label_item.mapToScene(label_item.boundingRect().center())
        _drag_scene(qtbot, window.canvas, center, QPointF(20, 15))
        tol = max(2.0, 1.5 / max(window.canvas.transform().m11(), 0.01))
        assert abs(poly_ann.label_offset[0] - 20.0) < tol
        assert abs(poly_ann.label_offset[1] - 15.0) < tol

        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
        assert window.prop_panel.label_edit_btn.isChecked() is False
        assert window.canvas.active_edit_mode is True
        line_item = window.canvas.annotation_items[line_ann.id]
        assert bool(line_item.flags() & QGraphicsItem.ItemIsSelectable) is False

    def test_start_label_editing_ignores_items_without_valid_label(self, qtbot, window):
        """レビュー #3: ラベルを持たない図形や描画済みcloud/textに対するstart_label_editingが無視され状態を壊さないこと"""
        poly_ann, _ = _create_poly_and_other(window)
        cloud_ann = window._add_to_model(
            "cloud",
            [QPointF(50, 50), QPointF(150, 50), QPointF(150, 120), QPointF(50, 120)],
            text="注記",
        )
        window.canvas_controller.render_single_annotation(cloud_ann)
        text_ann = window._add_to_model("text", [QPointF(50, 200)], text="単体")
        window.canvas_controller.render_single_annotation(text_ann)
        qtbot.wait(20)

        assert cloud_ann.id in window.canvas.annotation_items
        assert isinstance(window.canvas.annotation_items[cloud_ann.id], CloudItem)

        started = []
        window.canvas.label_edit_started.connect(lambda iid: started.append(iid))

        for target_id in (poly_ann.id, cloud_ann.id, text_ann.id):
            window.canvas.start_label_editing(target_id)
            qtbot.wait(10)
            assert window.canvas.editing_label_item_id is None
            assert started == []
            assert bool(
                window.canvas.annotation_items[poly_ann.id].flags() & QGraphicsItem.ItemIsSelectable
            ) is True

    @pytest.mark.parametrize("initial_mode", [ToolMode.NONE, ToolMode.DRAW_LINE])
    def test_label_edit_button_switches_non_select_tool_to_select_and_drags(
        self, qtbot, window, initial_mode
    ):
        """レビュー #1: ToolMode.NONE や作図ツール選択中にラベル位置編集を押すとSELECTへ切替わりドラッグ＆Undoできること"""
        poly_ann, _ = _create_poly_and_other(window)
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        window.canvas.scene.clearSelection()
        window.on_selection_cleared()

        window.set_tool(initial_mode)
        assert window.canvas.tool_mode == initial_mode

        # ナビゲーターから図形を選択した直後は非SELECTツールのまま
        QTest.mouseClick(window.navigator.rows[poly_ann.id], Qt.LeftButton)
        qtbot.wait(20)
        assert window.prop_panel.current_item_id == poly_ann.id
        assert window.canvas.tool_mode == initial_mode

        # 「🏷️ ラベル位置を編集」押下で SELECT へ切替わりドラッグ＆Undo できること
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.tool_mode == ToolMode.SELECT
        assert window.canvas.dragMode() == QGraphicsView.NoDrag
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert window.prop_panel.label_edit_btn.isChecked() is True

        label_item = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        center = label_item.mapToScene(label_item.boundingRect().center())
        _drag_scene(qtbot, window.canvas, center, QPointF(30, -20))

        tol = max(2.0, 1.5 / max(window.canvas.transform().m11(), 0.01))
        assert abs(poly_ann.label_offset[0] - 30.0) < tol
        assert abs(poly_ann.label_offset[1] - (-20.0)) < tol
        assert len(window.model.annotations) == 2
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "ラベル位置の移動"

    def test_start_label_editing_noop_preserves_ongoing_node_or_label_edit(self, qtbot, window):
        """レビュー #2: 他アイテムへの無効なstart_label_editing呼び出しが進行中の頂点編集・ラベル編集を解除しないこと"""
        poly_ann, line_ann = _create_poly_and_other(window)
        cloud_ann = window._add_to_model(
            "cloud",
            [QPointF(50, 50), QPointF(150, 50), QPointF(150, 120), QPointF(50, 120)],
            text="注記",
        )
        window.canvas_controller.render_single_annotation(cloud_ann)
        text_ann = window._add_to_model("text", [QPointF(50, 200)], text="単体")
        window.canvas_controller.render_single_annotation(text_ann)
        qtbot.wait(20)

        # 1. poly を頂点編集中にラベルなし対象へ start_label_editing を呼ぶ
        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)
        assert window.canvas.editing_node_item_id == poly_ann.id
        assert len(window.canvas.vertex_handles) == 4

        for invalid_id in (line_ann.id, cloud_ann.id, text_ann.id):
            window.canvas.start_label_editing(invalid_id)
            qtbot.wait(10)
            assert window.canvas.editing_node_item_id == poly_ann.id
            assert len(window.canvas.vertex_handles) == 4
            assert window.prop_panel.node_edit_btn.isChecked() is True
            assert window.canvas.editing_label_item_id is None

        window.prop_panel.node_edit_btn.click()
        qtbot.wait(20)

        # 2. poly をラベル編集中にラベルなし対象へ start_label_editing を呼ぶ
        window.prop_panel.calc_btn.click()
        qtbot.wait(20)
        window.prop_panel.label_edit_btn.click()
        qtbot.wait(20)
        label_item = _find_label_child(window.canvas.annotation_items[poly_ann.id])
        assert window.canvas.editing_label_item_id == poly_ann.id
        assert label_item.has_border is True

        for invalid_id in (line_ann.id, cloud_ann.id, text_ann.id):
            window.canvas.start_label_editing(invalid_id)
            qtbot.wait(10)
            assert window.canvas.editing_label_item_id == poly_ann.id
            assert window.prop_panel.label_edit_btn.isChecked() is True
            assert label_item.has_border is True

    def test_object_context_menu_label_action_matches_valid_label_availability(
        self, qtbot, window, monkeypatch
    ):
        """レビュー #4: 右クリックメニュー「🏷️ ラベル位置を調整」が有効な非空ラベルを持つ対象のみに表示されること"""
        poly_ann, line_ann = _create_poly_and_other(window)
        cloud_ann = window._add_to_model(
            "cloud",
            [QPointF(50, 50), QPointF(150, 50), QPointF(150, 120), QPointF(50, 120)],
            text="注記",
        )
        window.canvas_controller.render_single_annotation(cloud_ann)
        text_ann = window._add_to_model("text", [QPointF(50, 200)], text="単体")
        window.canvas_controller.render_single_annotation(text_ann)
        marker_ann = window._add_to_model("marker", [QPointF(300, 100)])
        window.canvas_controller.render_single_annotation(marker_ann)
        window.prop_panel.calc_btn.click()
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

        # 計算済み図形には表示される
        assert "🏷️ ラベル位置を調整" in _menu_texts_for(poly_ann.id)

        # 未計算図形・描画済みcloud・text単体・markerには表示されない
        for item_id in (line_ann.id, cloud_ann.id, text_ann.id, marker_ann.id):
            assert "🏷️ ラベル位置を調整" not in _menu_texts_for(item_id)

        # 計算済み図形でもラベル文字を空にクリアした後は表示されない
        window.prop_panel.text_edit.setPlainText("")
        qtbot.wait(20)
        assert "🏷️ ラベル位置を調整" not in _menu_texts_for(poly_ann.id)

