import pytest
from PySide6.QtCore import QPointF, Qt, QMimeData
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from firereview.controllers.canvas_controller import CanvasController
from firereview.controllers.tool_controller import ToolController
from firereview.models import Annotation, DrawingModel
from firereview.services.document_manager import DocumentManager
from firereview.services.measurement_service import MeasurementService
from firereview.services.pdf_handler import PDFHandler
from firereview.ui.canvas.view import PDFCanvas
from firereview.ui.panels.navigator_panel import (
    MarkerGroupRow,
    MarkerItemRow,
    NavigatorPanel,
    SHAPE_DRAG_MIME,
)
from firereview.ui.panels.property_panel import PropertyPanel
from firereview.ui.components import MainToolBar, ToolOptionsBar


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _make_ann(ann_id: str, ann_type: str, page_num: int = 0, color: str = "#ff1744",
              marker_style: str = "square", text: str = ""):
    ann = Annotation(ann_type)
    ann.id = ann_id
    ann.page_num = page_num
    ann.color = color
    ann.text = text
    if ann_type == "marker":
        ann.marker_style = marker_style
        ann.points = [QPointF(10, 10)]
    elif ann_type == "legend":
        ann.points = [QPointF(20, 20)]
    elif ann_type == "text":
        ann.points = [QPointF(30, 30)]
    elif ann_type == "circle":
        ann.points = [QPointF(50, 50)]
        ann.radius_px = 25.0
    elif ann_type == "arc":
        ann.points = [QPointF(50, 50)]
        ann.radius_px = 25.0
    elif ann_type == "line":
        ann.points = [QPointF(0, 0), QPointF(100, 0)]
    else:
        ann.points = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 100), QPointF(0, 100)]
    return ann


def _make_controller(qapp):
    toolbar = MainToolBar()
    options_bar = ToolOptionsBar()
    canvas = PDFCanvas()
    prop_panel = PropertyPanel()
    navigator = NavigatorPanel()
    doc_mgr = DocumentManager(PDFHandler())
    doc_mgr.model = DrawingModel()
    meas = MeasurementService()
    tool_ctrl = ToolController(canvas=canvas, options_bar=options_bar, toolbar=toolbar)
    ctrl = CanvasController(
        canvas=canvas,
        document_manager=doc_mgr,
        measurement_service=meas,
        tool_controller=tool_ctrl,
        prop_panel=prop_panel,
        navigator=navigator,
        get_current_page_fn=lambda: 0,
        get_current_scale_factor_fn=lambda: 1.0,
        is_current_page_calibrated_fn=lambda: False,
        set_tool_fn=lambda mode: None,
    )
    return ctrl, canvas, navigator, doc_mgr


def _shape_order_in_nav(navigator: NavigatorPanel):
    layout = navigator.obj_layout
    return [
        layout.itemAt(i).widget().annotation_id
        for i in range(layout.count())
        if layout.itemAt(i).widget() is not None
    ]


class TestNavigatorTabsAndFiltering:
    def test_tab_labels_and_switching(self, qapp):
        nav = NavigatorPanel()
        assert nav.page_tab_btn.text() == "ページ"
        assert nav.shape_tab_btn.text() == "図形"
        assert nav.marker_tab_btn.text() == "マーカー"

        assert nav.stacked_widget.currentIndex() == 0
        assert nav.page_tab_btn.isChecked()

        nav.show_shape_tab()
        assert nav.stacked_widget.currentIndex() == 1
        assert nav.shape_tab_btn.isChecked()
        assert not nav.page_tab_btn.isChecked()
        assert not nav.marker_tab_btn.isChecked()

        nav.show_marker_tab()
        assert nav.stacked_widget.currentIndex() == 2
        assert nav.marker_tab_btn.isChecked()
        assert not nav.shape_tab_btn.isChecked()

        nav.show_page_tab()
        assert nav.stacked_widget.currentIndex() == 0
        assert nav.page_tab_btn.isChecked()

    def test_shape_tab_excludes_markers_and_legends_and_reverses_order(self, qapp):
        nav = NavigatorPanel()
        anns = [
            _make_ann("s1", "line"),
            _make_ann("m1", "marker"),
            _make_ann("s2", "polygon"),
            _make_ann("l1", "legend"),
            _make_ann("s3", "text", text="注記"),
        ]
        nav.update_objects(anns)

        # 上側ほど前面なので、後ろに追加された s3 が先頭に来る
        assert _shape_order_in_nav(nav) == ["s3", "s2", "s1"]
        assert nav.obj_count_label.text() == "3"
        assert "m1" not in nav.rows
        assert "l1" not in nav.rows


class TestDrawingModelReorder:
    def test_reorder_preserves_markers_legends_and_other_pages(self):
        model = DrawingModel()
        model.annotations = [
            _make_ann("s1", "line", page_num=0),
            _make_ann("m1", "marker", page_num=0),
            _make_ann("p1_s1", "polygon", page_num=1),
            _make_ann("s2", "circle", page_num=0),
            _make_ann("l1", "legend", page_num=0),
            _make_ann("s3", "cloud", page_num=0),
        ]

        assert model.get_page_shape_ids(0) == ["s1", "s2", "s3"]
        changed = model.reorder_page_shapes(0, ["s3", "s1", "s2"])
        assert changed is True

        assert [a.id for a in model.annotations] == [
            "s3",
            "m1",
            "p1_s1",
            "s1",
            "l1",
            "s2",
        ]
        assert model.get_page_shape_ids(0) == ["s3", "s1", "s2"]

        # 同じ順序なら False
        assert model.reorder_page_shapes(0, ["s3", "s1", "s2"]) is False


class TestCanvasZOrderAndUndoRedo:
    def test_drag_drop_reorder_updates_model_canvas_and_undo(self, qapp):
        ctrl, canvas, nav, doc_mgr = _make_controller(qapp)
        s1 = _make_ann("s1", "line")
        s2 = _make_ann("s2", "polygon")
        s3 = _make_ann("s3", "circle")
        m1 = _make_ann("m1", "marker")
        doc_mgr.model.annotations = [s1, m1, s2, s3]

        ctrl.render_page_annotations(0, 1.0)
        ctrl.update_object_panel()
        doc_mgr.set_dirty(False)

        assert _shape_order_in_nav(nav) == ["s3", "s2", "s1"]
        assert canvas.annotation_items["s3"].zValue() > canvas.annotation_items["s2"].zValue()
        assert canvas.annotation_items["s2"].zValue() > canvas.annotation_items["s1"].zValue()
        assert canvas.annotation_items["m1"].zValue() > canvas.annotation_items["s3"].zValue()

        # ナビゲーターから s1 を最前面へドラッグ並び替え（上→下 = 前面→背面）
        ctrl.on_shapes_reordered(["s1", "s3", "s2"])

        assert doc_mgr.model.get_page_shape_ids(0) == ["s2", "s3", "s1"]
        assert _shape_order_in_nav(nav) == ["s1", "s3", "s2"]
        assert canvas.annotation_items["s1"].zValue() > canvas.annotation_items["s3"].zValue()
        assert canvas.annotation_items["s3"].zValue() > canvas.annotation_items["s2"].zValue()
        assert doc_mgr.is_dirty is True

        # Undo で元の順序・zValue に戻る
        ctrl.undo()
        assert doc_mgr.model.get_page_shape_ids(0) == ["s1", "s2", "s3"]
        assert _shape_order_in_nav(nav) == ["s3", "s2", "s1"]
        assert canvas.annotation_items["s3"].zValue() > canvas.annotation_items["s2"].zValue()

        # Redo で再適用
        ctrl.redo()
        assert doc_mgr.model.get_page_shape_ids(0) == ["s2", "s3", "s1"]
        assert _shape_order_in_nav(nav) == ["s1", "s3", "s2"]

    def test_context_menu_reorder_actions(self, qapp):
        ctrl, canvas, nav, doc_mgr = _make_controller(qapp)
        s1 = _make_ann("s1", "line")
        s2 = _make_ann("s2", "polygon")
        s3 = _make_ann("s3", "cloud")
        doc_mgr.model.annotations = [s1, s2, s3]
        ctrl.render_page_annotations(0, 1.0)
        ctrl.update_object_panel()

        # 最前面へ移動
        ctrl.on_reorder_item("s1", "bring_to_front")
        assert doc_mgr.model.get_page_shape_ids(0) == ["s2", "s3", "s1"]

        # 背面へ移動
        ctrl.on_reorder_item("s1", "send_backward")
        assert doc_mgr.model.get_page_shape_ids(0) == ["s2", "s1", "s3"]

        # 前面へ移動
        ctrl.on_reorder_item("s2", "bring_forward")
        assert doc_mgr.model.get_page_shape_ids(0) == ["s1", "s2", "s3"]

        # 最背面へ移動
        ctrl.on_reorder_item("s3", "send_to_back")
        assert doc_mgr.model.get_page_shape_ids(0) == ["s3", "s1", "s2"]

        # Undo 1回ずつで戻る
        ctrl.undo()
        assert doc_mgr.model.get_page_shape_ids(0) == ["s1", "s2", "s3"]

    def test_is_reorderable_item_excludes_marker_and_legend(self, qapp):
        ctrl, canvas, _nav, doc_mgr = _make_controller(qapp)
        doc_mgr.model.annotations = [
            _make_ann("s1", "line"),
            _make_ann("m1", "marker"),
            _make_ann("l1", "legend"),
        ]
        ctrl.render_page_annotations(0, 1.0)

        assert canvas._is_reorderable_item("s1") is True
        assert canvas._is_reorderable_item("m1") is False
        assert canvas._is_reorderable_item("l1") is False

    def test_reorder_availability_at_boundaries(self, qapp):
        ctrl, canvas, _nav, doc_mgr = _make_controller(qapp)
        s1 = _make_ann("s1", "line")
        doc_mgr.model.annotations = [s1]
        ctrl.render_page_annotations(0, 1.0)
        # 1件のみ -> 前面・背面とも無効
        assert canvas._get_reorder_availability("s1") == (False, False)

        s2 = _make_ann("s2", "polygon")
        s3 = _make_ann("s3", "circle")
        doc_mgr.model.annotations = [s1, s2, s3]
        ctrl.render_page_annotations(0, 1.0)
        assert canvas._get_reorder_availability("s1") == (True, False)   # 最背面
        assert canvas._get_reorder_availability("s2") == (True, True)    # 中間
        assert canvas._get_reorder_availability("s3") == (False, True)   # 最前面

    def test_shape_list_container_drop_event_emits_order(self, qapp):
        nav = NavigatorPanel()
        nav.resize(220, 400)
        nav.show_shape_tab()
        nav.update_objects([
            _make_ann("s1", "line"),
            _make_ann("s2", "polygon"),
            _make_ann("s3", "circle"),
        ])
        nav.show()
        qapp.processEvents()

        emitted = []
        nav.shapes_reordered.connect(lambda ids: emitted.append(ids))

        container = nav.obj_scroll_content
        mime = QMimeData()
        mime.setData(SHAPE_DRAG_MIME, b"s1")

        # 一番上（y=0）にドロップ -> s1 が先頭（最前面）へ移動
        drop_event = QDropEvent(
            QPointF(10, 0),
            Qt.MoveAction,
            mime,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        container.dropEvent(drop_event)

        assert emitted == [["s1", "s3", "s2"]]
        assert _shape_order_in_nav(nav) == ["s1", "s3", "s2"]
        nav.close()


class TestMarkerAccordion:
    def test_marker_accordion_expand_select_and_preserve_state(self, qapp):
        nav = NavigatorPanel()
        anns = [
            _make_ann("m1", "marker", color="#ff1744", marker_style="square"),
            _make_ann("m2", "marker", color="#ff1744", marker_style="square"),
            _make_ann("m3", "marker", color="#2979ff", marker_style="check"),
        ]
        nav.update_marker_summary(anns, 0, {})
        assert nav.sum_count_label.text() == "3"

        # 初期状態では展開グループなし
        assert len(nav._expanded_marker_groups) == 0

        # 四角形・赤のグループヘッダーを見つけて展開
        group_rows = nav.sum_scroll_content.findChildren(MarkerGroupRow)
        red_group = next(g for g in group_rows if g.style_key == "square" and g.color_hex == "#ff1744")
        red_group.toggled.emit()
        assert ("square", "#ff1744") in nav._expanded_marker_groups

        # 個別マーカー行クリックで object_selected が飛ぶ
        selected = []
        nav.object_selected.connect(lambda aid: selected.append(aid))
        assert "m1" in nav._marker_item_rows
        nav._marker_item_rows["m1"].clicked.emit("m1")
        assert selected == ["m1"]

        # 選択ハイライトがマーカー行に反映される
        nav.set_selected_object("m2")
        assert "#7c4dff" in nav._marker_item_rows["m2"].styleSheet()
        assert "#7c4dff" not in nav._marker_item_rows["m1"].styleSheet()

        # 再描画後も展開状態が維持される
        nav.update_marker_summary(anns, 0, {"#ff1744": "消火器"})
        assert ("square", "#ff1744") in nav._expanded_marker_groups
        group_rows_after = nav.sum_scroll_content.findChildren(MarkerGroupRow)
        red_group_after = next(g for g in group_rows_after if g.style_key == "square" and g.color_hex == "#ff1744")
        assert red_group_after.expanded is True
        assert red_group_after.name_edit.text() == "消火器"
