from PySide6.QtCore import QPointF

from firereview.controllers.tool_controller import ToolController
from firereview.models import (
    Annotation,
    BaseAnnotation,
    CloudAnnotation,
    DEFAULT_CLOUD_COLOR,
    DEFAULT_MARKER_COLOR,
    DEFAULT_MARKER_COLOR_NAMES,
    DEFAULT_SHAPE_COLOR,
    DEFAULT_TEXT_COLOR,
    MARKER_PALETTE_COLORS,
    MarkerAnnotation,
    PolygonAnnotation,
    TextAnnotation,
    resolve_marker_name,
)
from firereview.ui.canvas import PDFCanvas
from firereview.ui.components.color_picker_popup import STANDARD_PALETTE_COLORS
from firereview.ui.components.options_bar import ToolOptionsBar
from firereview.ui.panels.property_panel import PropertyPanel


class TestColorPaletteUnification:
    """カラーパレット定義の共通化と視認性改善のテスト"""

    def test_three_palettes_reference_common_constants(self, qtbot):
        options_bar = ToolOptionsBar()
        prop_panel = PropertyPanel()
        qtbot.addWidget(options_bar)
        qtbot.addWidget(prop_panel)

        expected = list(MARKER_PALETTE_COLORS)
        assert options_bar.palette_colors == expected
        assert prop_panel.anno_palette_colors == expected
        assert STANDARD_PALETTE_COLORS[:10] == expected
        assert STANDARD_PALETTE_COLORS[10:] == ["#ffffff", "#000000"]

        # 赤は変更せず、桃のみ #f06292 に変更され旧 #f50057 が除かれていること
        assert "#ff1744" in MARKER_PALETTE_COLORS
        assert "#f06292" in MARKER_PALETTE_COLORS
        assert "#f50057" not in MARKER_PALETTE_COLORS

    def test_pink_new_and_legacy_color_names_resolve_to_momo(self):
        assert DEFAULT_MARKER_COLOR_NAMES["#f06292"] == "桃"
        assert DEFAULT_MARKER_COLOR_NAMES["#f50057"] == "桃"
        assert DEFAULT_MARKER_COLOR_NAMES["#7c4dff"] == "紫"

        assert resolve_marker_name({}, "square", "#f06292") == "桃"
        assert resolve_marker_name({}, "check", "#f06292") == "桃"
        assert resolve_marker_name({}, "square", "#f50057") == "桃"
        assert resolve_marker_name({}, "check", "#f50057") == "桃"


class TestDefaultAnnotationColors:
    """各モデル・UI・コントローラー初期色のパレット整合テスト"""

    def test_model_default_colors(self):
        base = BaseAnnotation()
        assert base.color == DEFAULT_SHAPE_COLOR == "#2979ff"
        assert base.border_color == DEFAULT_TEXT_COLOR == "#ff1744"
        assert base.to_dict()["border_color"] == "#ff1744"

        polygon = PolygonAnnotation()
        assert polygon.color == "#2979ff"

        cloud = CloudAnnotation()
        assert cloud.color == DEFAULT_CLOUD_COLOR == "#ff1744"

        text = TextAnnotation()
        assert text.color == DEFAULT_TEXT_COLOR == "#ff1744"
        assert text.border_color == DEFAULT_TEXT_COLOR == "#ff1744"

        marker = MarkerAnnotation()
        assert marker.color == DEFAULT_MARKER_COLOR == "#ff1744"

    def test_tool_and_ui_default_colors(self, qtbot):
        tc = ToolController()
        assert tc.current_shape_color == "#2979ff"
        assert tc.current_fill_color == "#2979ff"
        assert tc.current_text_color == "#ff1744"
        assert tc.current_cloud_color == "#ff1744"
        assert tc.current_marker_color == "#ff1744"

        bar = ToolOptionsBar()
        qtbot.addWidget(bar)
        assert bar.current_shape_color == "#2979ff"
        assert bar.current_fill_color == "#2979ff"
        assert bar.current_text_color == "#ff1744"
        assert bar.current_marker_color == "#ff1744"

        panel = PropertyPanel()
        qtbot.addWidget(panel)
        assert panel.current_color == "#2979ff"
        assert panel.current_border_color == "#ff1744"
        assert panel.color_hex_label.text() == "#2979FF"
        assert panel.bl_color_hex_label.text() == "#FF1744"
        assert "#ff1744" in panel.bl_color_preview.styleSheet().lower()
        # set_item_data の border_color デフォルト値も #ff1744 であること
        panel.set_item_data("text_1", "text", "注記", "#ff1744", has_border=True)
        assert panel.current_border_color == "#ff1744"
        assert panel.bl_color_hex_label.text() == "#FF1744"
        assert "#ff1744" in panel.bl_color_preview.styleSheet().lower()

        canvas = PDFCanvas()
        qtbot.addWidget(canvas)
        assert canvas.current_shape_color == "#2979ff"
        assert canvas.current_text_color == "#ff1744"

    def test_canvas_add_methods_default_colors(self, qtbot):
        canvas = PDFCanvas()
        qtbot.addWidget(canvas)

        canvas.add_polyline_annotation(
            [QPointF(0, 0), QPointF(10, 10)], item_id="poly_1"
        )
        assert canvas.annotation_items["poly_1"].pen().color().name() == "#2979ff"

        canvas.add_cloud_annotation(
            [QPointF(0, 0), QPointF(20, 0), QPointF(20, 20)], item_id="cloud_1"
        )
        assert canvas.annotation_items["cloud_1"].pen().color().name() == "#ff1744"

        canvas.add_text_annotation(
            QPointF(5, 5), "注記", item_id="text_1", has_border=True
        )
        assert canvas.annotation_items["text_1"].border_color.name() == "#ff1744"

        canvas.add_marker_annotation(QPointF(10, 10), item_id="marker_1")
        assert canvas.annotation_items["marker_1"].color.name() == "#ff1744"

        canvas.add_legend_annotation(QPointF(30, 30), item_id="legend_1")
        assert canvas.annotation_items["legend_1"].color == "#ff1744"

        from firereview.ui.canvas.items import LegendItem

        assert Annotation("legend").color == "#ff1744"
        assert LegendItem(None).color == "#ff1744"


class TestLegacyColorBackwardCompatibility:
    """保存済み旧カラーコードが from_dict() で上書きされず保持されることのテスト"""

    def test_legacy_colors_preserved_on_from_dict(self):
        legacy_marker = Annotation.from_dict({
            "type": "marker",
            "points": [(10.0, 20.0)],
            "color": "#f50057",
        })
        assert legacy_marker.color == "#f50057"

        legacy_cloud = Annotation.from_dict({
            "type": "cloud",
            "points": [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)],
            "color": "#ff0000",
        })
        assert legacy_cloud.color == "#ff0000"

        legacy_polygon = Annotation.from_dict({
            "type": "polygon",
            "points": [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)],
            "color": "#7c4dff",
            "fill_color": "#7c4dff",
        })
        assert legacy_polygon.color == "#7c4dff"
        assert legacy_polygon.fill_color == "#7c4dff"

        legacy_text = Annotation.from_dict({
            "type": "text",
            "points": [(5.0, 5.0)],
            "text": "旧テキスト",
            "color": "#ff0000",
            "border_color": "#ff0000",
        })
        assert legacy_text.color == "#ff0000"
        assert legacy_text.border_color == "#ff0000"
