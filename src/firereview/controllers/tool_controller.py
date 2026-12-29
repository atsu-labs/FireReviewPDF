from typing import Callable, Optional
from firereview.models import (
    DEFAULT_CLOUD_COLOR,
    DEFAULT_MARKER_COLOR,
    DEFAULT_SHAPE_COLOR,
    DEFAULT_TEXT_COLOR,
)
from firereview.ui.canvas.enums import ToolMode


class ToolController:
    """描画ツールのデフォルト設定およびオプションバーとのインタラクションを管理するコントローラー"""

    def __init__(
        self,
        canvas=None,
        options_bar=None,
        toolbar=None,
        on_marker_updated_cb: Optional[Callable[[], None]] = None,
    ):
        self.canvas = canvas
        self.options_bar = options_bar
        self.toolbar = toolbar
        self.on_marker_updated_cb = on_marker_updated_cb

        # Text defaults
        self.current_text_font = "BIZ UDゴシック"
        self.current_text_size = 12
        self.current_text_color = DEFAULT_TEXT_COLOR

        # Shape tool defaults
        self.current_shape_color = DEFAULT_SHAPE_COLOR
        self.current_fill_color = DEFAULT_SHAPE_COLOR
        self.current_fill_opacity = 30
        self.is_color_linked = True
        self.current_line_width = 1.0
        self.current_start_marker = ""
        self.current_end_marker = ""
        self.current_center_marker = ""
        self._start_marker_values = ["", "circle", "arrow"]
        self._end_marker_values = ["", "circle", "arrow"]
        self._center_marker_values = ["", "circle", "cross", "x"]
        self.current_arc_span = 30.0
        self.current_arc_show_radial_line = False

        # Cloud tool defaults (independent from measurement shapes)
        self.current_cloud_color = DEFAULT_CLOUD_COLOR
        self.current_cloud_fill_color = ""
        self.current_cloud_fill_opacity = 0
        self.is_cloud_color_linked = False
        self.current_cloud_line_width = 1.0

        # Marker defaults
        self.current_marker_style = "square"
        self.current_marker_color = DEFAULT_MARKER_COLOR
        self.current_marker_opacity = 70

        self.current_tool_mode = ToolMode.NONE

    def update_canvas_shape_defaults(self):
        """現在の図形描画設定をキャンバスに反映する"""
        if not self.canvas:
            return
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.canvas.set_shape_defaults(
                self.current_cloud_color,
                self.current_cloud_line_width,
                self.current_cloud_fill_color,
                self.current_cloud_fill_opacity,
            )
        else:
            self.canvas.set_shape_defaults(
                self.current_shape_color,
                self.current_line_width,
                self.current_fill_color,
                self.current_fill_opacity,
            )

    def set_tool(self, mode, is_calibrated: bool = False):
        """アクティブな描画ツールを切り替え、オプションバーとキャンバスを更新する"""
        self.current_tool_mode = mode
        if self.toolbar:
            self.toolbar.set_tool_mode(mode)
        if self.canvas:
            self.canvas.set_tool_mode(mode)
        if self.options_bar:
            if hasattr(self.options_bar, "set_shape_options"):
                if mode == ToolMode.DRAW_CLOUD:
                    self.options_bar.set_shape_options(
                        self.current_cloud_line_width,
                        self.current_cloud_color,
                        self.current_cloud_fill_color,
                        self.current_cloud_fill_opacity,
                        self.is_cloud_color_linked,
                    )
                elif mode in [
                    ToolMode.DRAW_LINE,
                    ToolMode.DRAW_RECTANGLE_DRAG,
                    ToolMode.POLYGON_AREA,
                    ToolMode.DRAW_CIRCLE_DRAG,
                    ToolMode.DRAW_ARC,
                ]:
                    self.options_bar.set_shape_options(
                        self.current_line_width,
                        self.current_shape_color,
                        self.current_fill_color,
                        self.current_fill_opacity,
                        self.is_color_linked,
                    )
            self.options_bar.update_options_visibility(mode, is_calibrated)

        is_shape_tool = mode in [
            ToolMode.DRAW_LINE,
            ToolMode.DRAW_RECTANGLE_DRAG,
            ToolMode.POLYGON_AREA,
            ToolMode.DRAW_CIRCLE_DRAG,
            ToolMode.DRAW_ARC,
            ToolMode.DRAW_CLOUD,
        ]

        if not self.canvas or not self.options_bar:
            return

        if mode == ToolMode.TEXT:
            self.canvas.set_text_defaults(
                self.current_text_font,
                self.current_text_size,
                self.current_text_color,
                self.options_bar.tool_continuous_check.isChecked(),
            )
        elif mode == ToolMode.DRAW_MARKER:
            self.canvas.set_shape_defaults(self.current_marker_color, 2, "")
            self.canvas.set_shape_continuous(
                self.options_bar.tool_marker_continuous_check.isChecked()
            )
        elif is_shape_tool:
            self.update_canvas_shape_defaults()
            self.canvas.set_shape_continuous(
                self.options_bar.tool_shape_continuous_check.isChecked()
            )

    # --- オプションバーからの各種シグナルハンドラ ---
    def on_options_color_link_changed(self, linked: bool):
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.is_cloud_color_linked = linked
        else:
            self.is_color_linked = linked

    def on_options_line_width_changed(self, width: float):
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.current_cloud_line_width = width
        else:
            self.current_line_width = width
        self.update_canvas_shape_defaults()

    def on_options_shape_color_changed(self, color: str):
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.current_cloud_color = color
            if self.is_cloud_color_linked:
                self.current_cloud_fill_color = color
            self.update_canvas_shape_defaults()
            if self.canvas and self.canvas.editing_item_id:
                props = {"color": color}
                if self.is_cloud_color_linked:
                    props["fill_color"] = color
                    if self.current_cloud_fill_opacity == 0:
                        self.current_cloud_fill_opacity = 30
                        props["fill_opacity"] = 30
                self.canvas.update_item_properties(self.canvas.editing_item_id, props)
            return

        self.current_shape_color = color
        if self.is_color_linked:
            self.current_fill_color = color
        self.update_canvas_shape_defaults()
        if self.canvas and self.canvas.editing_item_id:
            props = {"color": color}
            if self.is_color_linked:
                props["fill_color"] = color
                if self.current_fill_opacity == 0:
                    self.current_fill_opacity = 30
                    props["fill_opacity"] = 30
            self.canvas.update_item_properties(self.canvas.editing_item_id, props)

    def on_options_fill_color_changed(self, color: str):
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.current_cloud_fill_color = color
        else:
            self.current_fill_color = color
        self.update_canvas_shape_defaults()
        if self.canvas and self.canvas.editing_item_id:
            self.canvas.update_item_properties(self.canvas.editing_item_id, {"fill_color": color})

    def on_options_fill_opacity_changed(self, opacity: int):
        if self.current_tool_mode == ToolMode.DRAW_CLOUD:
            self.current_cloud_fill_opacity = opacity
        else:
            self.current_fill_opacity = opacity
        self.update_canvas_shape_defaults()
        if self.canvas and self.canvas.editing_item_id:
            self.canvas.update_item_properties(self.canvas.editing_item_id, {"fill_opacity": opacity})


    def on_options_start_marker_changed(self, index: int):
        if 0 <= index < len(self._start_marker_values):
            self.current_start_marker = self._start_marker_values[index]
            if self.canvas and self.canvas.editing_item_id:
                self.canvas.update_item_properties(
                    self.canvas.editing_item_id, {"start_marker": self.current_start_marker}
                )

    def on_options_end_marker_changed(self, index: int):
        if 0 <= index < len(self._end_marker_values):
            self.current_end_marker = self._end_marker_values[index]
            if self.canvas and self.canvas.editing_item_id:
                self.canvas.update_item_properties(
                    self.canvas.editing_item_id, {"end_marker": self.current_end_marker}
                )

    def on_options_center_marker_changed(self, index: int):
        if 0 <= index < len(self._center_marker_values):
            self.current_center_marker = self._center_marker_values[index]
            if self.canvas and self.canvas.editing_item_id:
                self.canvas.update_item_properties(
                    self.canvas.editing_item_id, {"center_marker": self.current_center_marker}
                )

    def on_options_shape_continuous_changed(self, checked: bool):
        if self.canvas:
            self.canvas.set_shape_continuous(checked)

    def on_options_marker_style_changed(self, style: str):
        self.current_marker_style = style
        if self.canvas and self.canvas.editing_item_id:
            self.canvas.update_item_properties(self.canvas.editing_item_id, {"marker_style": style})
            if self.on_marker_updated_cb:
                self.on_marker_updated_cb()

    def on_options_marker_continuous_changed(self, checked: bool):
        if self.canvas:
            self.canvas.set_shape_continuous(checked)

    def on_options_marker_opacity_changed(self, value: int):
        self.current_marker_opacity = value
        if self.canvas and self.canvas.editing_item_id:
            self.canvas.update_item_properties(self.canvas.editing_item_id, {"stroke_opacity": value})

    def on_options_marker_color_changed(self, color: str):
        self.current_marker_color = color
        if self.canvas:
            self.canvas.set_shape_defaults(color, 2, "")
            if self.canvas.editing_item_id:
                self.canvas.update_item_properties(self.canvas.editing_item_id, {"color": color})

    def on_options_font_changed(self, family: str):
        self.current_text_font = family
        is_cont = self.options_bar.tool_continuous_check.isChecked() if self.options_bar else False
        if self.canvas:
            self.canvas.set_text_defaults(self.current_text_font, self.current_text_size, self.current_text_color, is_cont)
            if self.canvas.editing_item_id:
                self.canvas.update_item_properties(self.canvas.editing_item_id, {"font_family": family})

    def on_options_font_size_changed(self, size: int):
        self.current_text_size = size
        is_cont = self.options_bar.tool_continuous_check.isChecked() if self.options_bar else False
        if self.canvas:
            self.canvas.set_text_defaults(self.current_text_font, self.current_text_size, self.current_text_color, is_cont)
            if self.canvas.editing_item_id:
                self.canvas.update_item_properties(self.canvas.editing_item_id, {"font_size": size})

    def on_options_text_color_changed(self, color: str):
        self.current_text_color = color
        is_cont = self.options_bar.tool_continuous_check.isChecked() if self.options_bar else False
        if self.canvas:
            self.canvas.set_text_defaults(self.current_text_font, self.current_text_size, self.current_text_color, is_cont)
            if self.canvas.editing_item_id:
                self.canvas.update_item_properties(self.canvas.editing_item_id, {"color": color})

    def on_options_text_continuous_changed(self, checked: bool):
        if self.canvas:
            self.canvas.set_text_defaults(self.current_text_font, self.current_text_size, self.current_text_color, checked)

    def on_options_arc_span_changed(self, value: float):
        self.current_arc_span = value
        if self.canvas:
            self.canvas.current_arc_span = value

    def on_options_arc_radial_line_changed(self, checked: bool):
        self.current_arc_show_radial_line = checked
        if self.canvas:
            self.canvas.current_arc_show_radial_line = checked
