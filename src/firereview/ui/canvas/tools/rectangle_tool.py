from PySide6.QtCore import Qt
from PySide6.QtGui import QPen, QColor, QPolygonF
from PySide6.QtWidgets import QGraphicsPolygonItem
from firereview.services.units import pt_to_canvas_px
from .base_tool import BaseCanvasTool
from ..enums import ToolMode
from ..utils import make_axis_aligned_rect_points


class RectangleTool(BaseCanvasTool):
    """対角2点のドラッグにより軸平行な長方形を描画するツール"""

    MIN_DRAG_SIZE = 5.0

    def mouse_press(self, event, scene):
        if event.button() == Qt.LeftButton:
            if getattr(self.canvas, "temp_rect", None) is not None:
                try:
                    scene.removeItem(self.canvas.temp_rect)
                except RuntimeError:
                    pass
                self.canvas.temp_rect = None
            self.canvas.drag_start = self.canvas.mapToScene(event.pos())
            return True
        return False

    def mouse_move(self, event, scene):
        if self.canvas.drag_start is None:
            return False

        pos = self.canvas.mapToScene(event.pos())
        shift_held = bool(event.modifiers() & Qt.ShiftModifier)
        pts = make_axis_aligned_rect_points(self.canvas.drag_start, pos, shift_held)
        w = abs(pts[1].x() - pts[0].x())
        h = abs(pts[2].y() - pts[1].y())

        if w < self.MIN_DRAG_SIZE or h < self.MIN_DRAG_SIZE:
            if getattr(self.canvas, "temp_rect", None) is not None:
                scene.removeItem(self.canvas.temp_rect)
                self.canvas.temp_rect = None
            return True

        if getattr(self.canvas, "temp_rect", None) is None:
            self.canvas.temp_rect = QGraphicsPolygonItem(QPolygonF(pts))
            pen = QPen(QColor(self.canvas.current_shape_color))
            pen.setWidthF(pt_to_canvas_px(self.canvas.current_shape_line_width))
            self.canvas.temp_rect.setPen(pen)

            fill_opacity = getattr(self.canvas, "current_fill_opacity", 30)
            if fill_opacity <= 0:
                self.canvas.temp_rect.setBrush(Qt.NoBrush)
            else:
                fill_color_str = self.canvas.current_fill_color or self.canvas.current_shape_color
                fill = QColor(fill_color_str)
                fill.setAlpha(round(fill_opacity / 100.0 * 255))
                self.canvas.temp_rect.setBrush(fill)

            scene.addItem(self.canvas.temp_rect)
        else:
            self.canvas.temp_rect.setPolygon(QPolygonF(pts))

        return True

    def mouse_release(self, event, scene):
        if event.button() == Qt.LeftButton and self.canvas.drag_start is not None:
            pos = self.canvas.mapToScene(event.pos())
            shift_held = bool(event.modifiers() & Qt.ShiftModifier)
            pts = make_axis_aligned_rect_points(self.canvas.drag_start, pos, shift_held)
            w = abs(pts[1].x() - pts[0].x())
            h = abs(pts[2].y() - pts[1].y())
            self.canvas.drag_start = None

            if getattr(self.canvas, "temp_rect", None) is not None:
                scene.removeItem(self.canvas.temp_rect)
                self.canvas.temp_rect = None

            if w >= self.MIN_DRAG_SIZE and h >= self.MIN_DRAG_SIZE:
                self.canvas.rectangle_complete.emit(pts)
                self.canvas._finish_tool(
                    ToolMode.DRAW_RECTANGLE_DRAG if self.canvas.continuous_shape else ToolMode.SELECT
                )
            return True
        return False
