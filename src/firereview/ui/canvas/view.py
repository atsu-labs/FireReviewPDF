import math
from PySide6.QtWidgets import (QApplication, QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, 
                                 QGraphicsLineItem, QGraphicsTextItem, QGraphicsEllipseItem, 
                                 QGraphicsPolygonItem, QGraphicsPathItem, QMenu, QGraphicsItem,
                                 QGraphicsRectItem)
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QEvent, QTimer
from PySide6.QtGui import QPainter, QPen, QColor, QPolygonF, QAction, QFont, QPainterPath, QBrush

from firereview.models import (
    DEFAULT_CLOUD_COLOR,
    DEFAULT_MARKER_COLOR,
    DEFAULT_SHAPE_COLOR,
    DEFAULT_TEXT_COLOR,
)
from firereview.services.label_geometry import (
    FALLBACK_LABEL_Y_OFFSET,
    compute_arc_label_ref_pos,
    compute_circle_label_ref_pos,
    compute_line_label_ref_pos,
    compute_polygon_label_ref_pos,
    compute_polyline_label_ref_pos,
)
from firereview.services.units import (
    CANVAS_PX_TO_PT,
    MARKER_CIRCLE_STROKE_PT,
    MARKER_CROSS_STROKE_PT,
    compute_marker_size_pt,
    font_pt_to_pixel_size,
    pt_to_canvas_px,
)
from .items import CustomTextItem, VertexHandleItem, CloudItem, MarkerItem, LegendItem
from .utils import point_to_segment_distance, apply_angle_snap
from .enums import ToolMode

class PDFCanvas(QGraphicsView):
    calibration_points_selected = Signal(QPointF, QPointF)
    polygon_complete = Signal(list) # list of QPointF
    rectangle_complete = Signal(list)  # list of QPointF for drag rectangle tool
    cloud_complete = Signal(list)   # list of QPointF for cloud tool
    polyline_complete = Signal(list)  # list of QPointF for polyline tool
    circle_drag_complete = Signal(QPointF, float)  # center, radius_px
    arc_drag_complete = Signal(QPointF, float, float)  # center, radius_px, drag_angle
    marker_complete = Signal(QPointF)
    legend_complete = Signal(QPointF)

    
    # Selection/Editing signals
    item_selected = Signal(str) # id
    selection_changed = Signal(list) # list of ids
    items_moved = Signal(list, QPointF) # list of ids, delta
    request_delete_multiple = Signal(list) # list of ids
    selection_cleared = Signal()
    item_moved = Signal(str, QPointF) # id, delta
    label_moved = Signal(str, QPointF) # id, delta
    request_delete = Signal(str) # id
    request_copy = Signal(list) # list of ids
    request_cut = Signal(list) # list of ids
    request_paste_at = Signal(QPointF) # scene_pos
    request_reorder = Signal(str, str) # item_id, action ("bring_to_front", "bring_forward", "send_backward", "send_to_back")
    request_tool_change = Signal(int) # next_mode
    zoom_changed = Signal(float)  # 現在のキャンバス拡大率（1.0 = 等倍）
    
    text_editing_finished = Signal(QPointF, str, str, str, int, str) # pos, text, item_id, font_family, font_size, color
    existing_text_edited = Signal(str, str) # item_id, new_text
    
    # Node editing signals
    item_points_updated = Signal(str, list)  # id, list of QPointF
    node_edit_started = Signal(str)          # id
    node_edit_ended = Signal(str)            # id
    label_edit_started = Signal(str)         # id
    label_edit_ended = Signal(str)           # id

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        
        # Performance settings
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        
        # Panning settings
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        
        self.background_item = None
        self.paper_item = None
        self.high_res_paper_item = None
        self.high_res_bg_item = None
        self.bg_opacity = 1.0
        self.tool_mode = ToolMode.NONE

        # 高倍率ズーム時の動的再レンダリング設定 (Issue #42)
        self.base_render_dpi = 150
        self.max_dynamic_dpi = 600
        self.viewport_margin_ratio = 0.25
        self.rerender_debounce_ms = 200
        self.current_high_res_dpi = 0
        self.current_high_res_rect = QRectF()
        self._logical_zoom_ratio = None
        self._high_res_provider = None
        self._rerender_timer = QTimer(self)
        self._rerender_timer.setSingleShot(True)
        self._rerender_timer.setInterval(self.rerender_debounce_ms)
        self._rerender_timer.timeout.connect(self.update_high_res_background)
        
        # Interaction state
        self.temp_points = []
        self.temp_line = None
        self.temp_poly = None
        self.temp_circle = None
        self.temp_arc = None
        self.temp_cloud = None
        self.temp_rect = None
        self.drag_start = None  # For DRAW_CIRCLE_DRAG
        self.current_arc_span = 30.0
        self.current_arc_show_radial_line = False
        
        # Shape default properties (used by drawing tools)
        self.current_shape_color = DEFAULT_SHAPE_COLOR
        self.current_shape_line_width = 1.0
        self.current_fill_color = ""
        self.current_fill_opacity = 30
        self.continuous_shape = False  # Stay in same tool after completing a shape
        
        # Text default properties
        self.current_text_font = "BIZ UDゴシック"
        self.current_text_size = 12
        self.current_text_color = DEFAULT_TEXT_COLOR
        self.continuous_text_input = False
        self.editing_text_item = None

        # 中ボタンパン用の状態管理
        self._mid_pan_active = False
        self._mid_pan_last = None

        # Spaceキー押下中の一時パン状態管理
        self._space_held = False
        self._space_pan_active = False
        self._space_pan_last = None

        # 頂点編集用の状態管理
        self.editing_node_item_id = None
        self.vertex_handles = []
        self.editing_label_item_id = None

        # 個別オブジェクト移動・編集モード用の状態管理
        self.active_edit_mode = False
        self.editing_item_id = None

        self.annotation_items = {}
        self._original_accepted_buttons = {}
        self._can_paste_provider = None

        # Instantiate modular drawing tools
        from .tools import (
            SelectTool, DrawLineTool, PolygonTool, CircleTool, TextTool,
            CalibrationTool, MarkerTool, LegendTool, ArcTool, CloudTool,
            RectangleTool,
        )
        self.tools = {
            ToolMode.SELECT: SelectTool(self),
            ToolMode.DRAW_LINE: DrawLineTool(self),
            ToolMode.DRAW_RECTANGLE_DRAG: RectangleTool(self),
            ToolMode.POLYGON_AREA: PolygonTool(self),
            ToolMode.DRAW_CIRCLE_DRAG: CircleTool(self),
            ToolMode.DRAW_ARC: ArcTool(self),
            ToolMode.DRAW_CLOUD: CloudTool(self),
            ToolMode.TEXT: TextTool(self),
            ToolMode.CALIBRATE: CalibrationTool(self),
            ToolMode.DRAW_MARKER: MarkerTool(self),
            ToolMode.DRAW_LEGEND: LegendTool(self)
        }
        
        self.hover_connection_line = None
        self.scene.installEventFilter(self)
        self.horizontalScrollBar().valueChanged.connect(self._on_viewport_scrolled)
        self.verticalScrollBar().valueChanged.connect(self._on_viewport_scrolled)

    def _is_background_layer_item(self, item) -> bool:
        return item in (
            self.background_item,
            self.paper_item,
            self.high_res_bg_item,
            self.high_res_paper_item,
        )

    def _get_active_tool(self):
        return self.tools.get(self.tool_mode)

    def get_selected_annotation_ids(self) -> list:
        """現在選択されている注釈アイテムのIDリストを順序を維持して返す"""
        selected_set = set()
        extra_ids = []
        for item in self.scene.selectedItems():
            if self._is_background_layer_item(item) or isinstance(item, VertexHandleItem):
                continue
            iid = item.data(0)
            if iid:
                selected_set.add(iid)
                if iid not in self.annotation_items and iid not in extra_ids:
                    extra_ids.append(iid)
        ordered = [iid for iid in self.annotation_items.keys() if iid in selected_set]
        ordered.extend(extra_ids)
        return ordered

    def set_can_paste_provider(self, provider_fn):
        """キャンバス空白右クリック時の貼り付け可否判定コールバックを登録する"""
        self._can_paste_provider = provider_fn

    def get_active_text_editor_item(self):
        """現在テキスト入力フォーカスを持つ CustomTextItem を返す（編集中でなければ None）"""
        if getattr(self, "editing_text_item", None) is not None:
            return self.editing_text_item
        focus_item = self.scene.focusItem() if self.scene else None
        if isinstance(focus_item, CustomTextItem) and bool(
            focus_item.textInteractionFlags() & Qt.TextEditorInteraction
        ):
            return focus_item
        return None

    def select_annotations(self, item_ids: list):
        """指定IDリストの注釈アイテムを選択状態にする"""
        if not self.scene:
            return
        self.scene.clearSelection()
        target_set = set(item_ids or [])
        for iid in item_ids or []:
            item = self.annotation_items.get(iid)
            if item is None:
                for sc_item in self.scene.items():
                    if sc_item.parentItem() is None and sc_item.data(0) == iid:
                        item = sc_item
                        break
            if (
                item is not None
                and item.data(0) in target_set
                and (item.flags() & QGraphicsItem.ItemIsSelectable)
            ):
                item.setSelected(True)
                item.setData(1, item.pos())
        self.viewport().update()

    def set_text_defaults(self, font_family, font_size, color, continuous=False):
        self.current_text_font = font_family
        self.current_text_size = font_size
        self.current_text_color = color
        self.continuous_text_input = continuous

    def set_shape_defaults(self, line_color, line_width, fill_color="", fill_opacity=30):
        self.current_shape_color = line_color
        self.current_shape_line_width = line_width
        self.current_fill_color = fill_color
        self.current_fill_opacity = fill_opacity


    def set_shape_continuous(self, continuous):
        self.continuous_shape = continuous

    def set_tool_mode(self, mode):
        if mode != ToolMode.SELECT:
            self.end_node_editing()
            self.end_label_editing()
        self.tool_mode = mode
        self.temp_points = []
        self._clear_temp_items()

        if mode == ToolMode.SELECT:
            self.setDragMode(QGraphicsView.NoDrag)
            self.setCursor(Qt.ArrowCursor)
            self._set_items_interactive(True)
        elif mode == ToolMode.NONE:
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            self.setCursor(Qt.ArrowCursor)
            self._set_items_interactive(False)
            self.scene.clearSelection()
        else:
            self.setDragMode(QGraphicsView.NoDrag)
            self.setCursor(Qt.CrossCursor)
            self._set_items_interactive(False)
            self.scene.clearSelection()

    def set_active_edit_item(self, item_id, active):
        """特定のオブジェクトのみを編集可能にし、他のオブジェクトを半透明・操作不可にする"""
        if active:
            if self.active_edit_mode and self.editing_item_id != item_id:
                self.set_active_edit_item(self.editing_item_id, False)

        self.end_node_editing()
        self.end_label_editing()

        self.active_edit_mode = active
        self.editing_item_id = item_id if active else None

        if active:
            self._original_accepted_buttons.clear()
            for item in self.scene.items():
                if self._is_background_layer_item(item):
                    continue
                
                iid = item.data(0)
                if iid and item.parentItem() is None:
                    if iid == item_id:
                        item.setEnabled(True)
                        item.setOpacity(1.0)
                        item.setFlag(QGraphicsItem.ItemIsSelectable, True)
                        item.setFlag(QGraphicsItem.ItemIsMovable, True)
                    else:
                        item.setEnabled(True)
                        item.setOpacity(0.25)
                        item.setFlag(QGraphicsItem.ItemIsSelectable, False)
                        item.setFlag(QGraphicsItem.ItemIsMovable, False)
                        
                        self._original_accepted_buttons[item] = item.acceptedMouseButtons()
                        item.setAcceptedMouseButtons(Qt.NoButton)
                        for child in item.childItems():
                            self._original_accepted_buttons[child] = child.acceptedMouseButtons()
                            child.setAcceptedMouseButtons(Qt.NoButton)
        else:
            for item in self.scene.items():
                if self._is_background_layer_item(item):
                    continue
                
                iid = item.data(0)
                if iid and item.parentItem() is None:
                    item.setEnabled(True)
                    item.setOpacity(1.0)
                    interactive = (self.tool_mode == ToolMode.SELECT)
                    item.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
                    item.setFlag(QGraphicsItem.ItemIsMovable, interactive)
            
            for item, buttons in self._original_accepted_buttons.items():
                try:
                    item.setAcceptedMouseButtons(buttons)
                except RuntimeError:
                    pass
            self._original_accepted_buttons.clear()
        self.scene.clearSelection()
        if active:
            target_item = self.annotation_items.get(item_id)
            if target_item:
                target_item.setSelected(True)
                target_item.setData(1, target_item.pos())
        self.viewport().update()

    def _set_items_interactive(self, interactive):
        for item in self.scene.items():
            if self._is_background_layer_item(item):
                continue
            iid = item.data(0)
            if iid:
                allow_item = interactive and (
                    not self.active_edit_mode or iid == self.editing_item_id
                )
                if item.data(3) == "label":
                    is_editing = (self.editing_label_item_id == iid)
                    item.setFlag(QGraphicsItem.ItemIsSelectable, allow_item and is_editing)
                    item.setFlag(QGraphicsItem.ItemIsMovable, allow_item and is_editing)
                else:
                    item.setFlag(QGraphicsItem.ItemIsSelectable, allow_item)
                    is_node_editing = (self.editing_node_item_id == iid)
                    item.setFlag(QGraphicsItem.ItemIsMovable, allow_item and not is_node_editing)

    def _clear_temp_items(self):
        def _safe_remove(item):
            if item:
                try:
                    self.scene.removeItem(item)
                except RuntimeError:
                    pass
            return None

        self.temp_line = _safe_remove(self.temp_line)
        self.temp_poly = _safe_remove(self.temp_poly)
        self.temp_circle = _safe_remove(self.temp_circle)
        self.temp_arc = _safe_remove(self.temp_arc)
        self.temp_cloud = _safe_remove(self.temp_cloud)
        self.temp_rect = _safe_remove(self.temp_rect)
        select_tool = self.tools.get(ToolMode.SELECT) if hasattr(self, "tools") else None
        if select_tool and hasattr(select_tool, "_reset_drag_state"):
            select_tool._reset_drag_state(self.scene)
        self.drag_start = None

    def set_background_opacity(self, opacity: float):
        self.bg_opacity = max(0.1, min(1.0, float(opacity)))
        if self.background_item:
            self.background_item.setOpacity(self.bg_opacity)
        if self.high_res_bg_item:
            self.high_res_bg_item.setOpacity(self.bg_opacity)

    def set_high_res_provider(self, provider_fn):
        """高倍率時のクリップ描画プロバイダ関数 `(clip_rect_scene, target_dpi) -> (QPixmap, QRectF) | None` を登録する"""
        self._high_res_provider = provider_fn

    def _calculate_target_dpi(self) -> int:
        if self._logical_zoom_ratio is not None:
            effective_zoom = self._logical_zoom_ratio
        else:
            effective_zoom = self.transform().m11()

        if effective_zoom <= 1.02:
            return self.base_render_dpi

        target_dpi = int(round(self.base_render_dpi * effective_zoom))
        if target_dpi <= self.base_render_dpi:
            return self.base_render_dpi
        return min(self.max_dynamic_dpi, target_dpi)

    def get_visible_scene_rect(self, margin_ratio: float = None) -> QRectF:
        """現在のビューポート表示領域（＋指定比率の周囲余白）をシーン座標系で返し、ページ領域でクリップする"""
        if not self.background_item:
            return QRectF()
        if margin_ratio is None:
            margin_ratio = self.viewport_margin_ratio

        vp_rect = self.viewport().rect()
        if vp_rect.isEmpty():
            return QRectF()

        visible_scene = self.mapToScene(vp_rect).boundingRect()
        if margin_ratio > 0:
            dx = visible_scene.width() * margin_ratio
            dy = visible_scene.height() * margin_ratio
            visible_scene = visible_scene.adjusted(-dx, -dy, dx, dy)

        page_rect = self.background_item.boundingRect()
        return visible_scene.intersected(page_rect)

    def clear_high_res_background(self):
        """高解像度パッチ（およびその白マスク下地）を破棄してベース150 DPI画像のみに戻す"""
        if self.high_res_bg_item:
            try:
                self.scene.removeItem(self.high_res_bg_item)
            except RuntimeError:
                pass
            self.high_res_bg_item = None

        if self.high_res_paper_item:
            try:
                self.scene.removeItem(self.high_res_paper_item)
            except RuntimeError:
                pass
            self.high_res_paper_item = None

        self.current_high_res_dpi = 0
        self.current_high_res_rect = QRectF()

    def _schedule_high_res_update(self):
        """ズーム・パン・リサイズに応じた高解像度再描画をスケジュール（等倍以下への縮小時は即時破棄）"""
        if not self.background_item or not self._high_res_provider:
            return
        target_dpi = self._calculate_target_dpi()
        if target_dpi <= self.base_render_dpi:
            self._rerender_timer.stop()
            self.clear_high_res_background()
            return
        self._rerender_timer.start(self.rerender_debounce_ms)

    def update_high_res_background(self) -> bool:
        """現在のビューポート領域を高解像度でラスタライズし、ベース画像の上に重ねて更新する"""
        if not self.background_item or not self._high_res_provider:
            return False

        target_dpi = self._calculate_target_dpi()
        if target_dpi <= self.base_render_dpi:
            self.clear_high_res_background()
            return False

        clip_rect = self.get_visible_scene_rect(margin_ratio=self.viewport_margin_ratio)
        if clip_rect.isEmpty() or clip_rect.width() <= 0 or clip_rect.height() <= 0:
            return False

        res = self._high_res_provider(clip_rect, target_dpi)
        if not res:
            return False

        high_res_pixmap, actual_scene_rect = res
        if not high_res_pixmap or high_res_pixmap.isNull() or actual_scene_rect.isEmpty():
            return False

        # 半透明背景時（bg_opacity < 1.0）にベース画像と二重合成されて濃くなるのを防ぐ白下地マスク
        if self.high_res_paper_item is None:
            self.high_res_paper_item = QGraphicsRectItem()
            self.high_res_paper_item.setBrush(QBrush(Qt.white))
            self.high_res_paper_item.setPen(QPen(Qt.NoPen))
            self.high_res_paper_item.setZValue(-0.9)
            self.high_res_paper_item.setFlag(QGraphicsItem.ItemIsSelectable, False)
            self.high_res_paper_item.setFlag(QGraphicsItem.ItemIsMovable, False)
            self.high_res_paper_item.setAcceptedMouseButtons(Qt.NoButton)
            self.scene.addItem(self.high_res_paper_item)
        self.high_res_paper_item.setRect(actual_scene_rect)

        if self.high_res_bg_item is None:
            self.high_res_bg_item = QGraphicsPixmapItem()
            self.high_res_bg_item.setZValue(-0.8)
            self.high_res_bg_item.setTransformationMode(Qt.SmoothTransformation)
            self.high_res_bg_item.setFlag(QGraphicsItem.ItemIsSelectable, False)
            self.high_res_bg_item.setFlag(QGraphicsItem.ItemIsMovable, False)
            self.high_res_bg_item.setAcceptedMouseButtons(Qt.NoButton)
            self.scene.addItem(self.high_res_bg_item)

        self.high_res_bg_item.setPixmap(high_res_pixmap)
        self.high_res_bg_item.setPos(actual_scene_rect.topLeft())
        scale_factor = actual_scene_rect.width() / float(high_res_pixmap.width())
        self.high_res_bg_item.setScale(scale_factor)
        self.high_res_bg_item.setOpacity(self.bg_opacity)

        self.current_high_res_dpi = target_dpi
        self.current_high_res_rect = QRectF(actual_scene_rect)
        self.viewport().update()
        return True

    def _on_viewport_scrolled(self, _value=0):
        if self._calculate_target_dpi() > self.base_render_dpi:
            self._schedule_high_res_update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._calculate_target_dpi() > self.base_render_dpi:
            self._schedule_high_res_update()

    def set_page_image(self, pixmap):
        self._rerender_timer.stop()
        self.temp_line = None
        self.temp_poly = None
        self.temp_circle = None
        self.temp_arc = None
        self.temp_cloud = None
        self.temp_rect = None
        self.drag_start = None
        self.high_res_paper_item = None
        self.high_res_bg_item = None
        self.current_high_res_dpi = 0
        self.current_high_res_rect = QRectF()
        self.annotation_items.clear()
        select_tool = self.tools.get(ToolMode.SELECT) if hasattr(self, "tools") else None
        if select_tool and hasattr(select_tool, "_reset_drag_state"):
            select_tool.rubberband_item = None
            select_tool._reset_drag_state(None)
        self.scene.clear()


        # 白色の用紙背景アイテム（PDF透明度調整時に黒ずまず白く淡色化させる）
        rect = QRectF(pixmap.rect())
        self.paper_item = QGraphicsRectItem(rect)
        self.paper_item.setBrush(QBrush(Qt.white))
        self.paper_item.setPen(QPen(Qt.NoPen))
        self.paper_item.setZValue(-2)
        self.paper_item.setFlag(QGraphicsItem.ItemIsSelectable, False)
        self.paper_item.setFlag(QGraphicsItem.ItemIsMovable, False)
        self.paper_item.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(self.paper_item)

        self.background_item = QGraphicsPixmapItem(pixmap)
        self.background_item.setZValue(-1)
        self.background_item.setOpacity(self.bg_opacity)
        self.scene.addItem(self.background_item)
        self.scene.setSceneRect(self.background_item.boundingRect())

        if self._calculate_target_dpi() > self.base_render_dpi:
            self._schedule_high_res_update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            zoom_in_factor = 1.25
            zoom_out_factor = 1 / zoom_in_factor
            zoom_factor = zoom_in_factor if event.angleDelta().y() > 0 else zoom_out_factor
            if self._logical_zoom_ratio is not None:
                self._logical_zoom_ratio *= zoom_factor
            self.scale(zoom_factor, zoom_factor)
            self._emit_zoom_changed()
            self._schedule_high_res_update()
        elif event.modifiers() & Qt.ShiftModifier:
            delta = event.angleDelta().y()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta)
        else:
            super().wheelEvent(event)

    def _emit_zoom_changed(self):
        current_zoom = self.transform().m11()
        if current_zoom <= 0:
            self.zoom_changed.emit(0.0)
            return
        self.zoom_changed.emit(current_zoom)

    def drawForeground(self, painter, rect):
        for item in self.scene.selectedItems():
            if self._is_background_layer_item(item):
                continue
            painter.save()
            painter.setPen(QPen(QColor(255, 255, 255), 1, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            
            # Map item's local bounding rect via sceneTransform() to accurately handle ItemIgnoresTransformations
            transform = item.sceneTransform()
            local_rect = item.boundingRect()
            scene_poly = transform.map(QPolygonF(local_rect))
            br = scene_poly.boundingRect()
            
            painter.drawRect(br.adjusted(-2, -2, 2, 2))
            
            painter.setBrush(QColor(124, 77, 255))
            painter.setPen(Qt.NoPen)
            s = 6 / self.transform().m11()
            for p in [br.topLeft(), br.topRight(), br.bottomLeft(), br.bottomRight()]:
                painter.drawRect(QRectF(p.x() - s/2, p.y() - s/2, s, s))
            painter.restore()
        super().drawForeground(painter, rect)

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._mid_pan_active = True
            self._mid_pan_last = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        # Space押下時の一時パン
        if getattr(self, '_space_held', False) and event.button() == Qt.LeftButton:
            self._space_pan_active = True
            self._space_pan_last = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        # ★最優先: 個別オブジェクト編集モード中のガード＆貫通処理★
        if self.active_edit_mode:
            pos = self.mapToScene(event.pos())
            items_at_pos = self.scene.items(pos, Qt.IntersectsItemShape, Qt.DescendingOrder, self.transform())

            if event.button() == Qt.LeftButton:
                focus_item = self.scene.focusItem()
                if isinstance(focus_item, CustomTextItem) and focus_item not in items_at_pos:
                    focus_item.clearFocus()

                if self.editing_label_item_id:
                    target_label = None
                    for item_at_pos in items_at_pos:
                        cur = item_at_pos
                        while cur:
                            if (
                                isinstance(cur, CustomTextItem)
                                and cur.data(3) == "label"
                                and cur.data(0) == self.editing_label_item_id
                            ):
                                target_label = cur
                                break
                            cur = cur.parentItem()
                        if target_label is not None:
                            break

                    if target_label is not None:
                        if target_label.textInteractionFlags() & Qt.TextEditorInteraction:
                            super().mousePressEvent(event)
                            return
                        tool = self._get_active_tool()
                        if tool and hasattr(tool, "begin_item_drag"):
                            tool.begin_item_drag(target_label, self.scene, pos)
                        else:
                            self.scene.clearSelection()
                            target_label.setSelected(True)
                            target_label.setData(1, target_label.pos())
                            super().mousePressEvent(event)
                        event.accept()
                        return

                    self.end_label_editing()
                    event.accept()
                    return

                if self.editing_node_item_id:
                    clicked_handle = next(
                        (it for it in items_at_pos if isinstance(it, VertexHandleItem)),
                        None,
                    )
                    if clicked_handle is not None:
                        super().mousePressEvent(event)
                        return

                    is_edit_target = False
                    for item_at_pos in items_at_pos:
                        cur = item_at_pos
                        while cur:
                            if cur.data(0) == self.editing_node_item_id:
                                is_edit_target = True
                                break
                            cur = cur.parentItem()
                        if is_edit_target:
                            break

                    if not is_edit_target:
                        target_item = self.annotation_items.get(self.editing_node_item_id)
                        if target_item:
                            best_idx, _, _ = self._find_closest_edge(target_item, pos)
                            if best_idx != -1:
                                is_edit_target = True

                    if is_edit_target:
                        event.accept()
                        return

                    self.end_node_editing()
                    event.accept()
                    return

                clicked_edit_item = False
                for item_at_pos in items_at_pos:
                    temp_item = item_at_pos
                    while temp_item:
                        if temp_item.data(0) == self.editing_item_id:
                            clicked_edit_item = True
                            break
                        temp_item = temp_item.parentItem()
                    if clicked_edit_item:
                        break

                if clicked_edit_item:
                    target_item = self.annotation_items.get(self.editing_item_id)
                    if target_item:
                        if (
                            isinstance(target_item, CustomTextItem)
                            and (target_item.textInteractionFlags() & Qt.TextEditorInteraction)
                        ):
                            super().mousePressEvent(event)
                            return
                        was_selected = target_item.isSelected()
                        tool = self._get_active_tool()
                        if tool and hasattr(tool, "begin_item_drag"):
                            tool.begin_item_drag(target_item, self.scene, pos)
                        else:
                            self.scene.clearSelection()
                            target_item.setSelected(True)
                            target_item.setData(1, target_item.pos())
                            super().mousePressEvent(event)
                        if not was_selected:
                            self.item_selected.emit(self.editing_item_id)
                    event.accept()
                else:
                    event.accept()
                return
            elif event.button() == Qt.RightButton:
                if self.editing_node_item_id:
                    handle_item = next(
                        (it for it in items_at_pos if isinstance(it, VertexHandleItem)),
                        None,
                    )
                    if handle_item is not None:
                        self._show_vertex_context_menu(event.globalPosition().toPoint(), handle_item)
                        event.accept()
                        return

                    target_item = self.annotation_items.get(self.editing_node_item_id)
                    if target_item:
                        best_idx, best_proj, _ = self._find_closest_edge(target_item, pos)
                        if best_idx != -1:
                            self._show_edge_context_menu(
                                event.globalPosition().toPoint(), target_item, best_idx, best_proj
                            )
                            event.accept()
                            return

                    self._show_edit_exit_context_menu(event.globalPosition().toPoint())
                    event.accept()
                    return

                if self.editing_label_item_id:
                    hit_label = False
                    for item_at_pos in items_at_pos:
                        cur = item_at_pos
                        while cur:
                            if (
                                isinstance(cur, CustomTextItem)
                                and cur.data(3) == "label"
                                and cur.data(0) == self.editing_label_item_id
                            ):
                                hit_label = True
                                break
                            cur = cur.parentItem()
                        if hit_label:
                            break

                    if hit_label:
                        self._show_object_context_menu(event.globalPosition().toPoint(), self.editing_item_id)
                    else:
                        self.end_label_editing()
                    event.accept()
                    return

                clicked_edit_item = False
                for item_at_pos in items_at_pos:
                    temp_item = item_at_pos
                    while temp_item:
                        if temp_item.data(0) == self.editing_item_id:
                            clicked_edit_item = True
                            break
                        temp_item = temp_item.parentItem()
                    if clicked_edit_item:
                        break

                if clicked_edit_item:
                    self._show_object_context_menu(event.globalPosition().toPoint(), self.editing_item_id)
                event.accept()
                return

        # Delegate event handling to current tool
        tool = self._get_active_tool()
        if tool and tool.mouse_press(event, self.scene):
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, '_space_pan_active', False):
            delta = event.pos() - self._space_pan_last
            self._space_pan_last = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        if self._mid_pan_active:
            delta = event.pos() - self._mid_pan_last
            self._mid_pan_last = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        tool = self._get_active_tool()
        if tool and tool.mouse_move(event, self.scene):
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, '_space_pan_active', False) and event.button() == Qt.LeftButton:
            self._space_pan_active = False
            self._space_pan_last = None
            if getattr(self, '_space_held', False):
                self.setCursor(Qt.OpenHandCursor)
            else:
                self._update_cursor_for_tool()
            event.accept()
            return

        if event.button() == Qt.MiddleButton and self._mid_pan_active:
            self._mid_pan_active = False
            self._mid_pan_last = None
            self._update_cursor_for_tool()
            event.accept()
            return

        tool = self._get_active_tool()
        if tool and tool.mouse_release(event, self.scene):
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def _update_cursor_for_tool(self):
        if self.tool_mode in [ToolMode.SELECT, ToolMode.NONE]:
            self.setCursor(Qt.ArrowCursor)
        else:
            self.setCursor(Qt.CrossCursor)

    def zoom_in(self, factor=1.25):
        """キャンバス表示倍率を段階的に拡大する"""
        if self._logical_zoom_ratio is not None:
            self._logical_zoom_ratio *= factor
        self.scale(factor, factor)
        self._emit_zoom_changed()
        self._schedule_high_res_update()

    def zoom_out(self, factor=1.25):
        """キャンバス表示倍率を段階的に縮小する"""
        if self._logical_zoom_ratio is not None:
            self._logical_zoom_ratio /= factor
        self.scale(1.0 / factor, 1.0 / factor)
        self._emit_zoom_changed()
        self._schedule_high_res_update()

    def mouseDoubleClickEvent(self, event):
        tool = self._get_active_tool()
        if tool and tool.double_click(event, self.scene):
            return

        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        # 1. Spaceキー押下中の一時パン（テキスト入力中以外）
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            if self.get_active_text_editor_item() is None:
                self._space_held = True
                self.setCursor(Qt.OpenHandCursor)
                event.accept()
                return

        # 2. Escape（多段階キャンセル）
        if event.key() == Qt.Key_Escape:
            # (1) 頂点編集（ノード編集）中
            if getattr(self, "editing_node_item_id", None):
                self.end_node_editing()
                event.accept()
                return

            # (2) テキスト編集中（新規インライン編集／既存注釈のインプレース編集）
            if getattr(self, "editing_text_item", None):
                self.scene.removeItem(self.editing_text_item)
                self.editing_text_item = None
                event.accept()
                return

            active_text_editor = self.get_active_text_editor_item()
            if active_text_editor is not None:
                active_text_editor.cancel_editing()
                event.accept()
                return

            # (3) ラベル移動中
            if getattr(self, "editing_label_item_id", None):
                self.end_label_editing()
                event.accept()
                return

            # (4) 作図途中（ポリライン・多角形の頂点配置中やドラッグ中など）
            has_temp_points = bool(hasattr(self, "temp_points") and len(self.temp_points) > 0)
            has_drag = bool(getattr(self, "drag_start", None) is not None)
            if has_temp_points or has_drag:
                self._clear_temp_items()
                self.temp_points = []
                self.drag_start = None
                self.viewport().update()
                event.accept()
                return

            # (5) オブジェクト選択中なら選択解除（個別編集モード中は対象選択を維持）
            if not self.active_edit_mode and self.scene.selectedItems():
                self.scene.clearSelection()
                self.selection_cleared.emit()
                self.selection_changed.emit([])
                event.accept()
                return

            # (6) 描画ツール選択中なら選択ツールへ復帰
            if self.tool_mode != ToolMode.SELECT:
                self._finish_tool(ToolMode.SELECT)
                event.accept()
                return

        # 3. Delete / Backspace によるオブジェクト削除
        elif event.key() in [Qt.Key_Delete, Qt.Key_Backspace]:
            # テキスト編集中（新規入力・既存注釈のインプレース編集のいずれも）は
            # エディタへキーを渡し、注釈オブジェクトを削除しない (#94)
            if self.get_active_text_editor_item() is not None:
                super().keyPressEvent(event)
                return

            if getattr(self, "editing_node_item_id", None):
                selected = self.scene.selectedItems()
                for sel in selected:
                    if isinstance(sel, VertexHandleItem):
                        self.on_vertex_double_clicked(sel.parent_item, sel.index)
                        event.accept()
                        return

            selected_items = [item for item in self.scene.selectedItems() if not self._is_background_layer_item(item)]
            if selected_items:
                ids_to_delete = []
                for item in selected_items:
                    item_id = item.data(0)
                    if item_id and item_id not in ids_to_delete:
                        ids_to_delete.append(item_id)
                if len(ids_to_delete) > 1:
                    self.request_delete_multiple.emit(ids_to_delete)
                elif len(ids_to_delete) == 1:
                    self.request_delete.emit(ids_to_delete[0])
                event.accept()
                return

        # 4. 主要ツールのシングルキー切替（修飾キーなし＆テキスト入力中・個別編集モード以外）
        #    既存注釈のインプレース編集中も文字入力を優先する (#94)
        if (
            event.modifiers() == Qt.NoModifier
            and self.get_active_text_editor_item() is None
            and not self.active_edit_mode
        ):
            key_map = {
                Qt.Key_V: ToolMode.SELECT,
                Qt.Key_H: ToolMode.NONE,  # パン
                Qt.Key_L: ToolMode.DRAW_LINE,
                Qt.Key_R: ToolMode.DRAW_RECTANGLE_DRAG,
                Qt.Key_P: ToolMode.POLYGON_AREA,
                Qt.Key_C: ToolMode.DRAW_CIRCLE_DRAG,
                Qt.Key_K: ToolMode.DRAW_CLOUD,
                Qt.Key_T: ToolMode.TEXT,
                Qt.Key_M: ToolMode.DRAW_MARKER,
            }

            if event.key() in key_map:
                self.request_tool_change.emit(key_map[event.key()])
                event.accept()
                return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            if getattr(self, '_space_held', False):
                self._space_held = False
                self._space_pan_active = False
                self._space_pan_last = None
                self._update_cursor_for_tool()
                event.accept()
                return
        super().keyReleaseEvent(event)

    def _start_inline_text_editing(self, pos):
        if self.editing_text_item:
            self.scene.removeItem(self.editing_text_item)
            self.editing_text_item = None
            
        self.editing_text_item = CustomTextItem("")
        self.editing_text_item.setPos(pos)
        self.editing_text_item.setZValue(100)  # マーカー(50)・凡例(40)より前面に表示 (#93)
        self.editing_text_item.setDefaultTextColor(QColor(self.current_text_color))
        font = QFont(self.current_text_font)
        font.setPixelSize(font_pt_to_pixel_size(self.current_text_size))
        self.editing_text_item.setFont(font)
        
        self.scene.addItem(self.editing_text_item)
        self.setFocus()
        self.editing_text_item.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.editing_text_item.setFocus()
        
        self.editing_text_item.editing_finished.connect(self._on_inline_text_finished)

    def _on_inline_text_finished(self, text):
        if self.editing_text_item:
            pos = self.editing_text_item.pos()
            self.scene.removeItem(self.editing_text_item)
            self.editing_text_item = None
            
            if text.strip():
                self.text_editing_finished.emit(pos, text, "", self.current_text_font, self.current_text_size, self.current_text_color)
                
        if not self.continuous_text_input:
            self._finish_tool(ToolMode.SELECT)

    def _finish_tool(self, next_mode=ToolMode.NONE):
        self._clear_temp_items()
        self.temp_points = []
        self.request_tool_change.emit(next_mode)

    # === Annotation rendering API methods ===

    def add_line_annotation(self, p1, p2, text="", color="red", item_id=None, font_family="BIZ UDゴシック", font_size=12, line_width=1.0, stroke_opacity=100, label_offset=None):
        line = QGraphicsLineItem(p1.x(), p1.y(), p2.x(), p2.y())
        line.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        line.setPen(pen)
        if item_id: 
            line.setData(0, item_id)
            line.setData(1, QPointF(0,0))
            interactive = (self.tool_mode == ToolMode.SELECT)
            line.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            line.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        self.scene.addItem(line)
        
        offset = QPointF(label_offset[0], label_offset[1]) if label_offset else QPointF(0, 0)
        ref_pos = self._get_shape_ref_pos(line)
        txt_item = self._add_text_item(text, ref_pos.x() + offset.x(), ref_pos.y() + offset.y(), color, font_family, font_size)
        if txt_item:
            txt_item.setParentItem(line)
            txt_item.label_offset = offset
            txt_item.setData(0, item_id)
            txt_item.setData(1, txt_item.pos())
            txt_item.setData(3, "label")
            interactive = (self.tool_mode == ToolMode.SELECT)
            is_editing = (self.editing_label_item_id == item_id)
            txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
            txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
            
        if item_id:
            self.annotation_items[item_id] = line

    def add_polyline_annotation(self, points, text="", color=DEFAULT_SHAPE_COLOR, item_id=None, font_family="BIZ UDゴシック", font_size=12, line_width=1.0, stroke_opacity=100, start_marker="", end_marker="", label_offset=None):
        if not points:
            return
        path = QPainterPath()
        path.moveTo(points[0])
        for pt in points[1:]:
            path.lineTo(pt)
        item = QGraphicsPathItem(path)
        item.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        item.setPen(pen)
        item.setBrush(Qt.NoBrush)
        if item_id:
            item.setData(0, item_id)
            item.setData(1, QPointF(0, 0))
            interactive = (self.tool_mode == ToolMode.SELECT)
            item.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            item.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        item.setData(11, start_marker or "")
        item.setData(12, end_marker or "")
        self.scene.addItem(item)

        if len(points) >= 2:
            if start_marker:
                self._draw_endpoint_marker(item, points[0], points[1], start_marker, color, line_width=line_width)
            if end_marker:
                self._draw_endpoint_marker(item, points[-1], points[-2], end_marker, color, line_width=line_width)

        if text:
            offset = QPointF(label_offset[0], label_offset[1]) if label_offset else QPointF(0, 0)
            ref_pos = self._get_shape_ref_pos(item)
            txt_item = self._add_text_item(text, ref_pos.x() + offset.x(), ref_pos.y() + offset.y(), color, font_family, font_size)
            if txt_item:
                txt_item.setParentItem(item)
                txt_item.label_offset = offset
                txt_item.setData(0, item_id)
                txt_item.setData(1, txt_item.pos())
                txt_item.setData(3, "label")
                interactive = (self.tool_mode == ToolMode.SELECT)
                is_editing = (self.editing_label_item_id == item_id)
                txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
                txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
                
        if item_id:
            self.annotation_items[item_id] = item

    def add_polygon_annotation(self, points, text="", color="blue", item_id=None, font_family="BIZ UDゴシック", font_size=12, line_width=1.0, stroke_opacity=100, fill_opacity=30, fill_color="", label_offset=None):
        poly = QGraphicsPolygonItem(QPolygonF(points))
        poly.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        poly.setPen(pen)
        if fill_opacity == 0:
            poly.setBrush(Qt.NoBrush)
        else:
            fill_base = QColor(fill_color) if fill_color else QColor(color)
            fill_base.setAlpha(round(fill_opacity / 100.0 * 255))
            poly.setBrush(fill_base)
        if item_id: 
            poly.setData(0, item_id)
            poly.setData(1, QPointF(0,0))
            interactive = (self.tool_mode == ToolMode.SELECT)
            poly.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            poly.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        self.scene.addItem(poly)
        
        offset = QPointF(label_offset[0], label_offset[1]) if label_offset else QPointF(0, 0)
        ref_pos = self._get_shape_ref_pos(poly)
        txt_item = (
            self._add_text_item(text, ref_pos.x() + offset.x(), ref_pos.y() + offset.y(), color, font_family, font_size)
            if ref_pos is not None
            else None
        )
        if txt_item:
            txt_item.setParentItem(poly)
            txt_item.label_offset = offset
            txt_item.setData(0, item_id)
            txt_item.setData(1, txt_item.pos())
            txt_item.setData(3, "label")
            interactive = (self.tool_mode == ToolMode.SELECT)
            is_editing = (self.editing_label_item_id == item_id)
            txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
            txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
            
        if item_id:
            self.annotation_items[item_id] = poly

    def add_cloud_annotation(self, points, color=DEFAULT_CLOUD_COLOR, item_id=None, line_width=1.0, stroke_opacity=100, fill_opacity=0, fill_color=""):
        if not points or len(points) < 3:
            return
        cloud = CloudItem(points)
        cloud.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        cloud.setPen(pen)
        if fill_opacity == 0:
            cloud.setBrush(Qt.NoBrush)
        else:
            fill_base = QColor(fill_color) if fill_color else QColor(color)
            fill_base.setAlpha(round(fill_opacity / 100.0 * 255))
            cloud.setBrush(fill_base)
        if item_id:
            cloud.setData(0, item_id)
            cloud.setData(1, QPointF(0, 0))
            interactive = (self.tool_mode == ToolMode.SELECT)
            cloud.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            cloud.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        self.scene.addItem(cloud)
        if item_id:
            self.annotation_items[item_id] = cloud


    def add_circle_annotation(self, center, radius_px, text="", color="green", item_id=None, font_family="BIZ UDゴシック", font_size=12, line_width=1.0, stroke_opacity=100, fill_opacity=30, fill_color="", center_marker="", label_offset=None):
        circle = QGraphicsEllipseItem(center.x() - radius_px, center.y() - radius_px, radius_px * 2, radius_px * 2)
        circle.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        circle.setPen(pen)
        if fill_opacity == 0:
            circle.setBrush(Qt.NoBrush)
        else:
            fill_base = QColor(fill_color) if fill_color else QColor(color)
            fill_base.setAlpha(round(fill_opacity / 100.0 * 255))
            circle.setBrush(fill_base)
        if item_id: 
            circle.setData(0, item_id)
            circle.setData(1, QPointF(0,0))
            interactive = (self.tool_mode == ToolMode.SELECT)
            circle.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            circle.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        circle.setData(10, center_marker or "")
        self.scene.addItem(circle)

        if center_marker:
            cx, cy = center.x(), center.y()
            self._draw_center_marker(circle, cx, cy, center_marker, color, line_width=line_width)
        
        offset = QPointF(label_offset[0], label_offset[1]) if label_offset else QPointF(0, 0)
        ref_pos = self._get_shape_ref_pos(circle)
        txt_item = self._add_text_item(text, ref_pos.x() + offset.x(), ref_pos.y() + offset.y(), color, font_family, font_size)
        if txt_item:
            txt_item.setParentItem(circle)
            txt_item.label_offset = offset
            txt_item.setData(0, item_id)
            txt_item.setData(1, txt_item.pos())
            txt_item.setData(3, "label")
            interactive = (self.tool_mode == ToolMode.SELECT)
            is_editing = (self.editing_label_item_id == item_id)
            txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
            txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
            
        if item_id:
            self.annotation_items[item_id] = circle

    def add_arc_annotation(self, center, radius_px, drag_angle, arc_span, text="", color="green", item_id=None, font_family="BIZ UDゴシック", font_size=12, line_width=1.0, stroke_opacity=100, center_marker="", show_radial_line=False, label_offset=None):
        path = QPainterPath()
        rect = QRectF(center.x() - radius_px, center.y() - radius_px, radius_px * 2, radius_px * 2)
        start_angle = -drag_angle - arc_span / 2.0
        path.arcMoveTo(rect, start_angle)
        path.arcTo(rect, start_angle, arc_span)
        
        if show_radial_line:
            path.moveTo(center)
            mid_rad = math.radians(drag_angle)
            mid_pt = QPointF(center.x() + radius_px * math.cos(mid_rad),
                             center.y() + radius_px * math.sin(mid_rad))
            path.lineTo(mid_pt)
            
        item = QGraphicsPathItem(path)
        item.setAcceptHoverEvents(True)
        stroke_c = QColor(color)
        stroke_c.setAlpha(round(stroke_opacity / 100.0 * 255))
        pen = QPen(stroke_c)
        pen.setWidthF(pt_to_canvas_px(line_width))
        item.setPen(pen)
        item.setBrush(Qt.NoBrush)
        
        if item_id:
            item.setData(0, item_id)
            item.setData(1, QPointF(0, 0))
            item.setData(4, "arc")
            item.setData(5, center)
            item.setData(6, radius_px)
            item.setData(7, drag_angle)
            item.setData(8, arc_span)
            item.setData(9, show_radial_line)
            item.setData(10, center_marker)
            interactive = (self.tool_mode == ToolMode.SELECT)
            item.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
            item.setFlag(QGraphicsItem.ItemIsMovable, interactive)
            
        self.scene.addItem(item)
        
        if center_marker:
            cx, cy = center.x(), center.y()
            self._draw_center_marker(item, cx, cy, center_marker, color, line_width=line_width)
            
        offset = QPointF(label_offset[0], label_offset[1]) if label_offset else QPointF(0, 0)
        ref_pos = self._get_shape_ref_pos(item) if item_id else None
        if ref_pos is None:
            ref_x, ref_y = compute_arc_label_ref_pos(center.x(), center.y(), radius_px, drag_angle)
            ref_pos = QPointF(ref_x, ref_y)
        txt_item = self._add_text_item(text, ref_pos.x() + offset.x(), ref_pos.y() + offset.y(), color, font_family, font_size)
        if txt_item:
            txt_item.setParentItem(item)
            txt_item.label_offset = offset
            txt_item.setData(0, item_id)
            txt_item.setData(1, txt_item.pos())
            txt_item.setData(3, "label")
            interactive = (self.tool_mode == ToolMode.SELECT)
            is_editing = (self.editing_label_item_id == item_id)
            txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
            txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
                
        if item_id:
            self.annotation_items[item_id] = item

    def _draw_center_marker(self, parent, cx, cy, marker_type, color, size=None, line_width=1.0):
        marker_size_px = size if size is not None else pt_to_canvas_px(compute_marker_size_pt(line_width))
        if marker_type == "circle":
            s = marker_size_px / 2
            item = QGraphicsEllipseItem(cx - s, cy - s, marker_size_px, marker_size_px, parent)
            pen = QPen(QColor(color))
            pen.setWidthF(pt_to_canvas_px(MARKER_CIRCLE_STROKE_PT))
            item.setPen(pen)
            item.setBrush(QColor(color))
            item.setData(2, "marker")
        elif marker_type == "cross":
            s = marker_size_px / 2
            path = QPainterPath()
            path.moveTo(cx - s, cy)
            path.lineTo(cx + s, cy)
            path.moveTo(cx, cy - s)
            path.lineTo(cx, cy + s)
            item = QGraphicsPathItem(path, parent)
            pen = QPen(QColor(color))
            pen.setWidthF(pt_to_canvas_px(MARKER_CROSS_STROKE_PT))
            item.setPen(pen)
            item.setData(2, "marker")
        elif marker_type == "x":
            s = marker_size_px / 2
            path = QPainterPath()
            path.moveTo(cx - s, cy - s)
            path.lineTo(cx + s, cy + s)
            path.moveTo(cx + s, cy - s)
            path.lineTo(cx - s, cy + s)
            item = QGraphicsPathItem(path, parent)
            pen = QPen(QColor(color))
            pen.setWidthF(pt_to_canvas_px(MARKER_CROSS_STROKE_PT))
            item.setPen(pen)
            item.setData(2, "marker")
        else:
            return

    def _draw_endpoint_marker(self, parent, point, neighbor, marker_type, color, size=None, line_width=1.0):
        marker_size_px = size if size is not None else pt_to_canvas_px(compute_marker_size_pt(line_width))
        px, py = point.x(), point.y()
        if marker_type == "circle":
            s = marker_size_px / 2
            item = QGraphicsEllipseItem(px - s, py - s, marker_size_px, marker_size_px, parent)
            pen = QPen(QColor(color))
            pen.setWidthF(pt_to_canvas_px(MARKER_CIRCLE_STROKE_PT))
            item.setPen(pen)
            item.setBrush(QColor(color))
            item.setData(2, "marker")
        elif marker_type == "arrow":
            dx = px - neighbor.x()
            dy = py - neighbor.y()
            length = math.sqrt(dx * dx + dy * dy)
            if length == 0:
                return
            dx /= length
            dy /= length
            perp_x, perp_y = -dy, dx
            bx = px - dx * marker_size_px
            by = py - dy * marker_size_px
            wing1 = QPointF(bx + perp_x * marker_size_px * 0.45, by + perp_y * marker_size_px * 0.45)
            wing2 = QPointF(bx - perp_x * marker_size_px * 0.45, by - perp_y * marker_size_px * 0.45)
            path = QPainterPath()
            path.moveTo(wing1)
            path.lineTo(QPointF(px, py))
            path.lineTo(wing2)
            path.closeSubpath()
            item = QGraphicsPathItem(path, parent)
            pen = QPen(Qt.NoPen)
            item.setPen(pen)
            item.setBrush(QColor(color))
            item.setData(2, "marker")

    def _refresh_polyline_endpoint_markers(self, item, start_marker_type=None, end_marker_type=None):
        """折れ線アイテムの子要素である始点・終点マーカーを現在のパスに合わせて再生成する"""
        if not isinstance(item, QGraphicsPathItem) or item.data(4) == "arc" or isinstance(item, CloudItem):
            return
        start_type = (item.data(11) or "") if start_marker_type is None else (start_marker_type or "")
        end_type = (item.data(12) or "") if end_marker_type is None else (end_marker_type or "")
        for child in list(item.childItems()):
            if child.data(2) == "marker":
                child.setParentItem(None)
                self.scene.removeItem(child)
        if not (start_type or end_type):
            return
        path = item.path()
        n = path.elementCount()
        if n < 2:
            return
        color_str = item.pen().color().name() if hasattr(item, "pen") else DEFAULT_SHAPE_COLOR
        current_lw_pt = item.pen().widthF() * CANVAS_PX_TO_PT if hasattr(item, "pen") else 1.0
        e0 = path.elementAt(0)
        e1 = path.elementAt(1)
        en = path.elementAt(n - 1)
        en1 = path.elementAt(n - 2)
        if start_type:
            self._draw_endpoint_marker(
                item,
                QPointF(e0.x, e0.y),
                QPointF(e1.x, e1.y),
                start_type,
                color_str,
                line_width=current_lw_pt,
            )
        if end_type:
            self._draw_endpoint_marker(
                item,
                QPointF(en.x, en.y),
                QPointF(en1.x, en1.y),
                end_type,
                color_str,
                line_width=current_lw_pt,
            )

    def add_text_annotation(self, pos, text, color="black", item_id=None, font_family="BIZ UDゴシック", font_size=12, stroke_opacity=100,
                            has_border=False, border_color=DEFAULT_TEXT_COLOR, border_width=1.0, has_leader=False, leader_end_point=None):
        txt_item = self._add_text_item(text, pos.x(), pos.y(), color, font_family, font_size)
        if txt_item:
            txt_item.setOpacity(stroke_opacity / 100.0)
            txt_item.set_border(has_border, border_color, border_width)
            if leader_end_point:
                txt_item.set_leader(has_leader, leader_end_point)
            else:
                txt_item.set_leader(has_leader, pos + QPointF(50, 50))
            if item_id:
                txt_item.setData(0, item_id)
                txt_item.setData(1, txt_item.pos())
                interactive = (self.tool_mode == ToolMode.SELECT)
                txt_item.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
                txt_item.setFlag(QGraphicsItem.ItemIsMovable, interactive)
                self.annotation_items[item_id] = txt_item

    def add_marker_annotation(self, pos, marker_style="square", color=DEFAULT_MARKER_COLOR, stroke_opacity=100, item_id=None):
        from .items import MarkerItem
        item = MarkerItem(marker_style, color, stroke_opacity)
        item.setPos(pos)
        if item_id:
            item.setData(0, item_id)
            item.setData(1, item.pos())
            self.annotation_items[item_id] = item
        self.scene.addItem(item)

    def add_legend_annotation(self, pos, item_id=None, font_family="BIZ UDゴシック", font_size=12, color=DEFAULT_TEXT_COLOR):
        from .items import LegendItem
        item = LegendItem(self)
        item.font_family = font_family
        item.font_size = font_size
        item.color = color
        item.setPos(pos)
        if item_id:
            item.setData(0, item_id)
            item.setData(1, item.pos())
            self.annotation_items[item_id] = item
        self.scene.addItem(item)

    def update_legends(self, marker_counts, color_names):
        from .items import LegendItem
        for item in self.scene.items():
            if isinstance(item, LegendItem):
                item.update_data(marker_counts, color_names)

    def _add_text_item(self, text, x, y, color, font_family="BIZ UDゴシック", font_size=12):
        if not text: return None
        text_item = CustomTextItem(text)
        text_item.setAcceptHoverEvents(True)
        text_item.setDefaultTextColor(QColor(color))
        
        if font_size <= 0:
            font_size = 12
        # フォントファミリーを「BIZ UDゴシック」に完全強制一本化します
        font = QFont("BIZ UDゴシック")
        font.setPixelSize(font_pt_to_pixel_size(font_size))
        text_item.setFont(font)
        
        text_item.setPos(x, y)
        self.scene.addItem(text_item)
        
        text_item.editing_finished.connect(lambda txt, item=text_item: self._on_existing_text_edited(txt, item))
        return text_item

    def _on_existing_text_edited(self, new_text, item):
        item_id = item.data(0)
        if not item_id and item.parentItem():
            item_id = item.parentItem().data(0)
            
        if item_id:
            self.existing_text_edited.emit(item_id, new_text)

    def remove_annotation(self, item_id):
        """Removes the annotation item from the canvas scene without clearing other items."""
        if self.editing_item_id == item_id:
            self.set_active_edit_item(item_id, False)
        if self.editing_node_item_id == item_id:
            self.end_node_editing()
        if self.editing_label_item_id == item_id:
            self.end_label_editing()
            
        if self.hover_connection_line:
            self.hover_connection_line.setVisible(False)
            
        item = self.annotation_items.pop(item_id, None)
        if item:
            try:
                self.scene.removeItem(item)
            except RuntimeError:
                pass
        self.scene.update()
        self.viewport().update()

    def update_item_properties(self, item_id, attrs):
        for item in self.scene.items():
            if item.data(0) == item_id:
                if item.parentItem() and item.parentItem().data(0) == item_id:
                    continue
                from .items import MarkerItem, LegendItem
                
                # Arc specific geometry update
                if item.data(4) == "arc" and isinstance(item, QGraphicsPathItem):
                    center = item.data(5)
                    radius_px = item.data(6)
                    drag_angle = item.data(7)
                    arc_span = item.data(8)
                    show_radial_line = item.data(9)
                    center_marker = item.data(10) or ""
                    
                    if "drag_angle" in attrs:
                        drag_angle = attrs["drag_angle"]
                        item.setData(7, drag_angle)
                    if "arc_span" in attrs:
                        arc_span = attrs["arc_span"]
                        item.setData(8, arc_span)
                    if "show_radial_line" in attrs:
                        show_radial_line = attrs["show_radial_line"]
                        item.setData(9, show_radial_line)
                    if "center_marker" in attrs:
                        center_marker = attrs["center_marker"]
                        item.setData(10, center_marker)
                        
                    path = QPainterPath()
                    rect = QRectF(center.x() - radius_px, center.y() - radius_px, radius_px * 2, radius_px * 2)
                    start_angle = -drag_angle - arc_span / 2.0
                    path.arcMoveTo(rect, start_angle)
                    path.arcTo(rect, start_angle, arc_span)
                    
                    if show_radial_line:
                        path.moveTo(center)
                        mid_rad = math.radians(drag_angle)
                        mid_pt = QPointF(center.x() + radius_px * math.cos(mid_rad),
                                         center.y() + radius_px * math.sin(mid_rad))
                        path.lineTo(mid_pt)
                        
                    item.setPath(path)
                    
                    # Update label position
                    self._update_child_label_positions(item)
                
                if isinstance(item, LegendItem):
                    if "font_size" in attrs:
                        item.prepareGeometryChange()
                    if "font_family" in attrs:
                        item.font_family = attrs["font_family"]
                    if "font_size" in attrs:
                        item.font_size = attrs["font_size"]
                    if "color" in attrs:
                        item.color = attrs["color"]
                    item.update()
                    self.scene.update()
                    self.viewport().update()
                    break

                if isinstance(item, MarkerItem):
                    if "color" in attrs:
                        item.color = QColor(attrs["color"])
                    if "marker_style" in attrs:
                        item.marker_style = attrs["marker_style"]
                    if "stroke_opacity" in attrs:
                        item.opacity = attrs["stroke_opacity"]
                    item.update()
                    self.scene.update()
                    self.viewport().update()
                    break

                if "color" in attrs or "line_width" in attrs or "stroke_opacity" in attrs:
                    if isinstance(item, (QGraphicsLineItem, QGraphicsEllipseItem, QGraphicsPolygonItem, QGraphicsPathItem)):
                        pen = item.pen()
                        cur_pen_c = pen.color()
                        base_rgb = QColor(attrs["color"]) if "color" in attrs else QColor(cur_pen_c.red(), cur_pen_c.green(), cur_pen_c.blue())
                        new_alpha = round(attrs["stroke_opacity"] / 100.0 * 255) if "stroke_opacity" in attrs else cur_pen_c.alpha()
                        new_pen_c = QColor(base_rgb.red(), base_rgb.green(), base_rgb.blue(), new_alpha)
                        pen.setColor(new_pen_c)
                        if "line_width" in attrs:
                            pen.setWidthF(pt_to_canvas_px(attrs["line_width"]))
                        item.setPen(pen)

                        if "color" in attrs and isinstance(item, (QGraphicsPolygonItem, CloudItem)) and "fill_color" not in attrs:
                            cur_brush = item.brush()
                            if cur_brush.style() != Qt.NoBrush:
                                cur_fill_a = cur_brush.color().alpha()
                                item.setBrush(QColor(base_rgb.red(), base_rgb.green(), base_rgb.blue(), cur_fill_a))

                if "fill_color" in attrs or "fill_opacity" in attrs:
                    if isinstance(item, (QGraphicsPolygonItem, QGraphicsEllipseItem, CloudItem)):
                        cur_brush = item.brush()
                        if "fill_opacity" in attrs:
                            fill_alpha = round(attrs["fill_opacity"] / 100.0 * 255)
                        elif cur_brush.style() != Qt.NoBrush:
                            fill_alpha = cur_brush.color().alpha()
                        else:
                            fill_alpha = 0
                        if "fill_color" in attrs:
                            fill_base = QColor(attrs["fill_color"]) if attrs["fill_color"] else None
                        elif cur_brush.style() != Qt.NoBrush:
                            bc = cur_brush.color()
                            fill_base = QColor(bc.red(), bc.green(), bc.blue())
                        else:
                            fill_base = None
                        if fill_alpha == 0:
                            item.setBrush(Qt.NoBrush)
                        elif fill_base:
                            fill_base.setAlpha(fill_alpha)
                            item.setBrush(fill_base)
                        else:
                            pen_c = item.pen().color()
                            item.setBrush(QColor(pen_c.red(), pen_c.green(), pen_c.blue(), fill_alpha))

                has_marker_change = any(k in attrs for k in ("center_marker", "start_marker", "end_marker", "line_width"))
                if has_marker_change:
                    if isinstance(item, QGraphicsEllipseItem) or (isinstance(item, QGraphicsPathItem) and item.data(4) == "arc"):
                        if "center_marker" in attrs:
                            item.setData(10, attrs["center_marker"] or "")
                        center_marker_type = attrs["center_marker"] if "center_marker" in attrs else (item.data(10) or "")
                        for child in list(item.childItems()):
                            if child.data(2) == "marker":
                                child.setParentItem(None)
                                self.scene.removeItem(child)
                        if center_marker_type:
                            color_str = item.pen().color().name() if hasattr(item, 'pen') else "#7c4dff"
                            current_lw_pt = item.pen().widthF() * CANVAS_PX_TO_PT if hasattr(item, 'pen') else 1.0
                            if isinstance(item, QGraphicsEllipseItem):
                                r = item.rect()
                                cx, cy = r.center().x(), r.center().y()
                                self._draw_center_marker(item, cx, cy, center_marker_type, color_str, line_width=current_lw_pt)
                            else:
                                center = item.data(5)
                                self._draw_center_marker(item, center.x(), center.y(), center_marker_type, color_str, line_width=current_lw_pt)
                    elif isinstance(item, QGraphicsPathItem) and item.data(4) != "arc" and not isinstance(item, CloudItem):
                        if "start_marker" in attrs:
                            item.setData(11, attrs["start_marker"] or "")
                        if "end_marker" in attrs:
                            item.setData(12, attrs["end_marker"] or "")
                        start_marker_type = attrs["start_marker"] if "start_marker" in attrs else (item.data(11) or "")
                        end_marker_type = attrs["end_marker"] if "end_marker" in attrs else (item.data(12) or "")
                        self._refresh_polyline_endpoint_markers(item, start_marker_type, end_marker_type)

                text_items = [item] if isinstance(item, QGraphicsTextItem) else [child for child in item.childItems() if isinstance(child, QGraphicsTextItem)]

                for txt in text_items:
                    font = txt.font()
                    if "font_family" in attrs:
                        font.setFamily(attrs["font_family"])
                    if "font_size" in attrs:
                        fs = attrs["font_size"]
                        if fs > 0:
                            font.setPixelSize(font_pt_to_pixel_size(fs))
                    txt.setFont(font)

                    if "text" in attrs:
                        txt.setPlainText(attrs["text"])
                    if "color" in attrs:
                        txt.setDefaultTextColor(QColor(attrs["color"]))
                    if "stroke_opacity" in attrs:
                        txt.setOpacity(attrs["stroke_opacity"] / 100.0)

                    if isinstance(txt, CustomTextItem):
                        has_b = attrs.get("has_border", txt.has_border)
                        b_col = attrs.get("border_color", txt.border_color)
                        b_wid = attrs.get("border_width", txt.border_width)
                        txt.set_border(has_b, b_col, b_wid)
                        
                        has_l = attrs.get("has_leader", txt.has_leader)
                        l_end = attrs.get("leader_end_point", txt.leader_end_point)
                        txt.set_leader(has_l, l_end)

                if "text" in attrs and attrs["text"].strip() and not text_items and not isinstance(item, (QGraphicsTextItem, CloudItem)):
                    color_str = item.pen().color().name() if hasattr(item, 'pen') else "#7c4dff"
                    ff = attrs.get("font_family", "BIZ UDゴシック")
                    fs = attrs.get("font_size", 12)
                    if fs <= 0:
                        fs = 12
                    raw_offset = attrs.get("label_offset", [0.0, 0.0]) or [0.0, 0.0]
                    offset = QPointF(raw_offset[0], raw_offset[1]) if not isinstance(raw_offset, QPointF) else raw_offset
                    ref_pos = self._get_shape_ref_pos(item)
                    if ref_pos is not None:
                        pos = ref_pos + offset
                        tx, ty = pos.x(), pos.y()
                    else:
                        br = item.boundingRect()
                        tx, ty = br.center().x() + offset.x(), br.top() + FALLBACK_LABEL_Y_OFFSET + offset.y()
                    txt_new = self._add_text_item(attrs["text"], tx, ty, color_str, ff, fs)
                    if txt_new:
                        txt_new.setParentItem(item)
                        txt_new.label_offset = offset
                        txt_new.setData(0, item_id)
                        txt_new.setData(1, txt_new.pos())
                        txt_new.setData(3, "label")
                        interactive = (self.tool_mode == ToolMode.SELECT)
                        is_editing = (self.editing_label_item_id == item_id)
                        txt_new.setFlag(QGraphicsItem.ItemIsSelectable, interactive and is_editing)
                        txt_new.setFlag(QGraphicsItem.ItemIsMovable, interactive and is_editing)
                
                self.scene.update()
                self.viewport().update()
                break

    def sync_annotation_geometry(self, ann):
        """注釈モデルの座標・ラベルオフセットをキャンバス上のQGraphicsItemへ同期する（Undo/Redo用）"""
        item = self.annotation_items.get(ann.id)
        if not item:
            return
        points = [QPointF(p.x(), p.y()) if isinstance(p, QPointF) else QPointF(float(p[0]), float(p[1])) for p in ann.points]
        offset_list = getattr(ann, "label_offset", [0.0, 0.0]) or [0.0, 0.0]
        offset = QPointF(offset_list[0], offset_list[1])

        if isinstance(item, (QGraphicsLineItem, QGraphicsPolygonItem, CloudItem)):
            item.setPos(0, 0)
            item.setData(1, QPointF(0, 0))
            for child in item.childItems():
                if isinstance(child, CustomTextItem) and child.data(3) == "label":
                    child.label_offset = offset
            self._update_item_geometry(item, points)
        elif isinstance(item, QGraphicsPathItem):
            if item.data(4) == "arc":
                if points:
                    item.setPos(0, 0)
                    item.setData(1, QPointF(0, 0))
                    item.setData(5, points[0])
                    for child in item.childItems():
                        if isinstance(child, CustomTextItem) and child.data(3) == "label":
                            child.label_offset = offset
                    self.update_item_properties(ann.id, {"center_marker": getattr(ann, "center_marker", "") or ""})
            else:
                item.setPos(0, 0)
                item.setData(1, QPointF(0, 0))
                for child in item.childItems():
                    if isinstance(child, CustomTextItem) and child.data(3) == "label":
                        child.label_offset = offset
                self._update_item_geometry(item, points)
                self.update_item_properties(
                    ann.id,
                    {"start_marker": getattr(ann, "start_marker", ""), "end_marker": getattr(ann, "end_marker", "")},
                )
        elif isinstance(item, QGraphicsEllipseItem):
            if points:
                orig_center = item.rect().center()
                new_pos = points[0] - orig_center
                item.setPos(new_pos)
                item.setData(1, new_pos)
                self._update_child_label_positions(item, label_offset=offset)
        elif isinstance(item, CustomTextItem):
            if points:
                item.setPos(points[0])
                item.setData(1, points[0])
            if getattr(ann, "has_leader", False) and len(points) >= 2:
                item.set_leader(True, points[1])
            else:
                item.set_leader(False)
        else:
            if points:
                item.setPos(points[0])
                item.setData(1, points[0])

        if not isinstance(item, (QGraphicsEllipseItem, CustomTextItem)):
            for child in item.childItems():
                if isinstance(child, CustomTextItem) and child.data(3) == "label":
                    child.setData(1, child.pos())

        if self.editing_node_item_id == ann.id:
            self.start_node_editing(ann.id)

        self.scene.update()
        self.viewport().update()

    def reset_view(self):
        self._rerender_timer.stop()
        self.clear_high_res_background()
        self._logical_zoom_ratio = None
        self.resetTransform()
        if self.background_item:
            self.fitInView(self.background_item, Qt.KeepAspectRatio)
        self._emit_zoom_changed()

    def set_zoom_scale(self, target_scale, logical_zoom_ratio=None):
        current_zoom = self.transform().m11()
        if current_zoom <= 0 or target_scale <= 0:
            return
        self._logical_zoom_ratio = logical_zoom_ratio
        factor = target_scale / current_zoom
        self.scale(factor, factor)
        self._emit_zoom_changed()
        self._schedule_high_res_update()

    # === Node Editing Implementation ===

    def _find_editable_node_target(self, item_id):
        """指定IDの頂点編集対象アイテムと編集可能頂点リストを返す（対象外なら (None, [])）"""
        if not item_id:
            return None, []
        target_item = None
        for item in self.scene.items():
            if item.data(0) == item_id:
                if item.parentItem() and item.parentItem().data(0) == item_id:
                    continue
                target_item = item
                break
        if target_item is None:
            return None, []

        points = self._get_item_points(target_item)
        editable_points = [
            (i, pt)
            for i, pt in enumerate(points)
            if not (isinstance(target_item, CustomTextItem) and i == 0)
        ]
        if not editable_points:
            return None, []
        return target_item, editable_points

    def start_node_editing(self, item_id):
        target_item, editable_points = self._find_editable_node_target(item_id)
        if target_item is None:
            return

        self.end_node_editing()
        self.end_label_editing()

        for i, pt in editable_points:
            handle = VertexHandleItem(target_item, i, self)
            local_pt = target_item.mapFromScene(pt)
            handle.setPos(local_pt)
            self.vertex_handles.append(handle)

        self.editing_node_item_id = item_id
        target_item.setFlag(QGraphicsItem.ItemIsMovable, False)
        self.node_edit_started.emit(item_id)
        self.viewport().update()

    def end_node_editing(self):
        if not self.editing_node_item_id:
            return
        ended_id = self.editing_node_item_id
        self.editing_node_item_id = None
        
        for handle in self.vertex_handles:
            try:
                handle.setParentItem(None)
                self.scene.removeItem(handle)
            except RuntimeError:
                pass
        self.vertex_handles = []
        
        for item in self.scene.items():
            if item.data(0) == ended_id:
                if item.parentItem() and item.parentItem().data(0) == ended_id:
                    continue
                if self.tool_mode == ToolMode.SELECT and (
                    not self.active_edit_mode or ended_id == self.editing_item_id
                ):
                    item.setFlag(QGraphicsItem.ItemIsMovable, True)
                break
        if self.active_edit_mode and self.editing_item_id:
            target_item = self.annotation_items.get(self.editing_item_id)
            if target_item:
                target_item.setSelected(True)
                target_item.setData(1, target_item.pos())
        elif self.tool_mode == ToolMode.SELECT and not self.scene.selectedItems():
            target_item = self.annotation_items.get(ended_id)
            if target_item and (target_item.flags() & QGraphicsItem.ItemIsSelectable):
                target_item.setSelected(True)
                target_item.setData(1, target_item.pos())
        self.node_edit_ended.emit(ended_id)
        self.viewport().update()

    def _find_label_item(self, item_id):
        """指定IDに紐づく編集可能な非空ラベル CustomTextItem を返す（なければ None）"""
        for item in self.scene.items():
            if (
                item.data(0) == item_id
                and isinstance(item, CustomTextItem)
                and item.data(3) == "label"
            ):
                if isinstance(item.parentItem(), CloudItem):
                    return None
                if item.toPlainText().strip():
                    return item
                return None
        return None

    def start_label_editing(self, item_id):
        target_label = self._find_label_item(item_id)
        if target_label is None:
            return

        self.end_label_editing()
        self.end_node_editing()

        self.editing_label_item_id = item_id
        self.scene.clearSelection()
        self._set_items_interactive(False)

        target_label.setFlag(QGraphicsItem.ItemIsSelectable, True)
        target_label.setFlag(QGraphicsItem.ItemIsMovable, True)
        target_label.setSelected(True)
        target_label.setData(1, target_label.pos())
        target_label.set_border(True, "#7c4dff", 2)

        self.label_edit_started.emit(item_id)
        self.viewport().update()

    def end_label_editing(self):
        if not self.editing_label_item_id:
            return
        ended_id = self.editing_label_item_id
        self.editing_label_item_id = None
        
        for item in self.scene.items():
            if item.data(0) == ended_id:
                if isinstance(item, CustomTextItem) and item.data(3) == "label":
                    item.set_border(False)
                    item.setSelected(False)
                    break
                    
        interactive = (self.tool_mode == ToolMode.SELECT)
        self._set_items_interactive(interactive)
        if self.active_edit_mode and self.editing_item_id:
            target_item = self.annotation_items.get(self.editing_item_id)
            if target_item:
                target_item.setSelected(True)
                target_item.setData(1, target_item.pos())
        elif self.tool_mode == ToolMode.SELECT and not self.scene.selectedItems():
            target_item = self.annotation_items.get(ended_id)
            if target_item and (target_item.flags() & QGraphicsItem.ItemIsSelectable):
                target_item.setSelected(True)
                target_item.setData(1, target_item.pos())
        self.label_edit_ended.emit(ended_id)
        self.viewport().update()

    def _get_item_points(self, item):
        if isinstance(item, QGraphicsLineItem):
            line = item.line()
            return [line.p1(), line.p2()]
        elif isinstance(item, QGraphicsPolygonItem):
            return [p for p in item.polygon()]
        elif isinstance(item, CloudItem):
            return item.points()
        elif isinstance(item, QGraphicsPathItem):
            if item.data(4) == "arc":
                return []
            path = item.path()
            pts = []
            for i in range(path.elementCount()):
                elem = path.elementAt(i)
                pts.append(QPointF(elem.x, elem.y))
            return pts
        elif isinstance(item, CustomTextItem):
            if item.has_leader:
                return [item.pos(), item.leader_end_point]
            else:
                return [item.pos()]
        return []

    def on_vertex_moved(self, item, index, new_pos):
        points = self._get_item_points(item)
        if not points or index >= len(points):
            return
        points[index] = new_pos
        self._update_item_geometry(item, points)

    def _update_item_geometry(self, item, points):
        if isinstance(item, QGraphicsLineItem):
            if len(points) >= 2:
                item.setLine(points[0].x(), points[0].y(), points[1].x(), points[1].y())
                self._update_child_label_positions(item)
        elif isinstance(item, QGraphicsPolygonItem):
            item.setPolygon(QPolygonF(points))
            if not points:
                return
            self._update_child_label_positions(item)
        elif isinstance(item, CloudItem):
            item.set_points(points)
        elif isinstance(item, QGraphicsPathItem):
            if item.data(4) == "arc" or not points:
                return
            path = QPainterPath()
            path.moveTo(points[0])
            for pt in points[1:]:
                path.lineTo(pt)
            item.setPath(path)
            self._update_child_label_positions(item)
            self._refresh_polyline_endpoint_markers(item)
        elif isinstance(item, CustomTextItem):
            if len(points) >= 1:
                item.setPos(points[0])
            if len(points) >= 2 and item.has_leader:
                item.set_leader(True, points[1])

    def on_vertex_double_clicked(self, item, index):
        points = self._get_item_points(item)
        if not points:
            return
        is_polygon = isinstance(item, (QGraphicsPolygonItem, CloudItem))
        min_pts = 3 if is_polygon else 2
        if len(points) <= min_pts:
            return
        points.pop(index)
        self._update_item_geometry(item, points)
        self.start_node_editing(item.data(0))
        self.item_points_updated.emit(item.data(0), points)

    def _show_multi_object_context_menu(self, global_pos, item_ids):
        menu = QMenu(self)
        ids_copy = list(item_ids)
        copy_action = QAction(f"📋 選択した {len(ids_copy)} 件をコピー", self)
        copy_action.triggered.connect(lambda _checked=False, ids=ids_copy: self.request_copy.emit(ids))
        menu.addAction(copy_action)

        cut_action = QAction(f"✂️ 選択した {len(ids_copy)} 件を切り取り", self)
        cut_action.triggered.connect(lambda _checked=False, ids=ids_copy: self.request_cut.emit(ids))
        menu.addAction(cut_action)

        menu.addSeparator()

        delete_action = QAction(f"❌ 選択した {len(ids_copy)} 件を削除", self)
        delete_action.triggered.connect(lambda _checked=False, ids=ids_copy: self.request_delete_multiple.emit(ids))
        menu.addAction(delete_action)
        menu.exec(global_pos)

    def _is_reorderable_item(self, item_id) -> bool:
        """重なり順変更の対象（マーカー・凡例以外の図形・テキスト）かを判定する"""
        item = self.annotation_items.get(item_id) if isinstance(self.annotation_items, dict) else None
        if item is None:
            return False
        if isinstance(item, (MarkerItem, LegendItem)):
            return False
        return True

    def _get_reorder_availability(self, item_id) -> tuple[bool, bool]:
        """重なり順変更メニューの有効状態 (前面へ可, 背面へ可) を返す"""
        if not isinstance(self.annotation_items, dict):
            return False, False
        target = self.annotation_items.get(item_id)
        if target is None or isinstance(target, (MarkerItem, LegendItem)):
            return False, False
        z_values = [
            it.zValue()
            for it in self.annotation_items.values()
            if it is not None and not isinstance(it, (MarkerItem, LegendItem))
        ]
        if len(z_values) <= 1:
            return False, False
        target_z = target.zValue()
        return target_z < max(z_values), target_z > min(z_values)

    def _show_object_context_menu(self, global_pos, item_id):
        menu = QMenu(self)
        if not self.active_edit_mode and not self.editing_label_item_id:
            copy_action = QAction("📋 コピー", self)
            copy_action.triggered.connect(lambda _checked=False, iid=item_id: self.request_copy.emit([iid]))
            menu.addAction(copy_action)

            cut_action = QAction("✂️ 切り取り", self)
            cut_action.triggered.connect(lambda _checked=False, iid=item_id: self.request_cut.emit([iid]))
            menu.addAction(cut_action)

            menu.addSeparator()

            if self._is_reorderable_item(item_id):
                can_forward, can_backward = self._get_reorder_availability(item_id)

                bring_front_action = QAction("⬆️ 最前面へ移動", self)
                bring_front_action.setEnabled(can_forward)
                bring_front_action.triggered.connect(
                    lambda _checked=False, iid=item_id: self.request_reorder.emit(iid, "bring_to_front")
                )
                menu.addAction(bring_front_action)

                bring_fwd_action = QAction("↑ 前面へ", self)
                bring_fwd_action.setEnabled(can_forward)
                bring_fwd_action.triggered.connect(
                    lambda _checked=False, iid=item_id: self.request_reorder.emit(iid, "bring_forward")
                )
                menu.addAction(bring_fwd_action)

                send_bwd_action = QAction("↓ 背面へ", self)
                send_bwd_action.setEnabled(can_backward)
                send_bwd_action.triggered.connect(
                    lambda _checked=False, iid=item_id: self.request_reorder.emit(iid, "send_backward")
                )
                menu.addAction(send_bwd_action)

                send_back_action = QAction("⬇️ 最背面へ移動", self)
                send_back_action.setEnabled(can_backward)
                send_back_action.triggered.connect(
                    lambda _checked=False, iid=item_id: self.request_reorder.emit(iid, "send_to_back")
                )
                menu.addAction(send_back_action)

                menu.addSeparator()

        if self._find_editable_node_target(item_id)[0] is not None:
            edit_action = QAction("📐 頂点を編集", self)
            edit_action.triggered.connect(lambda: self.start_node_editing(item_id))
            menu.addAction(edit_action)
        
        if self._find_label_item(item_id) is not None:
            label_action = QAction("🏷️ ラベル位置を調整", self)
            label_action.triggered.connect(lambda: self.start_label_editing(item_id))
            menu.addAction(label_action)
        
        delete_action = QAction("❌ 削除", self)
        delete_action.triggered.connect(lambda: self.request_delete.emit(item_id))
        menu.addAction(delete_action)
        menu.exec(global_pos)

    def _show_canvas_context_menu(self, global_pos, scene_pos):
        menu = QMenu(self)
        if self._can_paste_provider is not None:
            can_paste = bool(self._can_paste_provider())
        else:
            from firereview.services.clipboard_service import ClipboardService
            can_paste = (
                self.background_item is not None
                and ClipboardService.has_valid_annotations(QApplication.clipboard())
            )
        paste_action = QAction("📋 ここに貼り付け", self)
        paste_action.setEnabled(can_paste)
        paste_action.triggered.connect(
            lambda _checked=False, pt=QPointF(scene_pos): self.request_paste_at.emit(pt)
        )
        menu.addAction(paste_action)
        menu.exec(global_pos)

    def _show_vertex_context_menu(self, global_pos, handle_item):
        menu = QMenu(self)
        points = self._get_item_points(handle_item.parent_item)
        is_polygon = isinstance(handle_item.parent_item, (QGraphicsPolygonItem, CloudItem))
        min_pts = 3 if is_polygon else 2
        can_delete = len(points) > min_pts
        del_action = QAction("❌ 頂点を削除", self)
        del_action.setEnabled(can_delete)
        del_action.triggered.connect(lambda: self.on_vertex_double_clicked(handle_item.parent_item, handle_item.index))
        menu.addAction(del_action)
        menu.exec(global_pos)

    def _show_edge_context_menu(self, global_pos, item, insert_idx, proj_point):
        menu = QMenu(self)
        add_action = QAction("➕ 頂点を追加", self)
        def do_add():
            pts = self._get_item_points(item)
            pts.insert(insert_idx + 1, proj_point)
            self._update_item_geometry(item, pts)
            self.start_node_editing(item.data(0))
            self.item_points_updated.emit(item.data(0), pts)
        add_action.triggered.connect(do_add)
        menu.addAction(add_action)
        menu.exec(global_pos)

    def _show_edit_exit_context_menu(self, global_pos):
        menu = QMenu(self)
        exit_action = QAction("✅ 編集を終了", self)
        exit_action.triggered.connect(self.end_node_editing)
        menu.addAction(exit_action)
        menu.exec(global_pos)

    def on_vertex_move_finished(self, item):
        points = self._get_item_points(item)
        if points:
            self.item_points_updated.emit(item.data(0), points)

    def _find_closest_edge(self, item, scene_pos):
        points = self._get_item_points(item)
        if not points:
            return -1, None, float('inf')
        
        local_pos = item.mapFromScene(scene_pos)
        scale = self.transform().m11()
        base_tol = 15.0 / scale if scale > 0 else 15.0
        best_dist = max(base_tol, 15.0) if isinstance(item, CloudItem) else base_tol
        best_idx = -1
        best_proj = None
        n = len(points)
        is_polygon = isinstance(item, (QGraphicsPolygonItem, CloudItem))
        limit = n if is_polygon else n - 1

        
        for i in range(limit):
            s1 = points[i]
            s2 = points[(i+1)%n]
            dist, proj = point_to_segment_distance(local_pos, s1, s2)
            if dist < best_dist:
                best_dist = dist
                best_idx = i
                best_proj = proj
                
        return best_idx, best_proj, best_dist

    def eventFilter(self, watched, event):
        if self.hover_connection_line is not None:
            try:
                self.hover_connection_line.scene()
            except RuntimeError:
                self.hover_connection_line = None
        if watched == self.scene:
            if event.type() in (QEvent.GraphicsSceneHoverEnter, QEvent.GraphicsSceneHoverMove):
                pos = event.scenePos()
                item = self.scene.itemAt(pos, self.transform())
                
                shape_item = None
                label_item = None
                
                if item and not self._is_background_layer_item(item):
                    if isinstance(item, CustomTextItem) and item.data(3) == "label":
                        label_item = item
                        shape_item = item.parentItem()
                    elif item.data(0):
                        shape_item = item
                        for child in item.childItems():
                            if isinstance(child, CustomTextItem) and child.data(3) == "label":
                                label_item = child
                                break
                                
                if shape_item and label_item:
                    ref_pos = self._get_shape_ref_pos(shape_item)
                    if ref_pos is not None:
                        offset = getattr(label_item, "label_offset", QPointF(0, 0))
                        if offset.x() != 0 or offset.y() != 0:
                            ref_scene_pos = shape_item.mapToScene(ref_pos)
                            label_br = label_item.boundingRect()
                            label_scene_center = label_item.mapToScene(label_br.center())
                            
                            if not self.hover_connection_line:
                                self.hover_connection_line = QGraphicsLineItem()
                                pen = QPen(label_item.defaultTextColor(), 1.25, Qt.DashLine)
                                pen.setCosmetic(True)
                                self.hover_connection_line.setPen(pen)
                                self.hover_connection_line.setZValue(10)
                                self.scene.addItem(self.hover_connection_line)
                            
                            self.hover_connection_line.setLine(
                                label_scene_center.x(), label_scene_center.y(),
                                ref_scene_pos.x(), ref_scene_pos.y()
                            )
                            self.hover_connection_line.setVisible(True)
                            return super().eventFilter(watched, event)
                            
                if self.hover_connection_line:
                    self.hover_connection_line.setVisible(False)
                    
            elif event.type() == QEvent.GraphicsSceneHoverLeave:
                if self.hover_connection_line:
                    self.hover_connection_line.setVisible(False)
                    
        return super().eventFilter(watched, event)

    def _update_child_label_positions(self, item, label_offset=None):
        """図形アイテム配下の子ラベルを現在の基準位置＋label_offsetへ再配置する。"""
        ref_pos = self._get_shape_ref_pos(item)
        if ref_pos is None:
            return
        for child in item.childItems():
            if isinstance(child, CustomTextItem) and child.data(3) == "label":
                if label_offset is not None:
                    child.label_offset = label_offset
                offset = getattr(child, "label_offset", QPointF(0, 0))
                child.setPos(ref_pos + offset)
                child.setData(1, child.pos())

    def _get_shape_ref_pos(self, item):
        if isinstance(item, CloudItem):
            return None
        elif isinstance(item, QGraphicsLineItem):
            line = item.line()
            ref_x, ref_y = compute_line_label_ref_pos(
                line.x1(), line.y1(), line.x2(), line.y2()
            )
            return QPointF(ref_x, ref_y)
        elif isinstance(item, QGraphicsPolygonItem):
            poly = item.polygon()
            ref_xy = compute_polygon_label_ref_pos([(p.x(), p.y()) for p in poly])
            if ref_xy is None:
                return None
            return QPointF(ref_xy[0], ref_xy[1])
        elif isinstance(item, QGraphicsPathItem):
            if item.data(4) == "arc":
                center = item.data(5)
                radius_px = item.data(6)
                drag_angle = item.data(7)
                if center is None or radius_px is None or drag_angle is None:
                    return None
                ref_x, ref_y = compute_arc_label_ref_pos(
                    center.x(), center.y(), radius_px, drag_angle
                )
                return QPointF(ref_x, ref_y)
            path = item.path()
            n = path.elementCount()
            if n == 0:
                return None
            end_elem = path.elementAt(n - 1)
            ref_x, ref_y = compute_polyline_label_ref_pos(end_elem.x, end_elem.y)
            return QPointF(ref_x, ref_y)
        elif isinstance(item, QGraphicsEllipseItem):
            r = item.rect()
            cx = r.center().x()
            cy = r.center().y()
            radius = r.width() / 2
            ref_x, ref_y = compute_circle_label_ref_pos(cx, cy, radius)
            return QPointF(ref_x, ref_y)
        return None
