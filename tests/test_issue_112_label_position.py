import fitz
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QMessageBox

from firereview.main_window import MainWindow
from firereview.models import Annotation, DrawingModel
from firereview.services.pdf_renderers.base import PdfRenderContext
from firereview.services.pdf_renderers.shape_renderers import PolylinePdfRenderer
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CustomTextItem


def _create_blank_pdf(path: str) -> str:
    doc = fitz.open()
    doc.new_page(width=800, height=600)
    doc.save(path)
    doc.close()
    return path


def _find_label_child(shape_item):
    for child in shape_item.childItems():
        if isinstance(child, CustomTextItem) and child.data(3) == "label":
            return child
    return None


def _drag_selected_item(qtbot, canvas, start_scene: QPointF, delta: QPointF) -> None:
    p1 = canvas.mapFromScene(start_scene)
    p2 = canvas.mapFromScene(start_scene + delta)
    for ev_type, pos, btn, btns in (
        (QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton),
        (QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton),
        (QEvent.Type.MouseButtonRelease, p2, Qt.LeftButton, Qt.NoButton),
    ):
        ev = QMouseEvent(
            ev_type,
            QPointF(pos),
            QPointF(pos),
            btn,
            btns,
            Qt.NoModifier,
        )
        if ev_type == QEvent.Type.MouseButtonPress:
            canvas.mousePressEvent(ev)
        elif ev_type == QEvent.Type.MouseMove:
            canvas.mouseMoveEvent(ev)
        else:
            canvas.mouseReleaseEvent(ev)
    qtbot.wait(10)


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)

    pdf_path = _create_blank_pdf(str(tmp_path / "blank.pdf"))
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    yield win
    win.set_dirty(False)
    win.document_manager.cleanup_temp_dir()


class TestIssue112PolylineLabelPosition:
    def test_polyline_add_label_then_move_does_not_jump(self, qtbot, window):
        """2点直線へ後からラベル付与し移動しても終点-15px基準でズレないこと（Issue #112 再現手順）"""
        canvas = window.canvas
        window.on_polyline_complete([QPointF(100, 100), QPointF(300, 200)])
        assert len(window.model.annotations) == 1
        ann = window.model.annotations[0]
        shape = canvas.annotation_items[ann.id]
        assert _find_label_child(shape) is None

        # プロパティ変更で後からラベルを付与
        window.on_property_changed(ann.id, {"text": "10.0m"})
        label = _find_label_child(shape)
        assert label is not None
        assert label.scenePos() == QPointF(300, 185)
        assert canvas._get_shape_ref_pos(shape) == QPointF(300, 185)

        # 直線を選択して (+50, +30) ドラッグ移動
        window.set_tool(ToolMode.SELECT)
        _drag_selected_item(qtbot, canvas, QPointF(200, 150), QPointF(50, 30))

        assert ann.points[0] == QPointF(150, 130)
        assert ann.points[1] == QPointF(350, 230)
        assert label.scenePos() == QPointF(350, 215)
        assert label.pos() == QPointF(350, 215)

        # 2回目移動でもズレないこと
        _drag_selected_item(qtbot, canvas, QPointF(250, 180), QPointF(-20, 40))
        assert label.scenePos() == QPointF(330, 255)

    def test_polyline_with_label_offset_consistent_across_move_undo_redo_and_reload(
        self, qtbot, window
    ):
        """label_offset 設定済み直線の移動・Undo/Redo・再描画でラベル位置が完全一致すること"""
        canvas = window.canvas
        window.on_polyline_complete([QPointF(100, 100), QPointF(300, 200)])
        ann = window.model.annotations[0]
        window.on_property_changed(ann.id, {"text": "消火栓配線"})
        shape = canvas.annotation_items[ann.id]
        label = _find_label_child(shape)
        assert label is not None
        assert label.scenePos() == QPointF(300, 185)

        window.set_tool(ToolMode.SELECT)
        canvas.start_label_editing(ann.id)
        label_center = label.mapToScene(label.boundingRect().center())
        _drag_selected_item(qtbot, canvas, label_center, QPointF(25, -10))
        canvas.end_label_editing()

        assert ann.label_offset == [25.0, -10.0]
        assert label.scenePos() == QPointF(325, 175)

        _drag_selected_item(qtbot, canvas, QPointF(200, 150), QPointF(40, 20))
        assert label.scenePos() == QPointF(365, 195)

        window.undo()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(325, 175)

        window.redo()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(365, 195)

        # 再描画（add_polyline_annotation 経路）でも同一位置
        window.update_page_view()
        reloaded_shape = canvas.annotation_items[ann.id]
        reloaded_label = _find_label_child(reloaded_shape)
        assert reloaded_label is not None
        assert reloaded_label.scenePos() == QPointF(365, 195)

    def test_three_point_polyline_uses_endpoint_on_create_and_vertex_edit(self, qtbot, window):
        """3点以上の折れ線でも終点 points[-1] の15px上が維持されること"""
        canvas = window.canvas
        pts = [QPointF(50, 50), QPointF(150, 100), QPointF(250, 80)]
        window.on_polyline_complete(pts)
        ann = window.model.annotations[0]
        window.on_property_changed(ann.id, {"text": "25.0m"})

        shape = canvas.annotation_items[ann.id]
        label = _find_label_child(shape)
        assert label.scenePos() == QPointF(250, 65)

        # 終点頂点をドラッグ移動したケース
        canvas.on_vertex_moved(shape, 2, QPointF(280, 120))
        canvas.on_vertex_move_finished(shape)
        assert label.scenePos() == QPointF(280, 105)

        # 再描画しても同一位置
        window.update_page_view()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(280, 105)


class TestIssue112OtherShapesLabelConsistency:
    def test_polygon_new_label_and_move_use_vertex_average(self, qtbot, window):
        """非対称多角形でラベル付与直後・移動後・再描画後の基準位置（全頂点平均）が一致すること"""
        canvas = window.canvas
        # 非対称四角形: boundingRect().center()=(50, 50), 頂点平均=(30, 30)
        pts = [QPointF(0, 0), QPointF(100, 0), QPointF(20, 20), QPointF(0, 100)]
        window.on_polygon_complete(pts)
        ann = window.model.annotations[0]
        window.on_property_changed(ann.id, {"text": "区画A"})

        shape = canvas.annotation_items[ann.id]
        label = _find_label_child(shape)
        assert label.scenePos() == QPointF(30, 30)
        assert canvas._get_shape_ref_pos(shape) == QPointF(30, 30)

        window.set_tool(ToolMode.SELECT)
        _drag_selected_item(qtbot, canvas, QPointF(20, 10), QPointF(10, 20))
        assert label.scenePos() == QPointF(40, 50)

        window.update_page_view()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(40, 50)

    def test_circle_new_label_after_move_and_reload_consistent(self, qtbot, window):
        """円移動後にラベル付与・再移動・再描画しても top-10 基準で一致すること"""
        canvas = window.canvas
        window.on_circle_drag_complete(QPointF(120, 150), 40.0)
        ann = window.model.annotations[0]
        shape = canvas.annotation_items[ann.id]

        window.set_tool(ToolMode.SELECT)
        # 円内部（枠付近または内側：塗りつぶしあり/なしに関わらずアイテム形状ヒット位置）
        _drag_selected_item(qtbot, canvas, QPointF(120, 110), QPointF(30, -20))
        assert ann.points[0] == QPointF(150, 130)

        # 移動済み円にラベル付与 -> 上端(150, 90)の10px上 = (150, 80)
        window.on_property_changed(ann.id, {"text": "r=2.0m"})
        label = _find_label_child(shape)
        assert label.scenePos() == QPointF(150, 80)

        # 再移動してもズレないこと
        _drag_selected_item(qtbot, canvas, QPointF(150, 90), QPointF(10, 10))
        assert label.scenePos() == QPointF(160, 90)

        window.update_page_view()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(160, 90)

    def test_arc_new_label_matches_ref_pos_and_move(self, qtbot, window):
        """円弧へ後からラベル付与しても円弧専用基準位置と一致し、移動でズレないこと"""
        canvas = window.canvas
        window.on_arc_drag_complete(QPointF(200, 200), 50.0, 0.0)
        ann = window.model.annotations[0]
        shape = canvas.annotation_items[ann.id]

        assert canvas._get_shape_ref_pos(shape) == QPointF(260, 200)
        window.on_property_changed(ann.id, {"text": "R=1.0m"})
        label = _find_label_child(shape)
        assert label.scenePos() == QPointF(260, 200)

        window.set_tool(ToolMode.SELECT)
        # 円弧中央 (250, 200) をドラッグして (+20, +30) 移動
        _drag_selected_item(qtbot, canvas, QPointF(250, 200), QPointF(20, 30))
        assert label.scenePos() == QPointF(280, 230)
        assert label.data(1) == label.pos()

        window.update_page_view()
        assert _find_label_child(canvas.annotation_items[ann.id]).scenePos() == QPointF(280, 230)

    def test_legacy_line_and_cloud_ref_pos(self, qtbot, window):
        """旧line型は中点基準、CloudItemは_get_shape_ref_posでNoneを返すこと"""
        canvas = window.canvas
        canvas.add_line_annotation(QPointF(10, 20), QPointF(50, 60), text="", item_id="legacy-1")
        legacy_item = canvas.annotation_items["legacy-1"]
        assert canvas._get_shape_ref_pos(legacy_item) == QPointF(30, 40)

        canvas.update_item_properties("legacy-1", {"text": "4.0m"})
        legacy_label = _find_label_child(legacy_item)
        assert legacy_label.scenePos() == QPointF(30, 40)

        canvas.add_cloud_annotation(
            [QPointF(10, 10), QPointF(110, 10), QPointF(110, 80), QPointF(10, 80)],
            item_id="cloud-1",
        )
        assert canvas._get_shape_ref_pos(canvas.annotation_items["cloud-1"]) is None
        cloud_item = canvas.annotation_items["cloud-1"]
        canvas.update_item_properties("cloud-1", {"text": "無視されるラベル"})
        assert _find_label_child(cloud_item) is None


class _DummyPdfPage:
    def __init__(self, width=800.0, height=600.0, rotation=0):
        doc = fitz.open()
        page = doc.new_page(width=width, height=height)
        page.set_rotation(rotation)
        self.rect = page.rect
        self.rotation = page.rotation
        self.derotation_matrix = page.derotation_matrix
        doc.close()
        self.draw_line_calls = []
        self.insert_text_calls = []

    def draw_line(self, p1, p2, **kwargs):
        self.draw_line_calls.append((p1, p2, kwargs))

    def insert_text(self, pos, text, **kwargs):
        self.insert_text_calls.append({"pos": pos, "text": text, **kwargs})


class TestIssue112PolylinePdfRenderer:
    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_polyline_pdf_renderer_places_label_at_endpoint_minus_15px(self, rotation):
        """PDF書き出し時にも終点 points[-1] 基準＋(-15px)オフセットで描画されること"""
        page = _DummyPdfPage(rotation=rotation)
        model = DrawingModel()
        ann = Annotation("polyline")
        ann.points = [QPointF(100, 100), QPointF(200, 140), QPointF(300, 200)]
        ann.text = "12.5m"
        ann.font_size = 12
        ann.label_offset = [20.0, -8.0]
        dpi_factor = 72.0 / 150.0

        ctx = PdfRenderContext(
            page=page,
            page_num=0,
            model=model,
            dpi_factor=dpi_factor,
            page_font="helv",
            ann=ann,
        )
        PolylinePdfRenderer().render(ctx, ann)

        assert len(page.insert_text_calls) == 1
        call = page.insert_text_calls[0]
        expected_canvas_label_pos = QPointF(
            ann.points[-1].x() + ann.label_offset[0],
            ann.points[-1].y() - 15.0 + ann.label_offset[1],
        )
        dy_pt = fitz.Point(0, ctx.get_baseline_shift(ann.font_size)) * ctx.rot_matrix
        expected_pos = ctx.to_pdf_pt(expected_canvas_label_pos) + dy_pt

        assert call["pos"].x == pytest.approx(expected_pos.x, abs=1e-4)
        assert call["pos"].y == pytest.approx(expected_pos.y, abs=1e-4)
        assert call["rotate"] == rotation
