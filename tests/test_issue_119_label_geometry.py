"""Issue #119: 図形ラベルの基準位置計算とオフセット定数共通化の回帰テスト。"""

import math

import fitz
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from firereview.models import Annotation, DrawingModel
from firereview.services.label_geometry import (
    ARC_LABEL_RADIAL_OFFSET,
    CIRCLE_LABEL_Y_OFFSET,
    FALLBACK_LABEL_Y_OFFSET,
    POLYLINE_LABEL_Y_OFFSET,
    compute_arc_label_ref_pos,
    compute_circle_label_ref_pos,
    compute_line_label_ref_pos,
    compute_polygon_label_ref_pos,
    compute_polyline_label_ref_pos,
)
from firereview.services.pdf_renderers.base import PdfRenderContext
from firereview.services.pdf_renderers.shape_renderers import (
    ArcPdfRenderer,
    CirclePdfRenderer,
)
from firereview.ui.canvas.items import CustomTextItem
from firereview.ui.canvas.view import PDFCanvas


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _find_label_child(shape_item):
    for child in shape_item.childItems():
        if isinstance(child, CustomTextItem) and child.data(3) == "label":
            return child
    return None


class TestLabelGeometryHelpers:
    def test_constants_match_existing_offsets(self):
        assert POLYLINE_LABEL_Y_OFFSET == -15.0
        assert CIRCLE_LABEL_Y_OFFSET == -10.0
        assert ARC_LABEL_RADIAL_OFFSET == 10.0
        assert FALLBACK_LABEL_Y_OFFSET == -15.0

    def test_compute_functions(self):
        assert compute_line_label_ref_pos(10.0, 20.0, 50.0, 60.0) == (30.0, 40.0)
        assert compute_polyline_label_ref_pos(300.0, 200.0) == (300.0, 185.0)
        assert compute_polygon_label_ref_pos([]) is None
        assert compute_polygon_label_ref_pos([(0, 0), (100, 0), (20, 20), (0, 100)]) == (
            30.0,
            30.0,
        )
        assert compute_circle_label_ref_pos(150.0, 130.0, 40.0) == (150.0, 80.0)

        ax, ay = compute_arc_label_ref_pos(200.0, 200.0, 50.0, 90.0)
        assert math.isclose(ax, 200.0, abs_tol=1e-9)
        assert math.isclose(ay, 260.0, abs_tol=1e-9)

        ax2, ay2 = compute_arc_label_ref_pos(200.0, 200.0, 50.0, 0.0, radial_offset=4.8)
        assert math.isclose(ax2, 254.8, abs_tol=1e-9)
        assert math.isclose(ay2, 200.0, abs_tol=1e-9)


class TestCanvasUsesSharedLabelGeometry:
    def test_add_update_and_sync_match_shared_helpers(self, qapp):
        canvas = PDFCanvas()

        # arc: add -> update_item_properties(drag_angle) で基準位置と子ラベル位置が同期すること
        canvas.add_arc_annotation(
            QPointF(200, 200),
            50.0,
            0.0,
            60.0,
            text="R=1.0m",
            item_id="arc-1",
            label_offset=[5.0, -3.0],
        )
        arc_item = canvas.annotation_items["arc-1"]
        arc_label = _find_label_child(arc_item)
        assert arc_label is not None
        assert arc_label.pos() == QPointF(265.0, 197.0)

        canvas.update_item_properties("arc-1", {"drag_angle": 90.0})
        expected_arc = QPointF(*compute_arc_label_ref_pos(200.0, 200.0, 50.0, 90.0))
        assert math.isclose(arc_label.pos().x(), expected_arc.x() + 5.0, abs_tol=1e-9)
        assert math.isclose(arc_label.pos().y(), expected_arc.y() - 3.0, abs_tol=1e-9)
        assert arc_label.data(1) == arc_label.pos()

        # circle: sync_annotation_geometry で label_offset と基準位置が同期すること
        canvas.add_circle_annotation(
            QPointF(100, 100),
            30.0,
            text="C",
            item_id="circle-1",
            label_offset=[0.0, 0.0],
        )
        circle_ann = Annotation("circle")
        circle_ann.id = "circle-1"
        circle_ann.points = [QPointF(140, 160)]
        circle_ann.radius_px = 30.0
        circle_ann.label_offset = [8.0, -4.0]
        canvas.sync_annotation_geometry(circle_ann)

        circle_item = canvas.annotation_items["circle-1"]
        circle_label = _find_label_child(circle_item)
        assert circle_label is not None
        assert circle_label.label_offset == QPointF(8.0, -4.0)
        assert circle_label.scenePos() == QPointF(148.0, 116.0)
        assert circle_label.data(1) == circle_label.pos()

    def test_add_arc_without_item_id_uses_arc_ref_pos(self, qapp):
        """item_id=None でも polyline フォールスルーせず円弧基準位置でラベル配置されること"""
        canvas = PDFCanvas()
        before_items = set(canvas.scene.items())
        canvas.add_arc_annotation(
            QPointF(200, 200),
            50.0,
            0.0,
            60.0,
            text="R=1.0m",
            item_id=None,
            label_offset=[5.0, -3.0],
        )
        new_items = [it for it in canvas.scene.items() if it not in before_items]
        arc_label = next(
            it for it in new_items if isinstance(it, CustomTextItem) and it.data(3) == "label"
        )
        expected_x, expected_y = compute_arc_label_ref_pos(200.0, 200.0, 50.0, 0.0)
        assert math.isclose(arc_label.pos().x(), expected_x + 5.0, abs_tol=1e-9)
        assert math.isclose(arc_label.pos().y(), expected_y - 3.0, abs_tol=1e-9)


class _DummyPdfPage:
    def __init__(self, width=800.0, height=600.0, rotation=0):
        doc = fitz.open()
        page = doc.new_page(width=width, height=height)
        page.set_rotation(rotation)
        self.rect = page.rect
        self.rotation = page.rotation
        self.derotation_matrix = page.derotation_matrix
        doc.close()
        self.insert_text_calls = []

    def draw_circle(self, center, radius, **kwargs):
        pass

    def draw_line(self, p1, p2, **kwargs):
        pass

    def insert_text(self, pos, text, **kwargs):
        self.insert_text_calls.append({"pos": pos, "text": text, **kwargs})


class TestPdfRenderersUseSharedLabelGeometry:
    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_circle_pdf_renderer_uses_shared_offset(self, rotation):
        page = _DummyPdfPage(rotation=rotation)
        model = DrawingModel()
        ann = Annotation("circle")
        ann.points = [QPointF(150, 130)]
        ann.radius_px = 40.0
        ann.text = "r=2.0m"
        ann.font_size = 12
        ann.label_offset = [10.0, -5.0]
        dpi_factor = 72.0 / 150.0

        ctx = PdfRenderContext(
            page=page,
            page_num=0,
            model=model,
            dpi_factor=dpi_factor,
            page_font="helv",
            ann=ann,
        )
        CirclePdfRenderer().render(ctx, ann)

        assert len(page.insert_text_calls) == 1
        ref_x, ref_y = compute_circle_label_ref_pos(150.0, 130.0, 40.0)
        expected_canvas_pos = QPointF(
            ref_x + ann.label_offset[0], ref_y + ann.label_offset[1]
        )
        dy_pt = fitz.Point(0, ctx.get_baseline_shift(ann.font_size)) * ctx.rot_matrix
        expected_pos = ctx.to_pdf_pt(expected_canvas_pos) + dy_pt
        actual_pos = page.insert_text_calls[0]["pos"]
        assert math.isclose(actual_pos.x, expected_pos.x, abs_tol=1e-4)
        assert math.isclose(actual_pos.y, expected_pos.y, abs_tol=1e-4)

    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_arc_pdf_renderer_uses_shared_helper(self, rotation):
        page = _DummyPdfPage(rotation=rotation)
        model = DrawingModel()
        ann = Annotation("arc")
        ann.points = [QPointF(200, 200)]
        ann.radius_px = 50.0
        ann.drag_angle = 30.0
        ann.arc_span = 45.0
        ann.text = "R=1.5m"
        ann.font_size = 12
        ann.label_offset = [6.0, -4.0]
        dpi_factor = 72.0 / 150.0

        ctx = PdfRenderContext(
            page=page,
            page_num=0,
            model=model,
            dpi_factor=dpi_factor,
            page_font="helv",
            ann=ann,
        )
        ArcPdfRenderer().render(ctx, ann)

        assert len(page.insert_text_calls) == 1
        center = ctx.to_pdf_pt(ann.points[0])
        expected_x, expected_y = compute_arc_label_ref_pos(
            center.x,
            center.y,
            ann.radius_px * dpi_factor,
            ann.drag_angle - ctx.page_rotation,
            radial_offset=ARC_LABEL_RADIAL_OFFSET * dpi_factor,
        )
        offset_pt = (
            fitz.Point(ann.label_offset[0] * dpi_factor, ann.label_offset[1] * dpi_factor)
            * ctx.rot_matrix
        )
        dy_pt = fitz.Point(0, ctx.get_baseline_shift(ann.font_size)) * ctx.rot_matrix
        expected_pos = fitz.Point(expected_x, expected_y) + offset_pt + dy_pt
        actual_pos = page.insert_text_calls[0]["pos"]
        assert math.isclose(actual_pos.x, expected_pos.x, abs_tol=1e-4)
        assert math.isclose(actual_pos.y, expected_pos.y, abs_tol=1e-4)
