import os
from PySide6.QtWidgets import (QApplication, QMainWindow, QFileDialog, 
                             QHBoxLayout, QWidget, QVBoxLayout, 
                             QInputDialog, QMessageBox, QPushButton, 
                             QDialog)
from PySide6.QtCore import Qt
from PySide6.QtGui import QShortcut, QKeySequence, QUndoStack
import qtawesome as qta

from . import __version__
from .services.pdf_handler import PDFHandler
from .services import DocumentManager, MeasurementService
from .services.project_store import PROJECT_FILE_EXTENSION, PROJECT_FILE_FILTER
from .services.pdf_exporter import PdfExportError, PdfFileLockedError
from .controllers import ToolController, CanvasController
from .ui.canvas import PDFCanvas, ToolMode
from .ui.preferences_dialog import PreferencesDialog
from .ui.dialogs import AboutDialog, ExportPdfDialog
from .models import DrawingModel, Annotation
from .ui.panels.property_panel import PropertyPanel
from .ui.panels.navigator_panel import NavigatorPanel
from .ui.styles import GLOBAL_STYLE
from .ui.components import MainMenuBar, MainToolBar, ToolOptionsBar

class MainWindow(QMainWindow):
    # PDF描画解像度
    PDF_RENDER_DPI = 150
    # PDF座標系の基準DPI
    PDF_BASE_DPI = 72
    # 縮尺比率を整数表示に丸める際の許容差
    SCALE_RATIO_ROUNDING_TOLERANCE = 0.05
    # 表示倍率を整数表示に丸める際の許容差
    ZOOM_LABEL_ROUNDING_TOLERANCE_PP = 0.5

    def __init__(self):
        super().__init__()
        self.setWindowTitle("FireReviewPDF")
        self.resize(1400, 900)

        self.pdf_handler = PDFHandler()
        self.document_manager = DocumentManager(self.pdf_handler, parent=self)
        self.document_manager.dirty_changed.connect(self._on_dirty_changed)
        self.document_manager.document_changed.connect(self._update_window_title)
        self.document_manager.document_changed.connect(self._update_navigator_project_info)
        self.document_manager.project_saved.connect(self._update_navigator_project_info)
        self.measurement_service = MeasurementService()
        self.undo_stack = QUndoStack(self)
        self.tool_controller = ToolController(
            on_marker_updated_cb=lambda: self.update_marker_summary()
        )

        self.current_page = 0  # 内部ページ番号は0始まり
        self._pref_dialog_active = False
        self._calib_all_pages_from_prefs = False

        self.setup_ui()
        self._setup_menus()
        self.apply_styles()
        self._setup_shortcuts()
        self._update_window_title()
        self._update_navigator_project_info()

    # --- Document & Model Properties ---
    @property
    def model(self) -> DrawingModel:
        return self.document_manager.model

    @model.setter
    def model(self, value: DrawingModel):
        self.document_manager.model = value

    @property
    def is_dirty(self) -> bool:
        return self.document_manager.is_dirty

    @is_dirty.setter
    def is_dirty(self, value: bool):
        self.document_manager.set_dirty(value)

    @property
    def current_project_path(self) -> str:
        return self.document_manager.current_project_path

    @current_project_path.setter
    def current_project_path(self, value: str):
        self.document_manager.current_project_path = value

    # --- Tool Setting Properties (Backward Compatibility) ---
    @property
    def current_shape_color(self) -> str: return self.tool_controller.current_shape_color
    @current_shape_color.setter
    def current_shape_color(self, v: str): self.tool_controller.current_shape_color = v

    @property
    def current_fill_color(self) -> str: return self.tool_controller.current_fill_color
    @current_fill_color.setter
    def current_fill_color(self, v: str): self.tool_controller.current_fill_color = v

    @property
    def current_fill_opacity(self) -> int: return self.tool_controller.current_fill_opacity
    @current_fill_opacity.setter
    def current_fill_opacity(self, v: int): self.tool_controller.current_fill_opacity = v

    @property
    def current_line_width(self) -> int: return self.tool_controller.current_line_width
    @current_line_width.setter
    def current_line_width(self, v: int): self.tool_controller.current_line_width = v

    @property
    def current_start_marker(self) -> str: return self.tool_controller.current_start_marker
    @current_start_marker.setter
    def current_start_marker(self, v: str): self.tool_controller.current_start_marker = v

    @property
    def current_end_marker(self) -> str: return self.tool_controller.current_end_marker
    @current_end_marker.setter
    def current_end_marker(self, v: str): self.tool_controller.current_end_marker = v

    @property
    def current_center_marker(self) -> str: return self.tool_controller.current_center_marker
    @current_center_marker.setter
    def current_center_marker(self, v: str): self.tool_controller.current_center_marker = v

    @property
    def current_arc_span(self) -> float: return self.tool_controller.current_arc_span
    @current_arc_span.setter
    def current_arc_span(self, v: float): self.tool_controller.current_arc_span = v

    @property
    def current_arc_show_radial_line(self) -> bool: return self.tool_controller.current_arc_show_radial_line
    @current_arc_show_radial_line.setter
    def current_arc_show_radial_line(self, v: bool): self.tool_controller.current_arc_show_radial_line = v

    @property
    def current_marker_style(self) -> str: return self.tool_controller.current_marker_style
    @current_marker_style.setter
    def current_marker_style(self, v: str): self.tool_controller.current_marker_style = v

    @property
    def current_marker_color(self) -> str: return self.tool_controller.current_marker_color
    @current_marker_color.setter
    def current_marker_color(self, v: str): self.tool_controller.current_marker_color = v

    @property
    def current_marker_opacity(self) -> int: return self.tool_controller.current_marker_opacity
    @current_marker_opacity.setter
    def current_marker_opacity(self, v: int): self.tool_controller.current_marker_opacity = v

    @property
    def current_text_font(self) -> str: return self.tool_controller.current_text_font
    @current_text_font.setter
    def current_text_font(self, v: str): self.tool_controller.current_text_font = v

    @property
    def current_text_size(self) -> int: return self.tool_controller.current_text_size
    @current_text_size.setter
    def current_text_size(self, v: int): self.tool_controller.current_text_size = v

    @property
    def current_text_color(self) -> str: return self.tool_controller.current_text_color
    @current_text_color.setter
    def current_text_color(self, v: str): self.tool_controller.current_text_color = v

    def set_dirty(self, dirty: bool = True):
        """ダーティ状態を設定し、タイトルバーの表示を更新する。"""
        self.document_manager.set_dirty(dirty)

    def _on_dirty_changed(self, is_dirty: bool):
        self._update_window_title()

    def _update_window_title(self):
        """プロジェクト/PDFファイル名、バージョンおよび未保存マーク（*）を反映してウィンドウタイトルを更新する。"""
        base_title = f"FireReviewPDF v{__version__}"
        file_name = self.document_manager.get_active_document_name()

        if file_name:
            title = f"{base_title} - {file_name}"
        else:
            title = base_title

        if self.document_manager.is_dirty:
            title += " *"
        self.setWindowTitle(title)

    def _update_navigator_project_info(self):
        """ナビゲーターパネルのプロジェクト名および更新日時表示を更新する。"""
        name, tooltip = self.document_manager.get_navigator_project_name()
        updated_text = self.document_manager.get_navigator_updated_at_text()
        self.navigator.set_project_info(name, updated_text, tooltip)

    def maybe_save_changes(self) -> bool:
        """未保存の変更がある場合に保存確認ダイアログを表示する。

        Returns:
            bool: 処理を継続してよい場合は True、キャンセルされた場合は False。
        """
        if not self.is_dirty:
            return True

        reply = QMessageBox.question(
            self,
            "未保存の変更",
            "プロジェクトへの変更が保存されていません。\n保存しますか？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save
        )

        if reply == QMessageBox.Save:
            return self.save_project()
        elif reply == QMessageBox.Discard:
            return True
        else:
            return False

    def closeEvent(self, event):
        if self.maybe_save_changes():
            self.document_manager.cleanup_temp_dir()
            event.accept()
        else:
            event.ignore()

    def _setup_menus(self):
        self.menubar = MainMenuBar(self)
        self.setMenuBar(self.menubar)

        self.menubar.open_pdf_requested.connect(self.open_pdf)
        self.menubar.swap_pdf_requested.connect(self.swap_pdf)
        self.menubar.save_project_requested.connect(self.save_project)
        self.menubar.save_project_as_requested.connect(self.save_project_as)
        self.menubar.load_project_requested.connect(self.load_project)
        self.menubar.export_pdf_requested.connect(self.export_pdf)
        self.menubar.preferences_requested.connect(self._open_preferences_dialog)

        # 編集メニューのシグナル接続
        self.menubar.undo_requested.connect(self.undo)
        self.menubar.redo_requested.connect(self.redo)
        self.menubar.cut_requested.connect(self.cut)
        self.menubar.copy_requested.connect(self.copy)
        self.menubar.paste_requested.connect(self.paste)
        self.menubar.edit_menu.aboutToShow.connect(self._update_edit_actions_state)
        self.undo_stack.canUndoChanged.connect(self.menubar.set_undo_enabled)
        self.undo_stack.canRedoChanged.connect(self.menubar.set_redo_enabled)
        self.undo_stack.indexChanged.connect(self._update_edit_actions_state)
        self.menubar.set_undo_enabled(self.undo_stack.canUndo())
        self.menubar.set_redo_enabled(self.undo_stack.canRedo())

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.dataChanged.connect(self._update_edit_actions_state)
        self._update_edit_actions_state()

        # 表示メニューのシグナル接続
        self.menubar.zoom_in_requested.connect(self.zoom_in)
        self.menubar.zoom_out_requested.connect(self.zoom_out)
        self.menubar.fit_to_page_requested.connect(self.fit_to_page)
        self.menubar.actual_size_requested.connect(self.reset_zoom_to_100)
        self.menubar.prev_page_requested.connect(self.go_to_prev_page)
        self.menubar.next_page_requested.connect(self.go_to_next_page)

        # ヘルプメニューのシグナル接続
        self.menubar.about_requested.connect(self._open_about_dialog)

    def _open_about_dialog(self):
        dialog = AboutDialog(self)
        dialog.exec()

    def setup_ui(self):
        # Central Widget
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_layout = QVBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # 1. Main Tool Bar
        self.toolbar = MainToolBar()
        self.zoom_combo = self.toolbar.zoom_combo
        self.scale_status_label = self.toolbar.scale_status_label
        self.pdf_size_label = self.toolbar.pdf_size_label
        self.tool_btns = self.toolbar.tool_btns

        self.toolbar.tool_changed.connect(self.set_tool)
        self.toolbar.zoom_changed.connect(self._on_zoom_combo_changed_from_toolbar)
        self.toolbar.load_project_requested.connect(self.load_project)
        self.toolbar.open_pdf_requested.connect(self.open_pdf)
        self.toolbar.save_project_requested.connect(self.save_project)
        self.toolbar.export_pdf_requested.connect(self.export_pdf)
        self.toolbar.scale_status_clicked.connect(self._open_calibration_preferences)
        self.main_layout.addWidget(self.toolbar)

        # 3. Tool Options Bar
        self.options_bar = ToolOptionsBar(unit=self.model.unit)
        
        self.options_bar.line_width_changed.connect(self._on_options_line_width_changed)
        self.options_bar.shape_color_changed.connect(self._on_options_shape_color_changed)
        self.options_bar.fill_color_changed.connect(self._on_options_fill_color_changed)
        self.options_bar.fill_opacity_changed.connect(self._on_options_fill_opacity_changed)
        self.options_bar.color_link_changed.connect(self._on_options_color_link_changed)
        self.options_bar.start_marker_changed.connect(self._on_options_start_marker_changed)
        self.options_bar.end_marker_changed.connect(self._on_options_end_marker_changed)
        self.options_bar.center_marker_changed.connect(self._on_options_center_marker_changed)
        self.options_bar.shape_continuous_changed.connect(self._on_options_shape_continuous_changed)
        self.options_bar.marker_style_changed.connect(self._on_options_marker_style_changed)
        self.options_bar.marker_continuous_changed.connect(self._on_options_marker_continuous_changed)
        self.options_bar.marker_opacity_changed.connect(self._on_options_marker_opacity_changed)
        self.options_bar.marker_color_changed.connect(self._on_options_marker_color_changed)
        
        self.options_bar.font_changed.connect(self._on_options_font_changed)
        self.options_bar.font_size_changed.connect(self._on_options_font_size_changed)
        self.options_bar.text_color_changed.connect(self._on_options_text_color_changed)
        self.options_bar.text_continuous_changed.connect(self._on_options_text_continuous_changed)
        self.options_bar.arc_span_changed.connect(self._on_options_arc_span_changed)
        self.options_bar.arc_radial_line_changed.connect(self._on_options_arc_radial_line_changed)
        
        self.main_layout.addWidget(self.options_bar)

        # 4. Content Area (Navigator | Canvas | Property)
        content_area = QHBoxLayout()
        content_area.setSpacing(0)

        # Navigator (Left)
        self.navigator = NavigatorPanel()
        self.navigator.setFixedWidth(220)
        self.navigator.page_changed.connect(self.go_to_page)
        self.navigator.object_selected.connect(self.on_object_selected_from_panel)
        self.navigator.object_edit_toggled.connect(self.on_object_edit_toggled_from_panel)
        self.navigator.shapes_reordered.connect(self.on_shapes_reordered)
        self.navigator.color_name_changed.connect(self.on_color_name_changed)
        self.navigator.bg_opacity_changed.connect(self.on_bg_opacity_changed)
        self.navigator.bg_grayscale_changed.connect(self.on_bg_grayscale_changed)
        content_area.addWidget(self.navigator)

        # Canvas (Center)
        self.canvas = PDFCanvas()
        self.canvas.setStyleSheet("background-color: #0f0f1a; border: none;")
        self.canvas.calibration_points_selected.connect(self.on_calibration_selected)
        self.canvas.polygon_complete.connect(self.on_polygon_complete)
        self.canvas.rectangle_complete.connect(self.on_rectangle_complete)
        self.canvas.cloud_complete.connect(self.on_cloud_complete)
        self.canvas.polyline_complete.connect(self.on_polyline_complete)

        self.canvas.circle_drag_complete.connect(self.on_circle_drag_complete)
        self.canvas.arc_drag_complete.connect(self.on_arc_drag_complete)
        self.canvas.marker_complete.connect(self.on_marker_complete)
        self.canvas.legend_complete.connect(self.on_legend_complete)
        self.canvas.item_selected.connect(self.on_item_selected)
        self.canvas.selection_changed.connect(self.on_selection_changed)
        self.canvas.selection_cleared.connect(self.on_selection_cleared)
        self.canvas.item_moved.connect(self.on_item_moved)
        self.canvas.items_moved.connect(self.on_items_moved)
        self.canvas.label_moved.connect(self.on_label_moved)
        self.canvas.text_editing_finished.connect(self.on_text_editing_finished)
        self.canvas.request_tool_change.connect(self.on_request_tool_change)
        self.canvas.request_delete.connect(self.on_delete_item)
        self.canvas.request_delete_multiple.connect(self.on_delete_multiple_items)
        self.canvas.request_copy.connect(self.on_copy_items)
        self.canvas.request_cut.connect(self.on_cut_items)
        self.canvas.request_paste_at.connect(self.on_paste_at)
        self.canvas.request_reorder.connect(self.on_reorder_item)
        self.canvas.existing_text_edited.connect(self.on_existing_text_edited)
        self.canvas.zoom_changed.connect(self._update_zoom_label)
        self.canvas.set_high_res_provider(self._provide_high_res_clip)
        content_area.addWidget(self.canvas)

        # Property Panel (Right)
        self.prop_panel = PropertyPanel()
        self.prop_panel.setFixedWidth(280)
        self.prop_panel.attribute_changed.connect(self.on_property_changed)
        self.prop_panel.delete_requested.connect(self.on_delete_item)
        self.prop_panel.delete_multiple_requested.connect(self.on_delete_multiple_items)
        self.prop_panel.calculate_requested.connect(self.on_calculate_requested)
        
        # Node / Label editing connections
        self.prop_panel.node_edit_toggled.connect(self.on_node_edit_toggled)
        self.prop_panel.label_edit_toggled.connect(self.on_label_edit_toggled)
        self.canvas.item_points_updated.connect(self.on_canvas_item_points_updated)
        self.canvas.node_edit_started.connect(self.on_canvas_node_edit_started)
        self.canvas.node_edit_ended.connect(self.on_canvas_node_edit_ended)
        self.canvas.label_edit_started.connect(self.on_canvas_label_edit_started)
        self.canvas.label_edit_ended.connect(self.on_canvas_label_edit_ended)
        
        content_area.addWidget(self.prop_panel)

        self.main_layout.addLayout(content_area)

        # Wire up ToolController
        self.tool_controller.canvas = self.canvas
        self.tool_controller.options_bar = self.options_bar
        self.tool_controller.toolbar = self.toolbar

        # Canvas Controller
        self.canvas_controller = CanvasController(
            canvas=self.canvas,
            document_manager=self.document_manager,
            measurement_service=self.measurement_service,
            tool_controller=self.tool_controller,
            prop_panel=self.prop_panel,
            navigator=self.navigator,
            get_current_page_fn=lambda: self.current_page,
            get_current_scale_factor_fn=self._get_current_scale_factor,
            is_current_page_calibrated_fn=self._is_current_page_calibrated,
            set_tool_fn=self.set_tool,
            go_to_page_fn=self.go_to_page,
            undo_stack=self.undo_stack,
            parent_widget=self,
            open_calibration_preferences_fn=self._open_calibration_preferences,
        )
        self.canvas.set_can_paste_provider(self.canvas_controller.can_paste)

    def apply_styles(self):
        self.setStyleSheet(GLOBAL_STYLE)

    # --- Toolbar & Optionsbar callbacks ---
    def set_tool(self, mode, active_btn=None):
        self.tool_controller.set_tool(mode, self._is_current_page_calibrated())
        self._update_edit_actions_state()

    def _on_options_line_width_changed(self, width):
        self.tool_controller.on_options_line_width_changed(width)

    def _on_options_shape_color_changed(self, color):
        self.tool_controller.on_options_shape_color_changed(color)

    def _on_options_fill_color_changed(self, color):
        self.tool_controller.on_options_fill_color_changed(color)

    def _on_options_fill_opacity_changed(self, opacity):
        self.tool_controller.on_options_fill_opacity_changed(opacity)

    def _on_options_color_link_changed(self, linked):
        self.tool_controller.on_options_color_link_changed(linked)

    def _on_options_start_marker_changed(self, index):
        self.tool_controller.on_options_start_marker_changed(index)

    def _on_options_end_marker_changed(self, index):
        self.tool_controller.on_options_end_marker_changed(index)

    def _on_options_center_marker_changed(self, index):
        self.tool_controller.on_options_center_marker_changed(index)

    def _on_options_shape_continuous_changed(self, checked):
        self.tool_controller.on_options_shape_continuous_changed(checked)

    def _on_options_marker_style_changed(self, style):
        self.tool_controller.on_options_marker_style_changed(style)

    def _on_options_marker_continuous_changed(self, checked):
        self.tool_controller.on_options_marker_continuous_changed(checked)

    def _on_options_marker_opacity_changed(self, value):
        self.tool_controller.on_options_marker_opacity_changed(value)

    def _on_options_marker_color_changed(self, color):
        self.tool_controller.on_options_marker_color_changed(color)

    def _on_options_radius_changed(self, radius):
        pass

    def _on_options_font_changed(self, family):
        self.tool_controller.on_options_font_changed(family)

    def _on_options_font_size_changed(self, size):
        self.tool_controller.on_options_font_size_changed(size)

    def _on_options_text_color_changed(self, color):
        self.tool_controller.on_options_text_color_changed(color)

    def _on_options_text_continuous_changed(self, checked):
        self.tool_controller.on_options_text_continuous_changed(checked)

    def _on_options_arc_span_changed(self, value):
        self.tool_controller.on_options_arc_span_changed(value)

    def _on_options_arc_radial_line_changed(self, checked):
        self.tool_controller.on_options_arc_radial_line_changed(checked)

    def _on_zoom_combo_changed_from_toolbar(self, text):
        clean_text = text.replace("%", "").strip()
        try:
            zoom_percent = float(clean_text)
        except ValueError:
            if hasattr(self, "canvas") and self.canvas is not None:
                self._update_zoom_label(self.canvas.transform().m11())
            return

        if zoom_percent <= 0:
            if hasattr(self, "canvas") and self.canvas is not None:
                self._update_zoom_label(self.canvas.transform().m11())
            return

        physical_dpi = self._get_physical_dpi()
        if physical_dpi <= 0:
            return

        target_canvas_scale = (zoom_percent / 100.0) * physical_dpi / self.PDF_RENDER_DPI
        self.canvas.set_zoom_scale(target_canvas_scale, logical_zoom_ratio=zoom_percent / 100.0)

    def _provide_high_res_clip(self, clip_rect_scene, target_dpi):
        if not self.pdf_handler or not self.pdf_handler.doc:
            return None
        grayscale = getattr(self.model, "bg_grayscale", False)
        return self.pdf_handler.get_page_clip_pixmap(
            self.current_page,
            clip_rect_scene,
            dpi=target_dpi,
            base_dpi=self.PDF_RENDER_DPI,
            grayscale=grayscale,
        )

    def _update_canvas_shape_defaults(self):
        self.tool_controller.update_canvas_shape_defaults()

    def _calculate_annotation_values(self, ann, sf):
        self.measurement_service.calculate_annotation_values(ann, sf, self.model)

    def _recalculate_all_annotations(self):
        self.measurement_service.recalculate_all_annotations(self.model)

    # --- 単位フォーマットヘルパー ---
    def _format_distance(self, value_mm):
        return self.measurement_service.format_distance(value_mm, self.model.unit)

    def _format_area(self, value_mm2):
        return self.measurement_service.format_area(value_mm2, self.model.unit)

    def _format_radius(self, value_mm):
        return self.measurement_service.format_radius(value_mm, self.model.unit)

    def _get_scale_factor_for_page(self, page_num):
        return self.model.get_scale_factor(page_num)

    def _get_current_scale_factor(self):
        return self._get_scale_factor_for_page(self.current_page)

    def _is_page_calibrated(self, page_num):
        return self.model.is_page_calibrated(page_num)

    def _is_current_page_calibrated(self):
        return self._is_page_calibrated(self.current_page)

    def _format_scale_ratio(self, scale_factor):
        return self.measurement_service.format_scale_ratio(
            scale_factor, self.PDF_RENDER_DPI, self.SCALE_RATIO_ROUNDING_TOLERANCE
        )

    def _update_scale_status_label(self):
        if self._is_current_page_calibrated():
            ratio_text = self._format_scale_ratio(self._get_current_scale_factor())
            self.scale_status_label.setText(f"スケール: {ratio_text}" if ratio_text else "スケール: 未キャリブレーション")
        else:
            self.scale_status_label.setText("スケール: 未キャリブレーション")

    def _update_pdf_size_label(self):
        if not self.pdf_handler:
            self.pdf_size_label.setText(PDFHandler.SIZE_LABEL_UNKNOWN)
            return
        self.pdf_size_label.setText(self.pdf_handler.get_page_size_label(self.current_page))

    def _update_zoom_label(self, canvas_scale):
        if canvas_scale <= 0:
            self.zoom_combo.blockSignals(True)
            self.zoom_combo.setCurrentText("---")
            self.zoom_combo.blockSignals(False)
            return
        physical_dpi = self._get_physical_dpi()
        if physical_dpi <= 0:
            self.zoom_combo.blockSignals(True)
            self.zoom_combo.setCurrentText("---")
            self.zoom_combo.blockSignals(False)
            return
        zoom_percent = (canvas_scale * self.PDF_RENDER_DPI / physical_dpi) * 100.0
        rounded = round(zoom_percent)
        if abs(zoom_percent - rounded) <= self.ZOOM_LABEL_ROUNDING_TOLERANCE_PP:
            text = f"{rounded}%"
        else:
            text = f"{zoom_percent:.1f}%"
        
        self.zoom_combo.blockSignals(True)
        self.zoom_combo.setCurrentText(text)
        self.zoom_combo.blockSignals(False)

    def _setup_shortcuts(self):
        self.shortcut_zoom_in_plus = QShortcut(QKeySequence("Ctrl++"), self)
        self.shortcut_zoom_in_plus.activated.connect(self.zoom_in)
        self.shortcut_zoom_in_equal = QShortcut(QKeySequence("Ctrl+="), self)
        self.shortcut_zoom_in_equal.activated.connect(self.zoom_in)

        self.shortcut_zoom_out = QShortcut(QKeySequence("Ctrl+-"), self)
        self.shortcut_zoom_out.activated.connect(self.zoom_out)

        self.shortcut_fit_to_page = QShortcut(QKeySequence("Ctrl+0"), self)
        self.shortcut_fit_to_page.activated.connect(self.fit_to_page)

        self.shortcut_actual_size = QShortcut(QKeySequence("Ctrl+1"), self)
        self.shortcut_actual_size.activated.connect(self.reset_zoom_to_100)

        self.shortcut_page_up = QShortcut(QKeySequence("PageUp"), self)
        self.shortcut_page_up.activated.connect(self.go_to_prev_page)

        self.shortcut_page_down = QShortcut(QKeySequence("PageDown"), self)
        self.shortcut_page_down.activated.connect(self.go_to_next_page)

    def _get_active_canvas_text_editor(self):
        """キャンバス上で現在テキスト編集中の CustomTextItem を返す（編集中でなければ None）"""
        if hasattr(self, "canvas") and hasattr(self.canvas, "get_active_text_editor_item"):
            return self.canvas.get_active_text_editor_item()
        return getattr(self.canvas, "editing_text_item", None) if hasattr(self, "canvas") else None

    def undo(self):
        """直前の操作を取り消す (Ctrl+Z)"""
        from PySide6.QtWidgets import QLineEdit
        focus = QApplication.focusWidget() or self.focusWidget()
        if isinstance(focus, QLineEdit) and focus.isUndoAvailable():
            focus.undo()
            return
        text_editor = self._get_active_canvas_text_editor()
        if text_editor is not None:
            doc = text_editor.document()
            if doc and doc.isUndoAvailable():
                doc.undo()
            return
        self.canvas_controller.undo()

    def redo(self):
        """取り消した操作をやり直す (Ctrl+Y)"""
        from PySide6.QtWidgets import QLineEdit
        focus = QApplication.focusWidget() or self.focusWidget()
        if isinstance(focus, QLineEdit) and focus.isRedoAvailable():
            focus.redo()
            return
        text_editor = self._get_active_canvas_text_editor()
        if text_editor is not None:
            doc = text_editor.document()
            if doc and doc.isRedoAvailable():
                doc.redo()
            return
        self.canvas_controller.redo()

    def _update_edit_actions_state(self, *args):
        """選択状態・クリップボード・編集状態に応じてメニューバー編集アクションの有効/無効を更新する"""
        if not hasattr(self, "menubar") or not hasattr(self, "canvas_controller"):
            return
        can_copy_cut = self.canvas_controller.can_copy_or_cut()
        can_paste = self.canvas_controller.can_paste()
        self.menubar.set_copy_enabled(can_copy_cut)
        self.menubar.set_cut_enabled(can_copy_cut)
        self.menubar.set_paste_enabled(can_paste)

    def _delegate_text_clipboard_action(self, action: str) -> bool:
        """テキスト入力フォーカス中は標準のテキストコピー/切り取り/貼り付けを優先実行する"""
        from PySide6.QtWidgets import (
            QLineEdit,
            QPlainTextEdit,
            QTextEdit,
            QAbstractSpinBox,
            QComboBox,
        )

        app_focus = QApplication.focusWidget()
        if app_focus is not None and (app_focus is self or self.isAncestorOf(app_focus)):
            focus = app_focus
        else:
            focus = self.focusWidget()

        text_item = (
            self.canvas.get_active_text_editor_item()
            if hasattr(self, "canvas") and hasattr(self.canvas, "get_active_text_editor_item")
            else None
        )
        is_text_widget = isinstance(
            focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox)
        )
        if text_item is not None and (
            not is_text_widget or getattr(self.canvas, "editing_text_item", None) is not None
        ):
            clipboard = QApplication.clipboard()
            cursor = text_item.textCursor()
            if action == "copy":
                if cursor.hasSelection() and clipboard is not None:
                    clipboard.setText(cursor.selectedText().replace("\u2029", "\n"))
            elif action == "cut":
                if cursor.hasSelection() and clipboard is not None:
                    clipboard.setText(cursor.selectedText().replace("\u2029", "\n"))
                    cursor.removeSelectedText()
                    text_item.setTextCursor(cursor)
            elif action == "paste":
                if clipboard is not None:
                    text = clipboard.text()
                    if text:
                        cursor.insertText(text)
                        text_item.setTextCursor(cursor)
            return True

        if isinstance(focus, QAbstractSpinBox):
            editor = focus.lineEdit()
            if editor is not None:
                if action == "copy" or (not focus.isReadOnly() and not editor.isReadOnly()):
                    getattr(editor, action)()
                return True

        if isinstance(focus, QComboBox):
            if focus.isEditable() and focus.lineEdit() is not None:
                editor = focus.lineEdit()
                if action == "copy" or not editor.isReadOnly():
                    getattr(editor, action)()
                return True

        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit)):
            if action == "copy" or not focus.isReadOnly():
                getattr(focus, action)()
            return True

        return False

    def copy(self):
        """選択中オブジェクト（または入力中テキスト）をコピーする (Ctrl+C)"""
        if self._delegate_text_clipboard_action("copy"):
            return
        self.canvas_controller.copy_annotations()
        self._update_edit_actions_state()

    def cut(self):
        """選択中オブジェクト（または入力中テキスト）を切り取る (Ctrl+X)"""
        if self._delegate_text_clipboard_action("cut"):
            return
        self.canvas_controller.cut_annotations()
        self._update_edit_actions_state()

    def paste(self):
        """クリップボードの内容を貼り付ける (Ctrl+V)"""
        if self._delegate_text_clipboard_action("paste"):
            return
        self.canvas_controller.paste_annotations()
        self._update_edit_actions_state()

    def on_copy_items(self, item_ids):
        self.canvas_controller.copy_annotations(item_ids)
        self._update_edit_actions_state()

    def on_cut_items(self, item_ids):
        self.canvas_controller.cut_annotations(item_ids)
        self._update_edit_actions_state()

    def on_paste_at(self, scene_pos):
        self.canvas_controller.paste_annotations(target_scene_pos=scene_pos)
        self._update_edit_actions_state()

    def zoom_in(self):
        """表示倍率を段階的に拡大する"""
        self.canvas.zoom_in()

    def zoom_out(self):
        """表示倍率を段階的に縮小する"""
        self.canvas.zoom_out()

    def fit_to_page(self):
        """ページ全体を表示領域に収める (Fit to Page)"""
        self.canvas.reset_view()

    def reset_zoom_to_100(self):
        """物理DPIベースの100%実寸大表示にリセットする"""
        self._reset_zoom_to_100()

    def go_to_prev_page(self):
        """前のページへ移動する"""
        if self.current_page > 0:
            self.go_to_page(self.current_page - 1)

    def go_to_next_page(self):
        """次のページへ移動する"""
        total = self.pdf_handler.get_page_count() if self.pdf_handler else 0
        if self.current_page < total - 1:
            self.go_to_page(self.current_page + 1)

    def keyPressEvent(self, event):
        from PySide6.QtWidgets import QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox
        event_seq = QKeySequence(event.keyCombination())
        shortcut_handlers = (
            (self.menubar.undo_action, self.undo),
            (self.menubar.redo_action, self.redo),
            (self.menubar.copy_action, self.copy),
            (self.menubar.cut_action, self.cut),
            (self.menubar.paste_action, self.paste),
            (self.menubar.load_action, self.load_project),
            (self.menubar.open_action, self.open_pdf),
        )
        for action, handler in shortcut_handlers:
            if any(sc == event_seq for sc in action.shortcuts()):
                handler()
                event.accept()
                return

        focus = QApplication.focusWidget() or self.focusWidget()
        if (
            not isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox))
            and not getattr(self.canvas, "active_edit_mode", False)
        ):
            if event.modifiers() == Qt.NoModifier:
                key_map = {
                    Qt.Key_V: ToolMode.SELECT,
                    Qt.Key_A: ToolMode.SELECT,
                    Qt.Key_H: ToolMode.NONE,
                    Qt.Key_L: ToolMode.DRAW_LINE,
                    Qt.Key_R: ToolMode.DRAW_RECTANGLE_DRAG,
                    Qt.Key_P: ToolMode.POLYGON_AREA,
                    Qt.Key_C: ToolMode.DRAW_CIRCLE_DRAG,
                    Qt.Key_K: ToolMode.DRAW_CLOUD,
                    Qt.Key_T: ToolMode.TEXT,
                    Qt.Key_M: ToolMode.DRAW_MARKER,
                }
                if event.key() in key_map:
                    self.set_tool(key_map[event.key()])
                    event.accept()
                    return
        super().keyPressEvent(event)

    def _reset_zoom_to_100(self):
        physical_dpi = self._get_physical_dpi()
        if physical_dpi <= 0:
            return
        target_canvas_scale = physical_dpi / self.PDF_RENDER_DPI
        self.canvas.set_zoom_scale(target_canvas_scale, logical_zoom_ratio=1.0)

    def showEvent(self, event):
        super().showEvent(event)
        window = self.windowHandle()
        if window is not None and not hasattr(self, "_screen_changed_connected"):
            window.screenChanged.connect(self._on_screen_changed)
            self._screen_changed_connected = True

    def _on_screen_changed(self, screen):
        if hasattr(self, "canvas") and self.canvas is not None:
            current_scale = self.canvas.transform().m11()
            self._update_zoom_label(current_scale)

    def _get_physical_dpi(self):
        screen = None
        window = self.windowHandle()
        if window is not None:
            screen = window.screen()
        if screen is None:
            app = QApplication.instance()
            if app is not None:
                screen = app.primaryScreen()
        fallback_dpi = 96.0
        try:
            physical_dpi = screen.physicalDotsPerInch() if screen else fallback_dpi
        except (AttributeError, RuntimeError, TypeError):
            physical_dpi = fallback_dpi
        return physical_dpi if physical_dpi > 0 else fallback_dpi

    # --- 環境設定UI ---
    def _on_settings_clicked(self):
        self._open_preferences_dialog()

    def _open_preferences_dialog(self, initial_tab: int = PreferencesDialog.TAB_GENERAL):
        tab_index = (
            initial_tab
            if isinstance(initial_tab, int) and not isinstance(initial_tab, bool)
            else PreferencesDialog.TAB_GENERAL
        )
        if getattr(self, "_pref_dialog_active", False) and getattr(self, "pref_dialog", None):
            if 0 <= tab_index < self.pref_dialog.tabs.count():
                self.pref_dialog.tabs.setCurrentIndex(tab_index)
            if hasattr(self.pref_dialog, "update_status_display"):
                self.pref_dialog.update_status_display()
            self.pref_dialog.show()
            self.pref_dialog.raise_()
            self.pref_dialog.activateWindow()
            return
        total_pages = self.pdf_handler.get_page_count() if self.pdf_handler else 1
        self.pref_dialog = PreferencesDialog(
            self,
            self.model,
            self.current_page,
            total_pages,
            dpi=self.PDF_RENDER_DPI,
            initial_tab=tab_index,
        )
        self.pref_dialog.trigger_canvas_calibration.connect(self._on_pref_canvas_calibration_triggered)
        self.pref_dialog.settings_updated.connect(self._on_pref_settings_updated)
        
        self._pref_dialog_active = True
        self.pref_dialog.exec()
        self._pref_dialog_active = False

    def _open_calibration_preferences(self):
        """環境設定ダイアログのキャリブレーションタブを直接開く"""
        self._open_preferences_dialog(initial_tab=PreferencesDialog.TAB_CALIBRATION)

    def _on_pref_canvas_calibration_triggered(self, all_pages):
        self._calib_all_pages_from_prefs = all_pages
        if hasattr(self, "pref_dialog") and self.pref_dialog:
            self.pref_dialog.hide()
        self.set_tool(ToolMode.CALIBRATE, None)

    def _on_pref_settings_updated(self):
        self._recalculate_all_annotations()
        self._update_scale_status_label()
        self.update_page_view()
        self.set_dirty(True)

    def apply_unit_change(self, new_unit):
        old_unit = self.model.unit
        self.model.unit = new_unit
        self.options_bar.apply_unit_change(new_unit, old_unit)

        # 計算済みアノテーションのテキストを再フォーマット
        for ann in self.model.annotations:
            if ann.real_value > 0:
                if ann.type in ("line", "polyline"):
                    ann.text = self._format_distance(ann.real_value)
                    self.canvas.update_item_properties(ann.id, {"text": ann.text})
                elif ann.type == "polygon":
                    ann.text = self._format_area(ann.real_value)
                    self.canvas.update_item_properties(ann.id, {"text": ann.text})
                elif ann.type in ("circle", "arc") and ann.text != "R=15m":
                    ann.text = self._format_radius(ann.real_value)
                    self.canvas.update_item_properties(ann.id, {"text": ann.text})
        self.set_dirty(True)

    def go_to_page(self, page_idx):
        self.current_page = page_idx
        self.navigator.set_selected_page(page_idx)
        self.update_page_view()
        self.canvas.reset_view()

    # --- (Delegated Methods from original main.py) ---
    def on_calibration_selected(self, p1, p2):
        unit = self.model.unit
        if unit == 'm':
            label = "実寸法を入力してください (m):"
            default_val, max_val, decimals = 1.0, 1000.0, 3
        else:
            label = "実寸法を入力してください (mm):"
            default_val, max_val, decimals = 1000.0, 1000000.0, 1
        dist_val, ok = QInputDialog.getDouble(self, "キャリブレーション", label, default_val, 0, max_val, decimals)
        if ok:
            dist_mm = dist_val * 1000 if unit == 'm' else dist_val
            all_pages = getattr(self, "_calib_all_pages_from_prefs", False)
            total_pages = self.pdf_handler.get_page_count() if self.pdf_handler else 1
            
            if self.model.set_calibration(p1, p2, dist_mm, self.current_page, all_pages=all_pages, total_pages=total_pages):
                self._recalculate_all_annotations()
                QMessageBox.information(self, "完了", "キャリブレーションが完了しました。")
                self._update_scale_status_label()
                self.update_page_view()
                self.set_dirty(True)

        if getattr(self, "_pref_dialog_active", False):
            if hasattr(self, "pref_dialog") and self.pref_dialog:
                self.pref_dialog.update_status_display()
                self.pref_dialog.show()
            self._calib_all_pages_from_prefs = False

    def on_polygon_complete(self, points):
        self.canvas_controller.on_polygon_complete(points)

    def on_rectangle_complete(self, points):
        self.canvas_controller.on_rectangle_complete(points)

    def on_cloud_complete(self, points):
        self.canvas_controller.on_cloud_complete(points)


    def on_polyline_complete(self, points):
        self.canvas_controller.on_polyline_complete(points)

    def on_circle_drag_complete(self, center, radius_px):
        self.canvas_controller.on_circle_drag_complete(center, radius_px)

    def on_arc_drag_complete(self, center, radius_px, drag_angle):
        self.canvas_controller.on_arc_drag_complete(center, radius_px, drag_angle)

    def on_marker_complete(self, pos):
        self.canvas_controller.on_marker_complete(pos)

    def on_legend_complete(self, pos):
        self.canvas_controller.on_legend_complete(pos)

    def on_color_name_changed(self, page_num, color_hex, new_name, marker_style=None):
        self.canvas_controller.on_color_name_changed(page_num, color_hex, new_name, marker_style)

    def on_bg_opacity_changed(self, opacity: float):
        if abs(getattr(self.model, "bg_opacity", 1.0) - opacity) > 1e-4:
            self.model.bg_opacity = opacity
            self.canvas.set_background_opacity(opacity)
            self.set_dirty(True)

    def on_bg_grayscale_changed(self, grayscale: bool):
        if getattr(self.model, "bg_grayscale", False) != grayscale:
            self.model.bg_grayscale = grayscale
            self.update_page_view()
            self.set_dirty(True)

    def update_marker_summary(self):
        self.canvas_controller.update_marker_summary()

    def on_shapes_reordered(self, ordered_ids_front_to_back):
        self.canvas_controller.on_shapes_reordered(ordered_ids_front_to_back)

    def on_reorder_item(self, item_id: str, action: str):
        self.canvas_controller.on_reorder_item(item_id, action)

    def on_calculate_requested(self, item_id, enabled=None):
        self.canvas_controller.on_calculate_requested(item_id, enabled=enabled)

    def on_request_tool_change(self, mode):
        self.set_tool(mode, None)

    def on_text_editing_finished(self, pos, text, item_id, font_family, font_size, color):
        self.canvas_controller.on_text_editing_finished(pos, text, item_id, font_family, font_size, color)

    def on_existing_text_edited(self, item_id, new_text):
        self.canvas_controller.on_existing_text_edited(item_id, new_text)
        self._update_edit_actions_state()

    def _add_to_model(self, type, points, real_value=0.0, text=""):
        return self.canvas_controller.add_to_model(type, points, real_value=real_value, text=text)

    def on_item_selected(self, item_id):
        self.canvas_controller.on_item_selected(item_id)
        self._update_edit_actions_state()

    def on_selection_cleared(self):
        self.canvas_controller.on_selection_cleared()
        self._update_edit_actions_state()

    def on_property_changed(self, item_id, attrs):
        self.canvas_controller.on_property_changed(item_id, attrs)

    def on_item_moved(self, item_id, delta):
        self.canvas_controller.on_item_moved(item_id, delta)

    def on_label_moved(self, item_id, delta):
        self.canvas_controller.on_label_moved(item_id, delta)

    def on_node_edit_toggled(self, item_id, active):
        self.canvas_controller.on_node_edit_toggled(item_id, active)
        self._update_edit_actions_state()

    def on_canvas_node_edit_started(self, item_id):
        self.canvas_controller.on_canvas_node_edit_started(item_id)
        self._update_edit_actions_state()

    def on_canvas_node_edit_ended(self, item_id):
        self.canvas_controller.on_canvas_node_edit_ended(item_id)
        self._update_edit_actions_state()

    def on_label_edit_toggled(self, item_id, active):
        self.canvas_controller.on_label_edit_toggled(item_id, active)
        self._update_edit_actions_state()

    def on_canvas_label_edit_started(self, item_id):
        self.canvas_controller.on_canvas_label_edit_started(item_id)
        self._update_edit_actions_state()

    def on_canvas_label_edit_ended(self, item_id):
        self.canvas_controller.on_canvas_label_edit_ended(item_id)
        self._update_edit_actions_state()

    def on_canvas_item_points_updated(self, item_id, points):
        self.canvas_controller.on_canvas_item_points_updated(item_id, points)

    def on_delete_item(self, item_id):
        self.canvas_controller.on_delete_item(item_id)

    def on_selection_changed(self, item_ids):
        self.canvas_controller.on_selection_changed(item_ids)
        self._update_edit_actions_state()

    def on_items_moved(self, item_ids, delta):
        self.canvas_controller.on_items_moved(item_ids, delta)

    def on_delete_multiple_items(self, item_ids):
        self.canvas_controller.on_delete_multiple_items(item_ids)

    def open_pdf_path(self, file_path: str) -> bool:
        """指定されたパスのPDF図面を読み込む（確認ダイアログなし）"""
        if self.document_manager.open_pdf(file_path):
            self.options_bar.set_unit(self.model.unit)
            self.navigator.set_bg_settings(
                getattr(self.model, "bg_opacity", 1.0),
                getattr(self.model, "bg_grayscale", False)
            )
            self.canvas.set_background_opacity(getattr(self.model, "bg_opacity", 1.0))
            self.current_page = 0
            self._load_thumbnails()
            self.update_page_view()
            self.canvas.reset_view()
            return True
        QMessageBox.critical(
            self,
            "エラー",
            f"PDFファイルを開けませんでした:\n{file_path}\n\nファイルが破損しているか、アクセス権限がない可能性があります。"
        )
        return False

    def open_pdf(self):
        if not self.maybe_save_changes():
            return

        file_path, _ = QFileDialog.getOpenFileName(self, "PDF図面を開く", "", "PDF Files (*.pdf)")
        if file_path:
            self.open_pdf_path(file_path)

    def swap_pdf(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "背景PDFを差し替え", "", "PDF Files (*.pdf)")
        if file_path:
            if self.document_manager.swap_pdf(file_path):
                self.update_page_view()
            else:
                QMessageBox.critical(
                    self,
                    "エラー",
                    f"差し替え用PDFファイルを開けませんでした:\n{file_path}\n\nファイルが破損しているか、アクセス権限がない可能性があります。"
                )

    def save_project(self) -> bool:
        """現在のプロジェクトファイルへ上書き保存する。未設定の場合は名前を付けて保存を呼び出す。"""
        if not self.current_project_path:
            return self.save_project_as()
        try:
            self.document_manager.save_project(self.current_project_path)
            QMessageBox.information(self, "保存", "プロジェクトを保存しました。")
            return True
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"プロジェクトの保存に失敗しました:\n{e}")
            return False

    def save_project_as(self) -> bool:
        """ファイル保存ダイアログを表示して、名前を付けてプロジェクトを保存する。"""
        if not self.model.pdf_path or not os.path.isfile(self.model.pdf_path):
            QMessageBox.critical(
                self,
                "エラー",
                "背景PDFが開かれていないか、元PDFファイルが見つからないためプロジェクトを保存できません。",
            )
            return False

        default_path = self.document_manager.get_suggested_save_path()
        file_path, _ = QFileDialog.getSaveFileName(
            self, "名前を付けて保存", default_path, PROJECT_FILE_FILTER
        )
        if not file_path:
            return False
        if not file_path.lower().endswith(PROJECT_FILE_EXTENSION):
            file_path += PROJECT_FILE_EXTENSION
            if os.path.exists(file_path):
                reply = QMessageBox.question(
                    self,
                    "上書き確認",
                    f"同名のファイルが既に存在します。上書きしますか？\n{file_path}",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    return False
        try:
            self.document_manager.save_project(file_path)
            self._update_window_title()
            QMessageBox.information(self, "保存", "プロジェクトを保存しました。")
            return True
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"プロジェクトの保存に失敗しました:\n{e}")
            return False

    def load_project_path(self, file_path: str) -> bool:
        """指定されたパスの .frpdf プロジェクトを読み込む（確認ダイアログなし）"""
        try:
            loaded_model = self.document_manager.load_project(file_path)
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"プロジェクトファイルの読み込みに失敗しました:\n{e}")
            return False

        pdf_loaded = False
        recovered_with_alt_pdf = False
        pdf_path = loaded_model.pdf_path
        if pdf_path and os.path.exists(pdf_path):
            if self.pdf_handler.open_file(pdf_path):
                pdf_loaded = True
            else:
                QMessageBox.warning(
                    self,
                    "警告",
                    "プロジェクトに含まれている背景PDFを開けませんでした。\n\nファイルが破損している可能性があります。別のPDFを選択してください。"
                )
        else:
            QMessageBox.warning(
                self,
                "警告",
                "プロジェクト内に背景PDFが見つかりません。代替のPDFを選択してください。"
            )

        if not pdf_loaded:
            alt_path, _ = QFileDialog.getOpenFileName(self, "背景PDFを選択", "", "PDF Files (*.pdf)")
            if not alt_path:
                self.document_manager.discard_pending_temp_dir()
                QMessageBox.warning(self, "キャンセル", "背景PDFが選択されなかったため、プロジェクトの読み込みを中止しました。")
                return False
            if not self.pdf_handler.open_file(alt_path):
                self.document_manager.discard_pending_temp_dir()
                QMessageBox.critical(
                    self,
                    "エラー",
                    f"選択されたPDFファイルを開けませんでした:\n{alt_path}\n\nファイルが破損しているか、アクセス権限がない可能性があります。"
                )
                return False
            loaded_model.pdf_path = alt_path
            loaded_model.source_pdf_name = os.path.basename(alt_path)
            recovered_with_alt_pdf = True

        self.document_manager.apply_loaded_project(loaded_model, file_path, dirty=recovered_with_alt_pdf)
        self.options_bar.set_unit(self.model.unit)
        self.navigator.set_bg_settings(
            getattr(self.model, "bg_opacity", 1.0),
            getattr(self.model, "bg_grayscale", False)
        )
        self.canvas.set_background_opacity(getattr(self.model, "bg_opacity", 1.0))
        self.current_page = 0
        self._load_thumbnails()
        self.update_page_view()
        self.canvas.reset_view()
        return True

    def load_project(self):
        if not self.maybe_save_changes():
            return

        file_path, _ = QFileDialog.getOpenFileName(
            self, "プロジェクトを開く", "", PROJECT_FILE_FILTER
        )
        if not file_path:
            return

        self.load_project_path(file_path)

    def open_startup_file(self, file_path: str) -> bool:
        """起動時のコマンドライン引数で渡された .frpdf または .pdf を開く"""
        if not file_path:
            return False

        target_path = os.path.abspath(file_path)
        if not os.path.isfile(target_path):
            QMessageBox.warning(
                self,
                "ファイルが見つかりません",
                f"指定されたファイルが見つかりませんでした:\n{file_path}",
            )
            return False

        ext = os.path.splitext(target_path)[1].lower()
        if ext == PROJECT_FILE_EXTENSION:
            return self.load_project_path(target_path)
        if ext == ".pdf":
            return self.open_pdf_path(target_path)

        QMessageBox.warning(
            self,
            "未対応のファイル形式",
            f"指定されたファイル形式には対応していません（.frpdf / .pdf のみ対応）:\n{file_path}",
        )
        return False

    def export_pdf(self):
        if not self.pdf_handler.doc or not self.model.pdf_path:
            return
        
        total_pages = self.pdf_handler.get_page_count()
        annotated_pages = sorted(list(set(
            a.page_num for a in self.model.annotations if 0 <= a.page_num < total_pages
        )))

        # 1. エクスポート設定ダイアログを表示 (Issue #65)
        dialog = ExportPdfDialog(
            self,
            total_pages=total_pages,
            annotated_pages=annotated_pages,
            bg_opacity=getattr(self.model, "bg_opacity", 1.0),
        )
        if dialog.exec() != QDialog.Accepted:
            return

        settings = dialog.get_export_settings()

        # 2. ファイル保存先を選択
        file_path, _ = QFileDialog.getSaveFileName(self, "PDFを書き出し", "", "PDF Files (*.pdf)")
        if not file_path:
            return

        is_same = self.document_manager.is_same_as_current_pdf(file_path)

        try:
            self.document_manager.export_pdf(
                file_path,
                page_indices=settings["page_indices"],
                apply_bg_opacity=settings["apply_bg_opacity"],
            )
        except PdfFileLockedError as e:
            QMessageBox.critical(
                self,
                "ファイルを上書きできません",
                f"指定されたファイルは別のプログラム（Adobe Acrobat Reader、Webブラウザなど）で開かれているため上書きできません。\n"
                f"ファイルを閉じるか、別のファイル名を指定して再度お試しください。\n\n"
                f"ファイル: {file_path}",
            )
            return
        except PermissionError as e:
            QMessageBox.critical(
                self,
                "ファイルを上書きできません",
                f"指定されたファイルへのアクセス権限がないか、別のプログラムで使用されています。\n\n"
                f"ファイルを閉じるか、別の保存先を選択してください。\n\n"
                f"ファイル: {file_path}",
            )
            return
        except PdfExportError as e:
            QMessageBox.critical(
                self,
                "PDF書き出しエラー",
                f"PDFの書き出し処理中にエラーが発生しました:\n{e}",
            )
            return
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "エラー", f"PDFを書き出せませんでした: {e}")
            return

        if is_same:
            self._load_thumbnails()
            self.update_page_view()

        # 3. 完了通知メッセージの改善 (Issue #65)
        if settings["is_annotated_only"]:
            msg = f"{settings['page_count']}/{total_pages} ページ ({settings['page_summary']}) を書き出しました:\n{file_path}"
        else:
            msg = f"全 {total_pages} ページ を書き出しました:\n{file_path}"
        QMessageBox.information(self, "書き出し完了", msg)

    def _load_thumbnails(self):
        pixmaps = []
        count = self.pdf_handler.get_page_count()
        for i in range(count):
            pixmaps.append(self.pdf_handler.get_page_pixmap(i, dpi=30))
        self.navigator.set_page_count(count)
        self.navigator.update_thumbnails(pixmaps)
        self.navigator.set_selected_page(self.current_page)

    def update_page_view(self):
        grayscale = getattr(self.model, "bg_grayscale", False)
        pixmap = self.pdf_handler.get_page_pixmap(self.current_page, grayscale=grayscale)
        if pixmap is None and getattr(self.canvas, "background_item", None) is not None:
            pixmap = self.canvas.background_item.pixmap()
        if pixmap:
            self.canvas.set_page_image(pixmap)
            self.canvas_controller.render_page_annotations(
                self.current_page, self._get_current_scale_factor()
            )
            self._update_scale_status_label()
            self._update_pdf_size_label()
            self.update_object_panel()
            self.update_marker_summary()
        else:
            self.update_object_panel()
            self.update_marker_summary()
        self._update_edit_actions_state()

    def update_object_panel(self):
        self.canvas_controller.update_object_panel()

    def on_object_selected_from_panel(self, item_id):
        self.canvas_controller.on_object_selected_from_panel(item_id)
        self._update_edit_actions_state()

    def on_object_edit_toggled_from_panel(self, item_id, active):
        self.canvas_controller.on_object_edit_toggled_from_panel(item_id, active)
        self._update_edit_actions_state()
