from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QScrollArea,
    QFrame, QHBoxLayout, QPushButton, QStackedWidget, QLineEdit,
    QSlider, QCheckBox, QApplication, QSizePolicy,
)
from PySide6.QtCore import Qt, Signal, QMimeData, QPoint, QEvent
from PySide6.QtGui import QPixmap, QColor, QDrag, QPainter, QPen, QFontMetrics
import qtawesome as qta
from firereview.models import SHAPE_TYPES, resolve_marker_name

SHAPE_DRAG_MIME = "application/x-firereview-shape-id"


class _ElidedLabel(QLabel):
    """表示幅に収まらないテキストを右端で省略表示するラベル"""

    _FALLBACK_WIDTH = 196

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._full_text = text
        self._update_elided_text()

    def fullText(self) -> str:
        """省略前の元テキストを返す"""
        return self._full_text

    def setFullText(self, text: str) -> None:
        """省略前の元テキストを更新して表示を再計算する"""
        self._full_text = text
        self._update_elided_text()

    def _update_elided_text(self) -> None:
        margins = self.contentsMargins()
        width = self.width() - margins.left() - margins.right()
        available_width = width if width > 20 else self._FALLBACK_WIDTH
        elided = QFontMetrics(self.font()).elidedText(
            self._full_text, Qt.ElideRight, available_width
        )
        super().setText(elided)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elided_text()

    def setFont(self, font) -> None:
        super().setFont(font)
        self._update_elided_text()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._update_elided_text()

_ACTIVE_TAB_STYLE = (
    "QPushButton { background-color: #7c4dff; color: white; border-radius: 4px; "
    "padding: 5px; font-weight: bold; border: none; }"
)
_INACTIVE_TAB_STYLE = (
    "QPushButton { background-color: #2a2a3d; color: #888899; border-radius: 4px; "
    "padding: 5px; border: none; }"
)


class ShapeListContainer(QWidget):
    """ドラッグ＆ドロップ並び替えとドロップ位置インジケータ描画を担う図形リストコンテナ"""

    order_dropped = Signal(list)  # 新しい並び順の annotation_id リスト（上→下 = 前面→背面）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drop_index = -1

    def _get_rows(self):
        layout = self.layout()
        if layout is None:
            return []
        rows = []
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if isinstance(w, ObjectItemRow):
                rows.append(w)
        return rows

    def _calc_drop_index(self, y_pos: float) -> int:
        rows = self._get_rows()
        for i, row in enumerate(rows):
            mid_y = row.y() + row.height() / 2.0
            if y_pos < mid_y:
                return i
        return len(rows)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(SHAPE_DRAG_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(SHAPE_DRAG_MIME):
            self._drop_index = self._calc_drop_index(event.position().y())
            self.update()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._drop_index = -1
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if not event.mimeData().hasFormat(SHAPE_DRAG_MIME):
            event.ignore()
            return

        dragged_id = bytes(event.mimeData().data(SHAPE_DRAG_MIME)).decode("utf-8")
        drop_idx = self._calc_drop_index(event.position().y())
        self._drop_index = -1
        self.update()

        rows = self._get_rows()
        ids = [r.annotation_id for r in rows]
        if dragged_id not in ids:
            event.ignore()
            return

        old_idx = ids.index(dragged_id)
        ids.pop(old_idx)
        insert_idx = drop_idx - 1 if old_idx < drop_idx else drop_idx
        insert_idx = max(0, min(insert_idx, len(ids)))
        ids.insert(insert_idx, dragged_id)

        if insert_idx != old_idx:
            # 即座にレイアウト順を更新してから通知
            layout = self.layout()
            row_map = {r.annotation_id: r for r in rows}
            for idx, aid in enumerate(ids):
                layout.insertWidget(idx, row_map[aid])
            self.order_dropped.emit(ids)

        event.acceptProposedAction()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_index < 0:
            return
        rows = self._get_rows()
        if not rows:
            return
        if self._drop_index < len(rows):
            y = rows[self._drop_index].y() - 2
        else:
            last = rows[-1]
            y = last.y() + last.height() + 2
        y = max(1, min(y, self.height() - 2))

        painter = QPainter(self)
        pen = QPen(QColor("#7c4dff"), 2)
        painter.setPen(pen)
        painter.drawLine(6, int(y), self.width() - 6, int(y))
        painter.end()


class MarkerGroupRow(QFrame):
    """マーカー集計のアコーディオンヘッダー行"""

    toggled = Signal()

    def __init__(self, style_key: str, color_hex: str, count: int, display_name: str,
                 expanded: bool = False, parent=None):
        super().__init__(parent)
        self.style_key = style_key
        self.color_hex = color_hex
        self.expanded = expanded

        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(
            "QFrame { background-color: #2a2a3d; border-radius: 4px; }"
            "QFrame:hover { background-color: #34344d; }"
        )

        row_layout = QHBoxLayout(self)
        row_layout.setContentsMargins(6, 4, 6, 4)
        row_layout.setSpacing(6)

        # 展開／折りたたみアイコンボタン
        self.toggle_btn = QPushButton()
        self.toggle_btn.setFixedSize(16, 16)
        self.toggle_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0; }"
        )
        self._update_arrow_icon()
        self.toggle_btn.clicked.connect(self.toggled.emit)
        row_layout.addWidget(self.toggle_btn)

        # Color indicator
        color_dot = QFrame()
        color_dot.setFixedSize(12, 12)
        color_dot.setStyleSheet(f"background-color: {color_hex}; border-radius: 6px;")
        row_layout.addWidget(color_dot)

        # Color name / Hex (Editable QLineEdit)
        self.name_edit = QLineEdit(display_name)
        self.name_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #ffffff; font-size: 12px; padding: 1px 3px; }"
            "QLineEdit:focus { background-color: #1e1e2d; border: 1px solid #7c4dff; border-radius: 2px; }"
        )
        row_layout.addWidget(self.name_edit)

        row_layout.addStretch()

        # Count label
        lbl_count = QLabel(f"{count} 個")
        lbl_count.setStyleSheet("color: #00e676; font-weight: bold; font-size: 12px; background: transparent;")
        row_layout.addWidget(lbl_count)

    def _update_arrow_icon(self):
        icon_name = "fa5s.chevron-down" if self.expanded else "fa5s.chevron-right"
        self.toggle_btn.setIcon(qta.icon(icon_name, color="#a0a0b8"))

    def set_expanded(self, expanded: bool):
        self.expanded = expanded
        self._update_arrow_icon()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggled.emit()
        else:
            super().mousePressEvent(event)


class MarkerItemRow(QFrame):
    """マーカーアコーディオン内の個別マーカー行"""

    clicked = Signal(str)  # annotation_id

    def __init__(self, annotation_id: str, label: str, color_hex: str, selected: bool = False, parent=None):
        super().__init__(parent)
        self.annotation_id = annotation_id
        self.setCursor(Qt.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 3, 8, 3)
        layout.setSpacing(6)

        icon_label = QLabel()
        icon_label.setPixmap(qta.icon("fa5s.map-marker-alt", color=QColor(color_hex)).pixmap(13, 13))
        icon_label.setStyleSheet("background: transparent;")
        layout.addWidget(icon_label)

        text_label = QLabel(label)
        text_label.setStyleSheet("color: #e0e0f0; font-size: 11px; background: transparent;")
        layout.addWidget(text_label)
        layout.addStretch()

        self.apply_styles(selected)

    def apply_styles(self, selected: bool):
        if selected:
            self.setStyleSheet(
                "QFrame { background-color: #3d2b6b; border: 1px solid #7c4dff; border-radius: 3px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame { background-color: #232334; border: 1px solid transparent; border-radius: 3px; }"
                "QFrame:hover { background-color: #32324a; border-color: #555566; }"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.annotation_id)
        else:
            super().mousePressEvent(event)


class NavigatorPanel(QWidget):
    page_changed = Signal(int)
    object_selected = Signal(str)  # item_id
    object_edit_toggled = Signal(str, bool)  # item_id, active
    shapes_reordered = Signal(list)  # list of shape annotation IDs (front-to-back / top-to-bottom)
    color_name_changed = Signal(int, str, str, str)  # page_num, color_hex, new_name, marker_style
    bg_opacity_changed = Signal(float)  # 0.1 - 1.0
    bg_grayscale_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active_edit_id = None
        self.selected_id = None
        self.selected_ids = set()
        self.selected_page_index = None
        self.page_thumbnails = []
        self.rows = {}
        self._marker_item_rows = {}
        self._expanded_marker_groups = set()
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("PanelHeader")
        h_layout = QHBoxLayout(header)
        title = QLabel("ナビゲーター")
        title.setStyleSheet("font-weight: bold; color: #ffffff;")
        h_layout.addWidget(title)
        layout.addWidget(header)

        # Project Info
        info_widget = QWidget()
        info_layout = QVBoxLayout(info_widget)
        self.proj_name_label = _ElidedLabel("ファイル未読込")
        self.proj_name_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #ffffff;")
        self.proj_date_label = QLabel("更新: -")
        self.proj_date_label.setStyleSheet("color: #888899; font-size: 11px;")
        info_layout.addWidget(self.proj_name_label)
        info_layout.addWidget(self.proj_date_label)
        layout.addWidget(info_widget)

        # Tabs: ページ / 図形 / マーカー
        tab_layout = QHBoxLayout()
        tab_layout.setContentsMargins(10, 5, 10, 5)

        self.page_tab_btn = QPushButton("ページ")
        self.page_tab_btn.setCheckable(True)
        self.page_tab_btn.setChecked(True)
        self.page_tab_btn.setStyleSheet(_ACTIVE_TAB_STYLE)

        self.shape_tab_btn = QPushButton("図形")
        self.shape_tab_btn.setCheckable(True)
        self.shape_tab_btn.setStyleSheet(_INACTIVE_TAB_STYLE)

        self.marker_tab_btn = QPushButton("マーカー")
        self.marker_tab_btn.setCheckable(True)
        self.marker_tab_btn.setStyleSheet(_INACTIVE_TAB_STYLE)

        tab_layout.addWidget(self.page_tab_btn)
        tab_layout.addWidget(self.shape_tab_btn)
        tab_layout.addWidget(self.marker_tab_btn)
        layout.addLayout(tab_layout)

        # Connect tab buttons
        self.page_tab_btn.clicked.connect(self.show_page_tab)
        self.shape_tab_btn.clicked.connect(self.show_shape_tab)
        self.marker_tab_btn.clicked.connect(self.show_marker_tab)

        # Stacked Widget for Page thumbnails vs Shape list vs Marker summary
        self.stacked_widget = QStackedWidget()
        layout.addWidget(self.stacked_widget)

        # --- TAB 1: Pages Thumbnail Area ---
        pages_widget = QWidget()
        pages_layout = QVBoxLayout(pages_widget)
        pages_layout.setContentsMargins(0, 0, 0, 0)
        pages_layout.setSpacing(0)

        pages_header = QHBoxLayout()
        pages_header.setContentsMargins(10, 10, 10, 5)
        pages_label = QLabel("PAGES")
        pages_label.setStyleSheet("color: #888899; font-size: 10px; font-weight: bold;")
        page_count = QLabel("0")
        page_count.setObjectName("pageCountLabel")
        page_count.setStyleSheet("color: #888899; font-size: 10px;")
        pages_header.addWidget(pages_label)
        pages_header.addStretch()
        pages_header.addWidget(page_count)
        pages_layout.addLayout(pages_header)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_content = QWidget()
        self.thumbnails_layout = QVBoxLayout(self.scroll_content)
        self.thumbnails_layout.setAlignment(Qt.AlignTop)
        self.scroll_area.setWidget(self.scroll_content)
        pages_layout.addWidget(self.scroll_area)

        self.stacked_widget.addWidget(pages_widget)

        # --- TAB 2: Shape List Area (drag & drop reorderable) ---
        obj_widget = QWidget()
        obj_layout = QVBoxLayout(obj_widget)
        obj_layout.setContentsMargins(0, 0, 0, 0)
        obj_layout.setSpacing(0)

        obj_header = QHBoxLayout()
        obj_header.setContentsMargins(10, 10, 10, 5)
        obj_label = QLabel("図形（上が前面）")
        obj_label.setStyleSheet("color: #888899; font-size: 10px; font-weight: bold;")
        self.obj_count_label = QLabel("0")
        self.obj_count_label.setStyleSheet("color: #888899; font-size: 10px;")
        obj_header.addWidget(obj_label)
        obj_header.addStretch()
        obj_header.addWidget(self.obj_count_label)
        obj_layout.addLayout(obj_header)

        self.obj_scroll = QScrollArea()
        self.obj_scroll.setWidgetResizable(True)
        self.obj_scroll.setFrameShape(QFrame.NoFrame)
        self.obj_scroll_content = ShapeListContainer()
        self.obj_layout = QVBoxLayout(self.obj_scroll_content)
        self.obj_layout.setAlignment(Qt.AlignTop)
        self.obj_layout.setContentsMargins(5, 5, 5, 5)
        self.obj_layout.setSpacing(4)
        self.obj_scroll.setWidget(self.obj_scroll_content)
        self.obj_scroll_content.order_dropped.connect(self.shapes_reordered.emit)
        obj_layout.addWidget(self.obj_scroll)

        self.stacked_widget.addWidget(obj_widget)

        # --- TAB 3: Marker Summary & Group Accordion Area ---
        summary_widget = QWidget()
        summary_layout = QVBoxLayout(summary_widget)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(0)

        sum_header = QHBoxLayout()
        sum_header.setContentsMargins(10, 10, 10, 5)
        sum_label = QLabel("マーカー（ページ内）")
        sum_label.setStyleSheet("color: #888899; font-size: 10px; font-weight: bold;")
        self.sum_count_label = QLabel("0")
        self.sum_count_label.setStyleSheet("color: #888899; font-size: 10px;")
        sum_header.addWidget(sum_label)
        sum_header.addStretch()
        sum_header.addWidget(self.sum_count_label)
        summary_layout.addLayout(sum_header)

        self.sum_scroll = QScrollArea()
        self.sum_scroll.setWidgetResizable(True)
        self.sum_scroll.setFrameShape(QFrame.NoFrame)
        self.sum_scroll_content = QWidget()
        self.sum_layout = QVBoxLayout(self.sum_scroll_content)
        self.sum_layout.setAlignment(Qt.AlignTop)
        self.sum_layout.setContentsMargins(10, 5, 10, 5)
        self.sum_layout.setSpacing(6)
        self.sum_scroll.setWidget(self.sum_scroll_content)
        summary_layout.addWidget(self.sum_scroll)

        self.stacked_widget.addWidget(summary_widget)

        # --- Background PDF Settings Area (Issue #64) ---
        bg_frame = QFrame()
        bg_frame.setObjectName("BgSettingsFrame")
        bg_frame.setStyleSheet("QFrame#BgSettingsFrame { background-color: #232334; border-top: 1px solid #3d3d5c; padding: 6px; }")
        bg_layout = QVBoxLayout(bg_frame)
        bg_layout.setContentsMargins(10, 8, 10, 8)
        bg_layout.setSpacing(6)

        bg_title_layout = QHBoxLayout()
        bg_title = QLabel("背景PDF表示設定")
        bg_title.setStyleSheet("color: #a0a0b8; font-size: 11px; font-weight: bold;")
        self.bg_reset_btn = QPushButton("リセット")
        self.bg_reset_btn.setStyleSheet(
            "QPushButton { background-color: #3d3d5c; color: #ffffff; border-radius: 3px; font-size: 10px; padding: 2px 6px; border: none; } "
            "QPushButton:hover { background-color: #555577; }"
        )
        bg_title_layout.addWidget(bg_title)
        bg_title_layout.addStretch()
        bg_title_layout.addWidget(self.bg_reset_btn)
        bg_layout.addLayout(bg_title_layout)

        opacity_layout = QHBoxLayout()
        opacity_layout.setSpacing(8)
        opacity_lbl = QLabel("濃度:")
        opacity_lbl.setStyleSheet("color: #888899; font-size: 11px;")
        self.bg_opacity_slider = QSlider(Qt.Horizontal)
        self.bg_opacity_slider.setRange(10, 100)
        self.bg_opacity_slider.setValue(100)
        self.bg_opacity_value_lbl = QLabel("100%")
        self.bg_opacity_value_lbl.setStyleSheet("color: #ffffff; font-size: 11px; min-width: 32px;")
        opacity_layout.addWidget(opacity_lbl)
        opacity_layout.addWidget(self.bg_opacity_slider)
        opacity_layout.addWidget(self.bg_opacity_value_lbl)
        bg_layout.addLayout(opacity_layout)

        self.bg_grayscale_check = QCheckBox("白黒（モノクロ）表示")
        self.bg_grayscale_check.setStyleSheet("QCheckBox { color: #cccccc; font-size: 11px; }")
        bg_layout.addWidget(self.bg_grayscale_check)

        layout.addWidget(bg_frame)

        # Connect signals
        self.bg_opacity_slider.valueChanged.connect(self._on_opacity_slider_changed)
        self.bg_grayscale_check.toggled.connect(self._on_grayscale_toggled)
        self.bg_reset_btn.clicked.connect(self._on_reset_bg_clicked)

    def _on_opacity_slider_changed(self, value):
        self.bg_opacity_value_lbl.setText(f"{value}%")
        self.bg_opacity_changed.emit(value / 100.0)

    def _on_grayscale_toggled(self, checked):
        self.bg_grayscale_changed.emit(checked)

    def _on_reset_bg_clicked(self):
        self.set_bg_settings(1.0, False)
        self.bg_opacity_changed.emit(1.0)
        self.bg_grayscale_changed.emit(False)

    def set_bg_settings(self, opacity: float, grayscale: bool):
        val = int(round(max(0.1, min(1.0, float(opacity))) * 100))
        self.bg_opacity_slider.blockSignals(True)
        self.bg_opacity_slider.setValue(val)
        self.bg_opacity_slider.blockSignals(False)
        self.bg_opacity_value_lbl.setText(f"{val}%")

        self.bg_grayscale_check.blockSignals(True)
        self.bg_grayscale_check.setChecked(bool(grayscale))
        self.bg_grayscale_check.blockSignals(False)

    def set_project_info(self, project_name: str, updated_text: str, tooltip: str = "") -> None:
        """ナビゲーター上部のプロジェクト名・更新日時・ツールチップを更新する"""
        self.proj_name_label.setFullText(project_name)
        self.proj_name_label.setToolTip(tooltip)
        self.proj_date_label.setText(updated_text)

    def _set_active_tab(self, index: int):
        buttons = [self.page_tab_btn, self.shape_tab_btn, self.marker_tab_btn]
        for i, btn in enumerate(buttons):
            active = (i == index)
            btn.setChecked(active)
            btn.setStyleSheet(_ACTIVE_TAB_STYLE if active else _INACTIVE_TAB_STYLE)
        self.stacked_widget.setCurrentIndex(index)

    def show_page_tab(self):
        self._set_active_tab(0)

    def show_shape_tab(self):
        self._set_active_tab(1)

    def show_marker_tab(self):
        self._set_active_tab(2)

    def _toggle_marker_group(self, group_key, header_row: MarkerGroupRow, child_container: QWidget):
        if group_key in self._expanded_marker_groups:
            self._expanded_marker_groups.discard(group_key)
            expanded = False
        else:
            self._expanded_marker_groups.add(group_key)
            expanded = True
        header_row.set_expanded(expanded)
        child_container.setVisible(expanded)

    def update_marker_summary(self, annotations, current_page, color_names=None):
        if color_names is None:
            color_names = {}

        # 1. Clear existing summary items
        self._marker_item_rows = {}
        for i in reversed(range(self.sum_layout.count())):
            widget = self.sum_layout.itemAt(i).widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()

        # 2. Group markers by (style, color) for current_page
        marker_groups = {}  # {(marker_style, color): [annotations]}
        total_markers = 0

        for ann in annotations:
            if ann.type == "marker" and ann.page_num == current_page:
                style = getattr(ann, "marker_style", "square")
                color = (ann.color or "#7c4dff").lower()
                key = (style, color)
                marker_groups.setdefault(key, []).append(ann)
                total_markers += 1

        self.sum_count_label.setText(str(total_markers))

        if total_markers == 0:
            empty_lbl = QLabel("このページにマーカーは\n配置されていません。")
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setStyleSheet("color: #888899; font-size: 12px; margin-top: 50px; line-height: 1.5;")
            self.sum_layout.addWidget(empty_lbl)
            return

        # 3. Categorize and render expandable accordion groups
        styles_ja = {"square": "四角形マーカー", "check": "チェックマーク"}
        style_short_ja = {"square": "四角形", "check": "チェック"}

        for style_key in ["square", "check"]:
            style_entries = {k: v for k, v in marker_groups.items() if k[0] == style_key}
            if not style_entries:
                continue

            sec_header = QLabel(styles_ja[style_key])
            sec_header.setStyleSheet(
                "color: #7c4dff; font-weight: bold; font-size: 11px; margin-top: 8px; border-bottom: 1px solid #334;"
            )
            self.sum_layout.addWidget(sec_header)

            # Sort by count (descending)
            for (st, col), group_anns in sorted(style_entries.items(), key=lambda x: len(x[1]), reverse=True):
                group_key = (st, col)
                is_expanded = group_key in self._expanded_marker_groups
                c_name = resolve_marker_name(color_names, st, col)

                header_row = MarkerGroupRow(
                    style_key=st,
                    color_hex=col,
                    count=len(group_anns),
                    display_name=c_name,
                    expanded=is_expanded,
                )
                header_row.name_edit.editingFinished.connect(
                    lambda c=col.lower(), s=st, edit=header_row.name_edit: self.color_name_changed.emit(
                        current_page, c, edit.text().strip(), s
                    )
                )

                child_container = QWidget()
                child_layout = QVBoxLayout(child_container)
                child_layout.setContentsMargins(0, 2, 0, 4)
                child_layout.setSpacing(2)
                child_container.setVisible(is_expanded)

                for idx, ann in enumerate(group_anns, start=1):
                    is_selected = (ann.id in self.selected_ids) or (self.selected_id == ann.id)
                    item_row = MarkerItemRow(
                        annotation_id=ann.id,
                        label=f"{style_short_ja.get(st, 'マーカー')} #{idx}",
                        color_hex=col,
                        selected=is_selected,
                    )
                    item_row.clicked.connect(self.object_selected.emit)
                    child_layout.addWidget(item_row)
                    self._marker_item_rows[ann.id] = item_row

                header_row.toggled.connect(
                    lambda k=group_key, h=header_row, c=child_container: self._toggle_marker_group(k, h, c)
                )

                self.sum_layout.addWidget(header_row)
                self.sum_layout.addWidget(child_container)

    def set_page_count(self, count):
        label = self.findChild(QLabel, "pageCountLabel")
        if label:
            label.setText(str(count))

    def update_thumbnails(self, pixmaps):
        for i in reversed(range(self.thumbnails_layout.count())):
            widget = self.thumbnails_layout.itemAt(i).widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()

        self.page_thumbnails = []
        for i, pix in enumerate(pixmaps):
            thumb = PageThumbnail(i, pix)
            thumb.clicked.connect(self._on_thumbnail_clicked)
            self.thumbnails_layout.addWidget(thumb)
            self.page_thumbnails.append(thumb)

        if self.selected_page_index is not None and 0 <= self.selected_page_index < len(self.page_thumbnails):
            self.page_thumbnails[self.selected_page_index].set_selected(True)

    def _on_thumbnail_clicked(self, page_index: int):
        self.set_selected_page(page_index)
        self.page_changed.emit(page_index)

    def set_selected_page(self, page_index: int):
        self.selected_page_index = page_index
        for i, thumb in enumerate(self.page_thumbnails):
            thumb.set_selected(i == page_index)

    def update_objects(self, annotations, color_names=None):
        """「図形」タブの一覧を更新する。
        annotations は model.annotations の順（背面→前面）で受け取り、
        マーカー・凡例を除外したうえで「上が前面／下が背面」の逆順で表示する。
        """
        shape_anns = [ann for ann in annotations if ann.type in SHAPE_TYPES]
        display_anns = list(reversed(shape_anns))

        self.obj_count_label.setText(str(len(display_anns)))

        new_ids = {ann.id for ann in display_anns}

        removed_ids = set(self.rows.keys()) - new_ids
        for rid in removed_ids:
            row = self.rows.pop(rid)
            self.obj_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()

        for index, ann in enumerate(display_anns):
            is_editing = (self.active_edit_id == ann.id)
            is_selected = (ann.id in self.selected_ids) or (self.selected_id == ann.id)

            if ann.id in self.rows:
                row = self.rows[ann.id]
                row.update_properties(ann, is_editing=is_editing, selected=is_selected, color_names=color_names)
                self.obj_layout.insertWidget(index, row)
            else:
                row = ObjectItemRow(ann, is_editing=is_editing, color_names=color_names)
                row.clicked.connect(self.object_selected.emit)
                row.edit_toggled.connect(self.object_edit_toggled.emit)
                row.apply_styles(is_selected)
                self.obj_layout.insertWidget(index, row)
                self.rows[ann.id] = row

    def set_selected_objects(self, item_ids):
        """複数オブジェクトの選択ハイライトを一括更新する（図形タブ・マーカータブ双方）"""
        new_list = list(item_ids) if item_ids else []
        new_set = set(new_list)
        prev_set = set(self.selected_ids)
        if self.selected_id:
            prev_set.add(self.selected_id)

        self.selected_ids = new_set
        self.selected_id = new_list[0] if len(new_list) == 1 else (new_list[-1] if new_list else None)

        affected_ids = prev_set.symmetric_difference(new_set) | new_set
        for rid in affected_ids:
            row = self.rows.get(rid)
            if row:
                row.apply_styles(rid in new_set)
            m_row = self._marker_item_rows.get(rid)
            if m_row:
                m_row.apply_styles(rid in new_set)

    def set_selected_object(self, item_id):
        self.set_selected_objects([item_id] if item_id else [])
        self.selected_id = item_id

    def set_editing_object(self, item_id, is_editing):
        previous_edit_id = self.active_edit_id

        if is_editing:
            self.active_edit_id = item_id
        else:
            if self.active_edit_id == item_id:
                self.active_edit_id = None

        affected_ids = set()
        if previous_edit_id:
            affected_ids.add(previous_edit_id)
        if item_id:
            affected_ids.add(item_id)

        for rid in affected_ids:
            row = self.rows.get(rid)
            if row:
                row_is_editing = (self.active_edit_id == rid)
                row_is_selected = (rid in self.selected_ids) or (rid == self.selected_id) or (rid == item_id and is_editing)
                row.set_editing_state(row_is_editing, row_is_selected)


class PageThumbnail(QFrame):
    clicked = Signal(int)

    def __init__(self, index, pixmap, parent=None):
        super().__init__(parent)
        self.index = index
        self._is_selected = False
        self.setFixedSize(180, 140)
        self._update_style()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)

        img_label = QLabel()
        scaled_pix = pixmap.scaled(170, 110, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        img_label.setPixmap(scaled_pix)
        img_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(img_label)

        footer = QHBoxLayout()
        idx_label = QLabel(str(index + 1))
        idx_label.setStyleSheet("background-color: #7c4dff; color: white; border-radius: 2px; padding: 0 4px; font-size: 10px;")
        footer.addStretch()
        footer.addWidget(idx_label)
        layout.addLayout(footer)

    def _update_style(self):
        if self._is_selected:
            self.setStyleSheet("QFrame { background-color: #2a2a3d; border: 2px solid #7c4dff; border-radius: 4px; }")
        else:
            self.setStyleSheet("QFrame { background-color: #2a2a3d; border: 2px solid transparent; border-radius: 4px; }")

    def set_selected(self, selected: bool):
        if self._is_selected != selected:
            self._is_selected = selected
            self._update_style()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.index)


class ObjectItemRow(QFrame):
    clicked = Signal(str)  # item_id
    edit_toggled = Signal(str, bool)  # item_id, is_active

    def __init__(self, annotation, is_editing=False, color_names=None, parent=None):
        super().__init__(parent)
        self.annotation_id = annotation.id
        self.is_editing = is_editing
        self.color_names = color_names or {}
        self._drag_start_pos: QPoint | None = None

        self.setFrameShape(QFrame.StyledPanel)
        self.setCursor(Qt.PointingHandCursor)
        self.setup_ui(annotation)
        self.apply_styles(False)

    def setup_ui(self, ann):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)

        # 0. Drag grip icon
        self.grip_label = QLabel()
        self.grip_label.setPixmap(qta.icon("fa5s.grip-vertical", color="#666677").pixmap(10, 14))
        self.grip_label.setStyleSheet("background: transparent;")
        self.grip_label.setCursor(Qt.OpenHandCursor)
        self.grip_label.setToolTip("ドラッグして重なり順を変更")
        layout.addWidget(self.grip_label)

        # 1. Icon according to type
        self.icon_label = QLabel()
        self.current_type = ann.type
        self.current_color = ann.color
        icon = self.get_icon_for_type(ann.type, ann.color)
        self.icon_label.setPixmap(icon.pixmap(16, 16))
        self.icon_label.setStyleSheet("background: transparent;")
        layout.addWidget(self.icon_label)

        # 2. Text (Type & value)
        display_text = self.get_display_text(ann)
        self.text_label = QLabel(display_text)
        self.text_label.setStyleSheet("color: #ffffff; font-size: 12px; background: transparent;")
        layout.addWidget(self.text_label)
        layout.addStretch()

        # 3. Edit/Done Button
        self.edit_btn = QPushButton()
        self.edit_btn.setFixedSize(24, 24)
        self.edit_btn.setCursor(Qt.PointingHandCursor)
        self.update_edit_button_state()

        self.edit_btn.clicked.connect(self.on_edit_clicked)
        layout.addWidget(self.edit_btn)

    def update_edit_button_state(self):
        if self.is_editing:
            self.edit_btn.setIcon(qta.icon("fa5s.check", color="#ffffff"))
            self.edit_btn.setStyleSheet(
                "QPushButton { background-color: #2e7d32; border: none; border-radius: 4px; }"
                "QPushButton:hover { background-color: #388e3c; }"
            )
            self.edit_btn.setToolTip("編集完了")
        else:
            self.edit_btn.setIcon(qta.icon("fa5s.pencil-alt", color="#ffffff"))
            self.edit_btn.setStyleSheet(
                "QPushButton { background-color: #2a2a3d; border: 1px solid #555566; border-radius: 4px; }"
                "QPushButton:hover { background-color: #7c4dff; border-color: #7c4dff; }"
            )
            self.edit_btn.setToolTip("オブジェクトを編集")

    def set_editing_state(self, is_editing, selected):
        self.is_editing = is_editing
        self.update_edit_button_state()
        self.apply_styles(selected)

    def update_properties(self, ann, is_editing=False, selected=False, color_names=None):
        if color_names is not None:
            self.color_names = color_names
        if self.current_type != ann.type or self.current_color != ann.color:
            self.current_type = ann.type
            self.current_color = ann.color
            icon = self.get_icon_for_type(ann.type, ann.color)
            self.icon_label.setPixmap(icon.pixmap(16, 16))

        display_text = self.get_display_text(ann)
        if self.text_label.text() != display_text:
            self.text_label.setText(display_text)

        self.set_editing_state(is_editing, selected)

    def get_icon_for_type(self, type_str, color_hex):
        color = QColor(color_hex)
        if type_str == "line":
            return qta.icon("fa5s.ruler", color=color)
        elif type_str == "polyline":
            return qta.icon("fa5s.pencil-alt", color=color)
        elif type_str == "polygon":
            return qta.icon("fa5s.square", color=color)
        elif type_str == "cloud":
            return qta.icon("fa5s.cloud", color=color)
        elif type_str == "circle":
            return qta.icon("fa5s.circle", color=color)
        elif type_str == "arc":
            return qta.icon("fa5s.circle-notch", color=color)
        elif type_str == "text":
            return qta.icon("fa5s.font", color=color)
        elif type_str == "marker":
            return qta.icon("fa5s.map-marker-alt", color=color)
        return qta.icon("fa5s.question", color=color)

    def get_display_text(self, ann):
        type_ja = {
            "line": "計測ライン",
            "polyline": "直線",
            "polygon": "多角形",
            "cloud": "雲マーク",
            "circle": "円",
            "arc": "円弧",
            "text": "テキスト",
            "marker": "マーカー",
        }.get(ann.type, "オブジェクト")

        if ann.type == "marker":
            styles_ja = {"square": "四角形", "check": "チェック"}
            marker_style = getattr(ann, "marker_style", "square")
            style_name = styles_ja.get(marker_style, "マーカー")
            color_str = ann.color or "#7c4dff"
            c_name = resolve_marker_name(self.color_names, marker_style, color_str)
            return f"マーカー ({style_name} - {c_name})"
        elif ann.type == "text":
            content = ann.text.strip()
            if len(content) > 10:
                content = content[:10] + "..."
            return f"{type_ja}: '{content}'" if content else type_ja
        elif ann.text:
            return f"{type_ja} ({ann.text})"
        return type_ja

    def apply_styles(self, selected):
        if selected:
            self.setStyleSheet(
                "QFrame { background-color: #3d2b6b; border: 1px solid #7c4dff; border-radius: 4px; }"
            )
        elif self.is_editing:
            self.setStyleSheet(
                "QFrame { background-color: #1b3d22; border: 1px solid #2e7d32; border-radius: 4px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame { background-color: #2a2a3d; border: 1px solid transparent; border-radius: 4px; }"
                "QFrame:hover { background-color: #383854; border-color: #555566; }"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton) or self._drag_start_pos is None:
            return
        dist = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
        if dist < QApplication.startDragDistance():
            return

        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(SHAPE_DRAG_MIME, self.annotation_id.encode("utf-8"))
        drag.setMimeData(mime)

        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(event.position().toPoint())

        self._drag_start_pos = None
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self, event):
        was_click = (event.button() == Qt.LeftButton and self._drag_start_pos is not None)
        self._drag_start_pos = None
        if was_click:
            self.clicked.emit(self.annotation_id)
        super().mouseReleaseEvent(event)

    def on_edit_clicked(self):
        self.edit_toggled.emit(self.annotation_id, not self.is_editing)
