"""Issue #110: テキスト注釈および図形ラベルのフォントサイズ実 pt 統一の回帰テスト。"""

import fitz
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from firereview.models import Annotation, DrawingModel
from firereview.services.pdf_renderers.base import PdfRenderContext
from firereview.services.pdf_renderers.shape_renderers import (
    ArcPdfRenderer,
    CirclePdfRenderer,
    LinePdfRenderer,
    PolygonPdfRenderer,
    PolylinePdfRenderer,
)
from firereview.services.pdf_renderers.text_renderer import TextPdfRenderer
from firereview.services.units import font_pt_to_pixel_size, pt_to_canvas_px
from firereview.ui.canvas.view import PDFCanvas
from firereview.ui.components.options_bar import ToolOptionsBar
from firereview.ui.panels.property_panel import PropertyPanel


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


class _CapturePdfPage:
    def __init__(self):
        doc = fitz.open()
        page = doc.new_page(width=800, height=600)
        self.rect = page.rect
        self.rotation = page.rotation
        self.derotation_matrix = page.derotation_matrix
        doc.close()
        self.insert_text_calls = []

    def draw_line(self, *args, **kwargs):
        pass

    def draw_polyline(self, *args, **kwargs):
        pass

    def draw_circle(self, *args, **kwargs):
        pass

    def insert_text(self, pos, text, **kwargs):
        self.insert_text_calls.append({"pos": pos, "text": text, **kwargs})


def _make_ctx(page, ann, dpi_factor=72.0 / 150.0):
    return PdfRenderContext(
        page=page,
        page_num=0,
        model=DrawingModel(),
        dpi_factor=dpi_factor,
        page_font="helv",
        ann=ann,
    )


class TestIssue110FontSizePt:
    def test_unit_conversion_helpers(self):
        assert pytest.approx(pt_to_canvas_px(12.0)) == 25.0
        assert font_pt_to_pixel_size(12) == 25
        assert font_pt_to_pixel_size(10) == 21
        assert font_pt_to_pixel_size(16) == 33
        assert font_pt_to_pixel_size(18) == 38
        assert font_pt_to_pixel_size(20) == 42
        assert font_pt_to_pixel_size(0.1) == 1

    def test_text_pdf_renderer_outputs_real_pt_fontsize(self):
        page = _CapturePdfPage()
        ann = Annotation("text")
        ann.points = [QPointF(100, 100)]
        ann.text = "12pt sample"
        ann.font_size = 12
        ctx = _make_ctx(page, ann)

        TextPdfRenderer().render(ctx, ann)
        assert len(page.insert_text_calls) == 1
        assert page.insert_text_calls[0]["fontsize"] == 12.0

    @pytest.mark.parametrize(
        ("ann_type", "renderer_cls", "points", "extra"),
        [
            ("line", LinePdfRenderer, [QPointF(10, 10), QPointF(100, 10)], {}),
            ("polyline", PolylinePdfRenderer, [QPointF(10, 10), QPointF(100, 20)], {}),
            (
                "polygon",
                PolygonPdfRenderer,
                [QPointF(10, 10), QPointF(100, 10), QPointF(100, 80), QPointF(10, 80)],
                {},
            ),
            ("circle", CirclePdfRenderer, [QPointF(100, 100)], {"radius_px": 40.0}),
            (
                "arc",
                ArcPdfRenderer,
                [QPointF(100, 100)],
                {"radius_px": 40.0, "drag_angle": 0.0, "arc_span": 60.0},
            ),
        ],
    )
    def test_shape_label_pdf_renderers_output_real_pt_fontsize(
        self, ann_type, renderer_cls, points, extra
    ):
        page = _CapturePdfPage()
        ann = Annotation(ann_type)
        ann.points = points
        ann.text = "LABEL"
        ann.font_size = 14
        for key, value in extra.items():
            setattr(ann, key, value)
        ctx = _make_ctx(page, ann)

        renderer_cls().render(ctx, ann)
        assert len(page.insert_text_calls) == 1
        assert page.insert_text_calls[0]["fontsize"] == 14.0

    def test_canvas_and_ui_suffix_use_pt_units(self, qapp):
        options_bar = ToolOptionsBar()
        prop_panel = PropertyPanel()
        assert options_bar.tool_font_size_spin.suffix() == " pt"
        assert prop_panel.font_size_spin.suffix() == " pt"

        canvas = PDFCanvas()
        item = canvas._add_text_item("テスト", 10, 20, "#000000", font_size=12)
        item.setData(0, "txt-1")
        assert item.font().pixelSize() == 25

        canvas.update_item_properties("txt-1", {"font_size": 10})
        assert item.font().pixelSize() == 21
