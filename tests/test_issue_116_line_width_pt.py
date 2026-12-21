"""Issue #116: 線の太さ（line_width / border_width）の実 pt 統一・非 Cosmetic Pen 化の回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QDoubleSpinBox

from firereview.models import Annotation, DrawingModel, TextAnnotation
from firereview.services.pdf_renderers.base import PdfRenderContext
from firereview.services.pdf_renderers.cloud_renderer import CloudPdfRenderer
from firereview.services.pdf_renderers.text_renderer import TextPdfRenderer
from firereview.services.units import (
    MARKER_CIRCLE_STROKE_PT,
    MARKER_CROSS_STROKE_PT,
    compute_marker_size_pt,
    pt_to_canvas_px,
)
from firereview.ui.canvas.view import PDFCanvas
from firereview.ui.components.options_bar import ToolOptionsBar
from firereview.ui.panels.property_panel import PropertyPanel


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


class _CaptureShape:
    def __init__(self):
        self.finish_kwargs = None

    def draw_bezier(self, *args, **kwargs):
        pass

    def finish(self, **kwargs):
        self.finish_kwargs = kwargs

    def commit(self):
        pass


class _CapturePage:
    def __init__(self):
        doc = fitz.open()
        page = doc.new_page(width=800, height=600)
        self.rect = page.rect
        self.rotation = page.rotation
        self.derotation_matrix = page.derotation_matrix
        doc.close()
        self.shape = _CaptureShape()
        self.draw_polyline_calls = []
        self.draw_line_calls = []

    def new_shape(self):
        return self.shape

    def draw_polyline(self, points, **kwargs):
        self.draw_polyline_calls.append({"points": points, **kwargs})

    def draw_line(self, p1, p2, **kwargs):
        self.draw_line_calls.append({"p1": p1, "p2": p2, **kwargs})

    def insert_text(self, *args, **kwargs):
        pass


class TestIssue116LineWidthPt:
    def test_ui_spinboxes_are_double_pt_with_half_step(self, qapp):
        options_bar = ToolOptionsBar()
        prop_panel = PropertyPanel()

        for spin, max_val in (
            (options_bar.tool_line_width_spin, 50.0),
            (prop_panel.line_width_spin, 50.0),
            (prop_panel.bl_width_spin, 20.0),
        ):
            assert isinstance(spin, QDoubleSpinBox)
            assert spin.minimum() == 0.5
            assert spin.maximum() == max_val
            assert spin.singleStep() == 0.5
            assert spin.decimals() == 1
            assert spin.suffix() == " pt"

        assert options_bar.current_line_width == 1.0
        assert options_bar.tool_line_width_spin.value() == 1.0

    def test_model_defaults_and_float_roundtrip(self):
        ann = Annotation("polyline")
        assert ann.line_width == 1.0
        ann.line_width = 2.5
        restored = Annotation.from_dict(ann.to_dict())
        assert restored.line_width == 2.5

        txt = TextAnnotation()
        assert txt.border_width == 1.0
        txt.border_width = 1.5
        restored_txt = Annotation.from_dict(txt.to_dict())
        assert restored_txt.border_width == 1.5

    def test_canvas_shapes_use_non_cosmetic_pt_pen(self, qapp):
        canvas = PDFCanvas()
        canvas.add_line_annotation(QPointF(0, 0), QPointF(100, 0), item_id="l1", line_width=1.5)
        canvas.add_polyline_annotation(
            [QPointF(0, 0), QPointF(50, 50), QPointF(100, 50)],
            item_id="pl1",
            line_width=2.5,
            start_marker="circle",
            end_marker="arrow",
        )
        canvas.add_polygon_annotation(
            [QPointF(0, 0), QPointF(50, 0), QPointF(50, 50)],
            item_id="pg1",
            line_width=3.0,
        )
        canvas.add_circle_annotation(
            QPointF(50, 50), 20.0, item_id="c1", line_width=2.0, center_marker="cross"
        )
        canvas.add_arc_annotation(
            QPointF(50, 50), 20.0, 0.0, 45.0, item_id="a1", line_width=1.5, center_marker="x"
        )
        canvas.add_cloud_annotation(
            [QPointF(0, 0), QPointF(60, 0), QPointF(60, 60)],
            item_id="cl1",
            line_width=2.0,
        )

        expected = {
            "l1": 1.5,
            "pl1": 2.5,
            "pg1": 3.0,
            "c1": 2.0,
            "a1": 1.5,
            "cl1": 2.0,
        }
        for iid, width_pt in expected.items():
            pen = canvas.annotation_items[iid].pen()
            assert pen.isCosmetic() is False
            assert pen.widthF() == pytest.approx(pt_to_canvas_px(width_pt))

        canvas.update_item_properties("l1", {"line_width": 4.5})
        assert canvas.annotation_items["l1"].pen().isCosmetic() is False
        assert canvas.annotation_items["l1"].pen().widthF() == pytest.approx(pt_to_canvas_px(4.5))

    def test_cloud_and_text_pdf_renderers_output_real_pt_width(self):
        page = _CapturePage()
        cloud = Annotation("cloud")
        cloud.points = [QPointF(0, 0), QPointF(80, 0), QPointF(80, 80)]
        cloud.line_width = 2.5
        ctx_cloud = PdfRenderContext(
            page=page, page_num=0, model=DrawingModel(), dpi_factor=72.0 / 150.0, page_font="helv", ann=cloud
        )
        CloudPdfRenderer().render(ctx_cloud, cloud)
        assert page.shape.finish_kwargs["width"] == pytest.approx(2.5)

        txt = TextAnnotation()
        txt.points = [QPointF(50, 50), QPointF(120, 120)]
        txt.text = "Note"
        txt.has_border = True
        txt.has_leader = True
        txt.border_width = 1.5
        ctx_txt = PdfRenderContext(
            page=page, page_num=0, model=DrawingModel(), dpi_factor=72.0 / 150.0, page_font="helv", ann=txt
        )
        TextPdfRenderer().render(ctx_txt, txt)
        assert page.draw_polyline_calls[0]["width"] == pytest.approx(1.5)
        assert page.draw_line_calls[0]["width"] == pytest.approx(1.5)

    def test_marker_size_and_stroke_match_between_canvas_and_pdf(self, qapp):
        assert compute_marker_size_pt(1.0) == pytest.approx(4.8)
        assert compute_marker_size_pt(2.0) == pytest.approx(6.0)

        page = _CapturePage()
        ann = Annotation("circle")
        ann.points = [QPointF(100, 100)]
        ann.radius_px = 30.0
        ann.line_width = 2.0
        ann.center_marker = "cross"
        ctx = PdfRenderContext(
            page=page, page_num=0, model=DrawingModel(), dpi_factor=72.0 / 150.0, page_font="helv", ann=ann
        )
        assert ctx.marker_size == pytest.approx(6.0)
        assert MARKER_CIRCLE_STROKE_PT == pytest.approx(0.5)
        assert MARKER_CROSS_STROKE_PT == pytest.approx(1.0)

        canvas = PDFCanvas()
        canvas.add_circle_annotation(
            QPointF(100, 100), 30.0, item_id="c-mk", line_width=2.0, center_marker="cross"
        )
        circle_item = canvas.annotation_items["c-mk"]
        marker_child = next(ch for ch in circle_item.childItems() if ch.data(2) == "marker")
        assert marker_child.pen().isCosmetic() is False
        assert marker_child.pen().widthF() == pytest.approx(pt_to_canvas_px(MARKER_CROSS_STROKE_PT))

    def test_line_width_only_update_redraws_existing_markers(self, qapp):
        canvas = PDFCanvas()
        canvas.add_circle_annotation(
            QPointF(100, 100), 30.0, item_id="c-resize", line_width=1.0, center_marker="circle"
        )
        circle_item = canvas.annotation_items["c-resize"]
        old_marker = next(ch for ch in circle_item.childItems() if ch.data(2) == "marker")
        assert old_marker.rect().width() == pytest.approx(pt_to_canvas_px(compute_marker_size_pt(1.0)))

        canvas.update_item_properties("c-resize", {"line_width": 4.0})
        new_marker = next(ch for ch in circle_item.childItems() if ch.data(2) == "marker")
        assert new_marker.rect().width() == pytest.approx(pt_to_canvas_px(compute_marker_size_pt(4.0)))

        canvas.add_polyline_annotation(
            [QPointF(10, 10), QPointF(100, 10)],
            item_id="p-resize",
            line_width=1.0,
            start_marker="circle",
            end_marker="circle",
        )
        poly_item = canvas.annotation_items["p-resize"]
        canvas.update_item_properties("p-resize", {"line_width": 5.0})
        poly_markers = [ch for ch in poly_item.childItems() if ch.data(2) == "marker"]
        assert len(poly_markers) == 2
        for m in poly_markers:
            assert m.rect().width() == pytest.approx(pt_to_canvas_px(compute_marker_size_pt(5.0)))

