from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QLineEdit, 
                             QPushButton, QColorDialog, QHBoxLayout, QFontComboBox, 
                             QSpinBox, QDoubleSpinBox, QSlider, QFrame, QGridLayout, QPlainTextEdit, QComboBox,
                             QCheckBox, QScrollArea)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QColor, QFont
from firereview.models import (
    DEFAULT_SHAPE_COLOR,
    DEFAULT_TEXT_COLOR,
    MARKER_PALETTE_COLORS,
)
from ..components.color_picker_popup import ColorPickerPopup

class PropertyPanel(QWidget):
    attribute_changed = Signal(str, dict) # id, {attr: value}
    delete_requested = Signal(str) # id
    delete_multiple_requested = Signal(list) # list of ids
    calculate_requested = Signal(str, bool) # id, enabled — 計測値の表示/非表示を切り替え
    node_edit_toggled = Signal(str, bool) # id, active
    label_edit_toggled = Signal(str, bool) # id, active

    LABEL_EDITABLE_TYPES = ("line", "polyline", "polygon", "circle", "arc")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_item_id = None
        self.selected_item_ids = []
        self.current_item_type = None
        self.current_color = DEFAULT_SHAPE_COLOR
        self.current_fill_color = ""
        self.current_border_color = DEFAULT_TEXT_COLOR
        self._block_signals = False
        self._start_marker_values = ["", "circle", "arrow"]
        self._end_marker_values = ["", "circle", "arrow"]
        self._center_marker_values = ["", "circle", "cross", "x"]
        self.setup_ui()

    def setup_ui(self):
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QScrollArea.NoFrame)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("background-color: transparent; border: none;")
        self.scroll_area.viewport().setStyleSheet("background-color: transparent;")

        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("PropertyPanelContent")
        self.scroll_content.setStyleSheet("background-color: transparent;")

        self.main_layout = QVBoxLayout(self.scroll_content)
        self.main_layout.setContentsMargins(15, 15, 15, 15)
        self.main_layout.setSpacing(10)
        
        # Header
        self.type_title = QLabel("要素を選択してください")
        self.type_title.setStyleSheet("font-size: 18px; font-weight: bold; color: #ffffff;")
        self.main_layout.addWidget(self.type_title)
        
        self.sub_title = QLabel("選択中の要素")
        self.sub_title.setStyleSheet("color: #888899; font-size: 12px;")
        self.main_layout.addWidget(self.sub_title)

        # --- Appearance Section (Common) ---
        self.appearance_container = QWidget()
        # --- Appearance Section (線と塗りを左右並列に配置) ---
        app_layout = QVBoxLayout(self.appearance_container)
        app_layout.setContentsMargins(0, 0, 0, 0)
        app_layout.setSpacing(6)
        app_layout.addWidget(self._create_section_label("外観"))

        # 左右並列カラーレイアウト（左: 線の色、右: 塗りの色）
        colors_row = QHBoxLayout()
        colors_row.setContentsMargins(0, 0, 0, 0)
        colors_row.setSpacing(10)

        # 左: 線の色
        self.stroke_color_widget = QWidget()
        stroke_color_layout = QVBoxLayout(self.stroke_color_widget)
        stroke_color_layout.setContentsMargins(0, 0, 0, 0)
        stroke_color_layout.setSpacing(4)
        stroke_color_layout.addWidget(QLabel("線の色"))

        stroke_chip_layout = QHBoxLayout()
        stroke_chip_layout.setContentsMargins(0, 0, 0, 0)
        stroke_chip_layout.setSpacing(6)
        self.color_preview = QFrame()
        self.color_preview.setFixedSize(24, 24)
        self.color_preview.setCursor(Qt.PointingHandCursor)
        self.color_preview.setToolTip("クリックして色を選択")
        self.color_preview.setStyleSheet(
            f"background-color: {DEFAULT_SHAPE_COLOR}; border: 1px solid #666; border-radius: 4px;"
        )
        self.color_preview.mousePressEvent = lambda e: self._on_color_clicked()
        stroke_chip_layout.addWidget(self.color_preview)

        self.color_hex_label = QLabel(DEFAULT_SHAPE_COLOR.upper())
        self.color_hex_label.setCursor(Qt.PointingHandCursor)
        self.color_hex_label.setToolTip("クリックして色を選択")
        self.color_hex_label.setStyleSheet("color: #ffffff; font-family: monospace;")
        self.color_hex_label.mousePressEvent = lambda e: self._on_color_clicked()
        stroke_chip_layout.addWidget(self.color_hex_label)
        stroke_chip_layout.addStretch()
        stroke_color_layout.addLayout(stroke_chip_layout)
        colors_row.addWidget(self.stroke_color_widget)

        # 右: 塗りの色（has_fill時のみ表示）
        self.fill_color_widget = QWidget()
        fill_color_layout = QVBoxLayout(self.fill_color_widget)
        fill_color_layout.setContentsMargins(0, 0, 0, 0)
        fill_color_layout.setSpacing(4)
        fill_color_layout.addWidget(QLabel("塗りの色"))

        fill_chip_layout = QHBoxLayout()
        fill_chip_layout.setContentsMargins(0, 0, 0, 0)
        fill_chip_layout.setSpacing(6)
        self.fill_color_preview = QFrame()
        self.fill_color_preview.setFixedSize(24, 24)
        self.fill_color_preview.setCursor(Qt.PointingHandCursor)
        self.fill_color_preview.setToolTip("クリックして色を選択")
        self.fill_color_preview.setStyleSheet("background-color: transparent; border: 1px solid #3d3d5c; border-radius: 4px;")
        self.fill_color_preview.mousePressEvent = lambda e: self._on_fill_color_clicked()
        fill_chip_layout.addWidget(self.fill_color_preview)

        self.fill_color_hex_label = QLabel("なし")
        self.fill_color_hex_label.setCursor(Qt.PointingHandCursor)
        self.fill_color_hex_label.setToolTip("クリックして色を選択")
        self.fill_color_hex_label.setStyleSheet("color: #ffffff; font-family: monospace;")
        self.fill_color_hex_label.mousePressEvent = lambda e: self._on_fill_color_clicked()
        fill_chip_layout.addWidget(self.fill_color_hex_label)
        fill_chip_layout.addStretch()
        fill_color_layout.addLayout(fill_chip_layout)
        colors_row.addWidget(self.fill_color_widget)

        app_layout.addLayout(colors_row)

        # 塗り用追加オプション（連動チェック ＆ 塗りの不透明度）
        self.fill_container = QWidget()
        fill_layout = QVBoxLayout(self.fill_container)
        fill_layout.setContentsMargins(0, 2, 0, 0)
        fill_layout.setSpacing(6)

        self.fill_link_check = QCheckBox("線の色と連動")
        self.fill_link_check.setStyleSheet("color: white;")
        self.fill_link_check.setToolTip("線の色を変更したときに塗りの色も同色に自動同期します")
        self.fill_link_check.toggled.connect(self._on_fill_link_toggled)
        fill_layout.addWidget(self.fill_link_check)

        fill_layout.addWidget(QLabel("塗りの不透明度"))
        fill_opacity_layout = QHBoxLayout()
        self.fill_opacity_slider = QSlider(Qt.Horizontal)
        self.fill_opacity_slider.setRange(0, 100)
        self.fill_opacity_slider.setValue(30)
        self.fill_opacity_slider.valueChanged.connect(self._on_fill_opacity_changed)
        fill_opacity_layout.addWidget(self.fill_opacity_slider)
        self.fill_opacity_label = QLabel("30%")
        fill_opacity_layout.addWidget(self.fill_opacity_label)
        fill_layout.addLayout(fill_opacity_layout)
        app_layout.addWidget(self.fill_container)

        # 線の不透明度
        app_layout.addWidget(QLabel("線の不透明度"))
        opacity_layout = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(100)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        opacity_layout.addWidget(self.opacity_slider)
        self.opacity_label = QLabel("100%")
        opacity_layout.addWidget(self.opacity_label)
        app_layout.addLayout(opacity_layout)

        self.main_layout.addWidget(self.appearance_container)

        # --- Marker Section ---
        self.marker_container = QWidget()
        mk_layout = QVBoxLayout(self.marker_container)
        mk_layout.setContentsMargins(0, 0, 0, 0)
        mk_layout.addWidget(self._create_section_label("マーカー"))

        # Polyline start/end markers
        self.line_marker_container = QWidget()
        lm_layout = QHBoxLayout(self.line_marker_container)
        lm_layout.setContentsMargins(0, 0, 0, 0)
        lm_layout.addWidget(QLabel("始点:"))
        self.start_marker_combo = QComboBox()
        self.start_marker_combo.addItems(["なし", "丸", "矢印"])
        self.start_marker_combo.currentIndexChanged.connect(self._on_start_marker_changed)
        lm_layout.addWidget(self.start_marker_combo)
        lm_layout.addWidget(QLabel("  終点:"))
        self.end_marker_combo = QComboBox()
        self.end_marker_combo.addItems(["なし", "丸", "矢印"])
        self.end_marker_combo.currentIndexChanged.connect(self._on_end_marker_changed)
        lm_layout.addWidget(self.end_marker_combo)
        lm_layout.addStretch()
        mk_layout.addWidget(self.line_marker_container)

        # Circle center marker
        self.circle_marker_container = QWidget()
        cm_layout = QHBoxLayout(self.circle_marker_container)
        cm_layout.setContentsMargins(0, 0, 0, 0)
        cm_layout.addWidget(QLabel("中心点:"))
        self.center_marker_combo = QComboBox()
        self.center_marker_combo.addItems(["なし", "丸", "十字", "バツ"])
        self.center_marker_combo.currentIndexChanged.connect(self._on_center_marker_changed)
        cm_layout.addWidget(self.center_marker_combo)
        cm_layout.addStretch()
        mk_layout.addWidget(self.circle_marker_container)

        self.main_layout.addWidget(self.marker_container)

        # --- Line Section (For Shapes) ---
        self.line_container = QWidget()
        line_layout = QVBoxLayout(self.line_container)
        line_layout.setContentsMargins(0, 0, 0, 0)
        line_layout.addWidget(self._create_section_label("線の設定"))
        line_layout.addWidget(QLabel("線の太さ"))
        self.line_width_spin = QDoubleSpinBox()
        self.line_width_spin.setRange(0.5, 50.0)
        self.line_width_spin.setSingleStep(0.5)
        self.line_width_spin.setDecimals(1)
        self.line_width_spin.setSuffix(" pt")
        self.line_width_spin.valueChanged.connect(self._on_line_width_changed)
        line_layout.addWidget(self.line_width_spin)
        self.main_layout.addWidget(self.line_container)

        # --- Node Edit Section (For line, polyline, polygon, cloud, leader text) ---
        self.node_edit_container = QWidget()
        node_edit_layout = QVBoxLayout(self.node_edit_container)
        node_edit_layout.setContentsMargins(0, 0, 0, 0)
        node_edit_layout.addWidget(self._create_section_label("ノード編集"))
        self.node_edit_btn = QPushButton("📐 頂点を編集")
        self.node_edit_btn.setCheckable(True)
        self.node_edit_btn.setStyleSheet(
            "QPushButton { background-color: #2a2a3d; color: white; border: 1px solid #7c4dff; border-radius: 4px; padding: 5px; }"
            "QPushButton:checked { background-color: #7c4dff; border: 1px solid #9c70ff; font-weight: bold; }"
        )
        self.node_edit_btn.toggled.connect(self._on_node_edit_toggled)
        node_edit_layout.addWidget(self.node_edit_btn)
        self.main_layout.addWidget(self.node_edit_container)

        # --- Arc Settings Section (For Arc) ---
        self.arc_container = QWidget()
        arc_layout = QVBoxLayout(self.arc_container)
        arc_layout.setContentsMargins(0, 0, 0, 0)
        arc_layout.addWidget(self._create_section_label("円弧の設定"))
        
        self.arc_radial_line_check = QCheckBox("中心からの距離を線で表示")
        self.arc_radial_line_check.stateChanged.connect(self._on_arc_ui_changed)
        arc_layout.addWidget(self.arc_radial_line_check)
        
        span_layout = QHBoxLayout()
        span_layout.addWidget(QLabel("円弧の角度:"))
        self.arc_span_slider = QSlider(Qt.Horizontal)
        self.arc_span_slider.setRange(1, 360)
        self.arc_span_slider.setValue(30)
        self.arc_span_slider.valueChanged.connect(self._on_arc_span_slider_changed)
        span_layout.addWidget(self.arc_span_slider)
        
        self.arc_span_spin = QSpinBox()
        self.arc_span_spin.setRange(1, 360)
        self.arc_span_spin.setValue(30)
        self.arc_span_spin.setSuffix("°")
        self.arc_span_spin.valueChanged.connect(self._on_arc_span_spin_changed)
        span_layout.addWidget(self.arc_span_spin)
        arc_layout.addLayout(span_layout)
        
        self.main_layout.addWidget(self.arc_container)

        # --- Calculate Section (For Shapes that can compute real values) ---
        self.calc_container = QWidget()
        calc_layout = QVBoxLayout(self.calc_container)
        calc_layout.setContentsMargins(0, 0, 0, 0)
        calc_layout.addWidget(self._create_section_label("計測値"))
        self.calc_btn = QPushButton("📐 計算値を表示")
        self.calc_btn.setCheckable(True)
        self.calc_btn.setStyleSheet(
            "QPushButton { background-color: #2a2a3d; color: white; border: 1px solid #7c4dff; border-radius: 4px; padding: 5px; }"
            "QPushButton:checked { background-color: #7c4dff; border: 1px solid #9c70ff; font-weight: bold; }"
        )
        self.calc_btn.setToolTip("ONにすると距離/面積を計算してラベル表示し、OFFで非表示にします")
        self.calc_btn.toggled.connect(self._on_calc_toggled)
        calc_layout.addWidget(self.calc_btn)
        self.main_layout.addWidget(self.calc_container)

        # --- Typography Section (For Text/Labels) ---
        self.text_container = QWidget()
        text_layout = QVBoxLayout(self.text_container)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.addWidget(self._create_section_label("タイポグラフィ"))
        
        font_layout = QHBoxLayout()
        self.font_combo = QFontComboBox()
        self.font_combo.currentFontChanged.connect(self._on_font_family_changed)
        font_layout.addWidget(self.font_combo, 2)
        self.font_combo.hide()
        
        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(1, 200)
        self.font_size_spin.setSuffix(" pt")
        self.font_size_spin.valueChanged.connect(self._on_font_size_changed)
        font_layout.addWidget(self.font_size_spin, 1)
        text_layout.addLayout(font_layout)

        text_layout.addWidget(QLabel("ラベル / テキスト"))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(60)
        self.text_edit.textChanged.connect(self._on_text_changed)
        text_layout.addWidget(self.text_edit)

        self.label_edit_btn = QPushButton("🏷️ ラベル位置を編集")
        self.label_edit_btn.setCheckable(True)
        self.label_edit_btn.setStyleSheet(
            "QPushButton { background-color: #2a2a3d; color: white; border: 1px solid #7c4dff; border-radius: 4px; padding: 5px; }"
            "QPushButton:checked { background-color: #7c4dff; border: 1px solid #9c70ff; font-weight: bold; }"
        )
        self.label_edit_btn.setToolTip("ラベルをドラッグして表示位置を調整します")
        self.label_edit_btn.toggled.connect(self._on_label_edit_toggled)
        text_layout.addWidget(self.label_edit_btn)

        self.main_layout.addWidget(self.text_container)

        # --- Border & Leader Section (For Text) ---
        self.border_leader_container = QWidget()
        bl_layout = QVBoxLayout(self.border_leader_container)
        bl_layout.setContentsMargins(0, 0, 0, 0)
        bl_layout.addWidget(self._create_section_label("囲みと引き出し線"))
        
        # Checkboxes
        check_layout = QHBoxLayout()
        self.has_border_check = QCheckBox("枠線で囲む")
        self.has_border_check.stateChanged.connect(self._on_border_leader_ui_changed)
        check_layout.addWidget(self.has_border_check)
        
        self.has_leader_check = QCheckBox("引き出し線を表示")
        self.has_leader_check.stateChanged.connect(self._on_border_leader_ui_changed)
        check_layout.addWidget(self.has_leader_check)
        bl_layout.addLayout(check_layout)
        
        # Color & Width UI
        self.bl_properties_widget = QWidget()
        bl_prop_layout = QVBoxLayout(self.bl_properties_widget)
        bl_prop_layout.setContentsMargins(0, 0, 0, 0)
        
        # Color picker
        color_layout = QHBoxLayout()
        color_layout.addWidget(QLabel("枠線カラー:"))
        self.bl_color_preview = QFrame()
        self.bl_color_preview.setFixedSize(20, 20)
        self.bl_color_preview.setStyleSheet(f"background-color: {DEFAULT_TEXT_COLOR}; border-radius: 4px;")
        color_layout.addWidget(self.bl_color_preview)
        self.bl_color_hex_label = QLabel(DEFAULT_TEXT_COLOR.upper())
        self.bl_color_hex_label.setStyleSheet("color: #ffffff; font-family: monospace;")
        color_layout.addWidget(self.bl_color_hex_label)
        color_layout.addStretch()
        self.bl_color_btn = QPushButton("✎")
        self.bl_color_btn.setFixedSize(26, 26)
        self.bl_color_btn.clicked.connect(self._on_bl_color_clicked)
        color_layout.addWidget(self.bl_color_btn)
        bl_prop_layout.addLayout(color_layout)
        
        # Width spin
        width_layout = QHBoxLayout()
        width_layout.addWidget(QLabel("枠線の太さ:"))
        self.bl_width_spin = QDoubleSpinBox()
        self.bl_width_spin.setRange(0.5, 20.0)
        self.bl_width_spin.setSingleStep(0.5)
        self.bl_width_spin.setDecimals(1)
        self.bl_width_spin.setSuffix(" pt")
        self.bl_width_spin.valueChanged.connect(self._on_border_leader_ui_changed)
        width_layout.addWidget(self.bl_width_spin)
        bl_prop_layout.addLayout(width_layout)
        
        bl_layout.addWidget(self.bl_properties_widget)
        self.main_layout.addWidget(self.border_leader_container)

        # --- Marker Annotation Section ---
        self.marker_anno_container = QWidget()
        ma_layout = QVBoxLayout(self.marker_anno_container)
        ma_layout.setContentsMargins(0, 0, 0, 0)
        ma_layout.addWidget(self._create_section_label("マーカー設定"))
        
        # 1. Type selection
        type_layout = QHBoxLayout()
        type_layout.addWidget(QLabel("種類:"))
        self.anno_marker_style_combo = QComboBox()
        self.anno_marker_style_combo.addItems(["四角形", "チェックマーク"])
        self.anno_marker_style_combo.currentIndexChanged.connect(self._on_anno_marker_style_changed)
        type_layout.addWidget(self.anno_marker_style_combo)
        type_layout.addStretch()
        ma_layout.addLayout(type_layout)
        
        # 2. 10 Colors Palette
        ma_layout.addWidget(QLabel("カラー:"))
        colors_layout = QHBoxLayout()
        colors_layout.setContentsMargins(0, 0, 0, 0)
        colors_layout.setSpacing(4)
        
        from PySide6.QtWidgets import QButtonGroup
        self.anno_color_group = QButtonGroup(self)
        self.anno_color_group.setExclusive(True)
        self.anno_palette_colors = list(MARKER_PALETTE_COLORS)
        self.anno_color_buttons = []
        
        for i, hex_color in enumerate(self.anno_palette_colors):
            btn = QPushButton()
            btn.setFixedSize(18, 18)
            btn.setCheckable(True)
            btn.setStyleSheet(f"QPushButton {{ background-color: {hex_color}; border-radius: 9px; border: 1px solid #555; }} "
                              f"QPushButton:checked {{ border: 2px solid #ffffff; }}")
            btn.clicked.connect(lambda checked, c=hex_color: self._on_anno_marker_color_changed(c))
            colors_layout.addWidget(btn)
            self.anno_color_group.addButton(btn)
            self.anno_color_buttons.append(btn)
            
        ma_layout.addLayout(colors_layout)

        # 3. Opacity Slider
        ma_layout.addWidget(QLabel("不透明度:"))
        opacity_layout = QHBoxLayout()
        self.anno_marker_opacity_slider = QSlider(Qt.Horizontal)
        self.anno_marker_opacity_slider.setRange(0, 100)
        self.anno_marker_opacity_slider.setValue(70)
        self.anno_marker_opacity_slider.valueChanged.connect(self._on_anno_marker_opacity_changed)
        opacity_layout.addWidget(self.anno_marker_opacity_slider)
        self.anno_marker_opacity_label = QLabel("70%")
        opacity_layout.addWidget(self.anno_marker_opacity_label)
        ma_layout.addLayout(opacity_layout)
        
        self.main_layout.addWidget(self.marker_anno_container)

        self.main_layout.addStretch()
        
        self.delete_btn = QPushButton("この要素を削除")
        self.delete_btn.setStyleSheet("color: #ff5555; background: transparent; border: 1px solid #ff5555; border-radius: 4px; padding: 5px;")
        self.delete_btn.clicked.connect(self._on_delete_clicked)
        self.main_layout.addWidget(self.delete_btn)

        self.scroll_area.setWidget(self.scroll_content)
        outer_layout.addWidget(self.scroll_area)
        
        self.clear_panel()

    def _create_section_label(self, text):
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #888899; font-size: 11px; font-weight: bold; margin-top: 5px;")
        return lbl

    def set_item_data(self, item_id, item_type, text, color_hex, font_family="Arial", font_size=12, line_width=2, stroke_opacity=100, fill_opacity=30, fill_color="", center_marker="", start_marker="", end_marker="", has_border=False, border_color=DEFAULT_TEXT_COLOR, border_width=2, has_leader=False, marker_style="square", arc_span=30.0, show_radial_line=False, is_calculated=False):
        self._block_signals = True
        self.current_item_id = item_id
        self.selected_item_ids = [item_id] if item_id else []
        self.current_item_type = item_type
        
        type_names = {"line": "直線（計測）", "polyline": "直線", "polygon": "多角形", "cloud": "雲マーク", "circle": "円", "text": "テキスト", "marker": "マーカー", "arc": "円弧"}
        self.type_title.setText(type_names.get(item_type, "要素"))
        self.sub_title.setText("選択中の要素")
        self.delete_btn.setText("この要素を削除")
        self.sub_title.setVisible(True)
        
        # Dynamic visibility
        is_shape = item_type in ["line", "polyline", "polygon", "circle", "arc", "cloud"]
        is_text = item_type == "text"
        is_marker = item_type == "marker"
        is_arc = item_type == "arc"
        has_label = (text != "") and (item_type != "cloud")
        has_fill = item_type in ["polygon", "circle", "cloud"]
        can_calc = item_type in ["polyline", "polygon", "circle", "arc"]
        has_line_markers = item_type == "polyline"
        has_circle_marker = item_type in ["circle", "arc"]
        is_node_editable = item_type in ["line", "polyline", "polygon", "cloud"] or (item_type == "text" and has_leader)
        can_edit_label = self._can_edit_label(item_type, text)

        
        self.line_container.setVisible(is_shape)
        self.fill_container.setVisible(has_fill)
        self.fill_color_widget.setVisible(has_fill)
        self.arc_container.setVisible(is_arc)
        self.calc_container.setVisible(can_calc)
        self.set_calculated_state(is_calculated)
        self.text_container.setVisible((is_text or has_label) and not is_marker)
        self.label_edit_btn.setVisible(can_edit_label)
        self.node_edit_container.setVisible(is_node_editable and not is_marker)
        self.border_leader_container.setVisible(is_text)
        self.marker_anno_container.setVisible(is_marker)
        self.appearance_container.setVisible(not is_marker)
 
        # Reset node / label edit button state for the new item
        self.node_edit_btn.blockSignals(True)
        self.node_edit_btn.setChecked(False)
        self.node_edit_btn.setText("📐 頂点を編集")
        self.node_edit_btn.blockSignals(False)

        self.label_edit_btn.blockSignals(True)
        self.label_edit_btn.setChecked(False)
        self.label_edit_btn.setText("🏷️ ラベル位置を編集")
        self.label_edit_btn.blockSignals(False)
 
        self.line_marker_container.setVisible(has_line_markers)
        self.circle_marker_container.setVisible(has_circle_marker)
        self.marker_container.setVisible(has_line_markers or has_circle_marker)
        
        # Update values
        self.text_edit.setPlainText(text)
        self.color_preview.setStyleSheet(f"background-color: {color_hex}; border-radius: 4px;")
        self.color_hex_label.setText(color_hex.upper())
        self.current_color = color_hex
        
        self.font_combo.setCurrentFont(QFont(font_family))
        self.font_size_spin.setValue(font_size)
        self.line_width_spin.setValue(line_width)
        
        self.opacity_slider.setValue(stroke_opacity)
        self.opacity_label.setText(f"{stroke_opacity}%")
        
        # Fill color
        self.current_fill_color = fill_color
        if fill_color:
            self.fill_color_preview.setStyleSheet(f"background-color: {fill_color}; border-radius: 4px;")
            self.fill_color_hex_label.setText(fill_color.upper())
        elif fill_opacity > 0:
            # fill_color="" + fill_opacity>0 → 線色から派生した塗り
            self.fill_color_preview.setStyleSheet(f"background-color: {color_hex}; border-radius: 4px; border: 2px dashed #888899;")
            self.fill_color_hex_label.setText("線と同色")
        else:
            self.fill_color_preview.setStyleSheet("background-color: transparent; border: 1px solid #3d3d5c; border-radius: 4px;")
            self.fill_color_hex_label.setText("なし")
 
        self.fill_opacity_slider.setValue(fill_opacity)
        self.fill_opacity_label.setText(f"{fill_opacity}%")

        # 線と塗りの連動チェック状態
        is_linked = bool(has_fill and fill_opacity > 0 and (not fill_color or fill_color.lower() == color_hex.lower()))
        self.fill_link_check.blockSignals(True)
        self.fill_link_check.setChecked(is_linked)
        self.fill_link_check.blockSignals(False)
 
        # Markers
        sm_idx = self._start_marker_values.index(start_marker) if start_marker in self._start_marker_values else 0
        self.start_marker_combo.setCurrentIndex(sm_idx)
        em_idx = self._end_marker_values.index(end_marker) if end_marker in self._end_marker_values else 0
        self.end_marker_combo.setCurrentIndex(em_idx)
        cm_idx = self._center_marker_values.index(center_marker) if center_marker in self._center_marker_values else 0
        self.center_marker_combo.setCurrentIndex(cm_idx)
        
        if is_arc:
            self.arc_radial_line_check.setChecked(show_radial_line)
            self.arc_span_slider.setValue(round(arc_span))
            self.arc_span_spin.setValue(round(arc_span))
            
        # Border & Leader UI Values
        if is_text:
            self.has_border_check.setChecked(has_border)
            self.has_leader_check.setChecked(has_leader)
            self.bl_width_spin.setValue(border_width)
            self.bl_color_preview.setStyleSheet(f"background-color: {border_color}; border-radius: 4px;")
            self.bl_color_hex_label.setText(border_color.upper())
            self.current_border_color = border_color
            self.bl_properties_widget.setVisible(has_border or has_leader)
            
        if is_marker:
            self.anno_marker_style_combo.blockSignals(True)
            self.anno_marker_style_combo.setCurrentIndex(0 if marker_style == "square" else 1)
            self.anno_marker_style_combo.blockSignals(False)
            
            self.anno_color_group.blockSignals(True)
            for btn, hex_color in zip(self.anno_color_buttons, self.anno_palette_colors):
                if hex_color.lower() == color_hex.lower():
                    btn.setChecked(True)
                else:
                    btn.setChecked(False)
            self.anno_color_group.blockSignals(False)
            self.current_color = color_hex
            
            self.anno_marker_opacity_slider.blockSignals(True)
            self.anno_marker_opacity_slider.setValue(stroke_opacity)
            self.anno_marker_opacity_label.setText(f"{stroke_opacity}%")
            self.anno_marker_opacity_slider.blockSignals(False)
        
        self.delete_btn.setVisible(True)
        self.setEnabled(True)
        self._block_signals = False

    def set_multi_selection(self, item_ids):
        """複数オブジェクト選択時のパネル表示を設定する（タイトルと一括削除ボタンのみ表示）"""
        self._block_signals = True
        self.current_item_id = None
        self.current_item_type = None
        self.selected_item_ids = list(item_ids)
        count = len(self.selected_item_ids)
        self.type_title.setText(f"複数選択中 ({count}件)")
        self.sub_title.setText("一括移動・一括削除が可能です")
        self.sub_title.setVisible(True)
        self.appearance_container.setVisible(False)
        self.fill_container.setVisible(False)
        self.fill_color_widget.setVisible(False)
        self.marker_container.setVisible(False)
        self.line_container.setVisible(False)
        self.arc_container.setVisible(False)
        self.calc_container.setVisible(False)
        self.set_calculated_state(False)
        self.node_edit_container.setVisible(False)
        self.text_container.setVisible(False)
        self.border_leader_container.setVisible(False)
        self.marker_anno_container.setVisible(False)
        self.node_edit_btn.blockSignals(True)
        self.node_edit_btn.setChecked(False)
        self.node_edit_btn.setText("📐 頂点を編集")
        self.node_edit_btn.blockSignals(False)
        self.label_edit_btn.setVisible(False)
        self.label_edit_btn.blockSignals(True)
        self.label_edit_btn.setChecked(False)
        self.label_edit_btn.setText("🏷️ ラベル位置を編集")
        self.label_edit_btn.blockSignals(False)
        self.delete_btn.setText(f"選択した {count} 件を削除")
        self.delete_btn.setVisible(True)
        self.setEnabled(True)
        self._block_signals = False

    def clear_panel(self):
        self._block_signals = True
        self.current_item_id = None
        self.selected_item_ids = []
        self.current_item_type = None
        self.type_title.setText("要素を選択してください")
        self.sub_title.setText("選択中の要素")
        self.delete_btn.setText("この要素を削除")
        self.sub_title.setVisible(False)
        self.text_edit.setPlainText("")
        self.color_preview.setStyleSheet("background-color: transparent; border: 1px solid #3d3d5c;")
        self.appearance_container.setVisible(False)
        self.fill_container.setVisible(False)
        self.fill_color_widget.setVisible(False)
        self.marker_container.setVisible(False)
        self.line_container.setVisible(False)
        self.arc_container.setVisible(False)
        self.calc_container.setVisible(False)
        self.set_calculated_state(False)
        self.node_edit_container.setVisible(False)
        self.text_container.setVisible(False)
        self.label_edit_btn.setVisible(False)
        self.border_leader_container.setVisible(False)
        self.marker_anno_container.setVisible(False)
        self.delete_btn.setVisible(False)
        self.node_edit_btn.blockSignals(True)
        self.node_edit_btn.setChecked(False)
        self.node_edit_btn.setText("📐 頂点を編集")
        self.node_edit_btn.blockSignals(False)
        self.label_edit_btn.blockSignals(True)
        self.label_edit_btn.setChecked(False)
        self.label_edit_btn.setText("🏷️ ラベル位置を編集")
        self.label_edit_btn.blockSignals(False)
        self.setEnabled(False)
        self._block_signals = False

    def _can_edit_label(self, item_type, text) -> bool:
        return item_type in self.LABEL_EDITABLE_TYPES and bool((text or "").strip())

    def update_label_edit_visibility(self, text: str):
        can_edit = self._can_edit_label(self.current_item_type, text)
        self.label_edit_btn.setVisible(can_edit)
        if not can_edit and self.label_edit_btn.isChecked():
            self.set_label_edit_active(False)

    def _on_text_changed(self):
        if not self._block_signals and self.current_item_id:
            new_text = self.text_edit.toPlainText()
            self.update_label_edit_visibility(new_text)
            self.attribute_changed.emit(self.current_item_id, {"text": new_text})

    def _on_font_family_changed(self, font):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"font_family": font.family()})

    def _on_font_size_changed(self, size):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"font_size": size})

    def _on_line_width_changed(self, width):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"line_width": width})

    def _on_opacity_changed(self, opacity):
        self.opacity_label.setText(f"{opacity}%")
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"stroke_opacity": opacity})

    def _on_fill_opacity_changed(self, opacity):
        self.fill_opacity_label.setText(f"{opacity}%")
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"fill_opacity": opacity})

    def _on_color_clicked(self):
        if not self.current_item_id:
            return
        popup = ColorPickerPopup(self, current_color=self.current_color, allow_none=False, title="カラー")
        popup.color_selected.connect(self._apply_color)
        popup.show_below(self.color_preview)

    def _apply_color(self, hex_color: str):
        if not hex_color or not self.current_item_id:
            return
        self.color_preview.setStyleSheet(f"background-color: {hex_color}; border: 1px solid #666; border-radius: 4px;")
        self.color_hex_label.setText(hex_color.upper())
        self.current_color = hex_color

        attrs = {"color": hex_color}
        # 塗り対応図形かつ連動チェックがONの場合、塗りの色も同期
        if self.fill_link_check.isChecked() and self.current_item_type in ["polygon", "circle", "cloud"]:
            self.current_fill_color = hex_color

            self.fill_color_preview.setStyleSheet(f"background-color: {hex_color}; border-radius: 4px;")
            self.fill_color_hex_label.setText(hex_color.upper())
            attrs["fill_color"] = hex_color
            if self.fill_opacity_slider.value() == 0:
                self._block_signals = True
                self.fill_opacity_slider.setValue(30)
                self.fill_opacity_label.setText("30%")
                self._block_signals = False
                attrs["fill_opacity"] = 30
        self.attribute_changed.emit(self.current_item_id, attrs)

    def _on_fill_color_clicked(self):
        if not self.current_item_id:
            return
        initial = self.current_fill_color if self.current_fill_color else self.current_color
        popup = ColorPickerPopup(self, current_color=initial, allow_none=True, title="塗りの色")
        popup.color_selected.connect(self._apply_fill_color)
        popup.show_below(self.fill_color_preview)

    def _apply_fill_color(self, hex_color: str):
        if not self.current_item_id:
            return
        if not hex_color:
            self._on_fill_color_cleared()
            return

        # 線の色と異なる色に手動変更した場合、連動を解除
        if self.fill_link_check.isChecked() and hex_color.lower() != self.current_color.lower():
            self.fill_link_check.blockSignals(True)
            self.fill_link_check.setChecked(False)
            self.fill_link_check.blockSignals(False)

        self.fill_color_preview.setStyleSheet(f"background-color: {hex_color}; border-radius: 4px;")
        self.fill_color_hex_label.setText(hex_color.upper())
        self.current_fill_color = hex_color
        attrs = {"fill_color": hex_color}
        if self.fill_opacity_slider.value() == 0:
            self._block_signals = True
            self.fill_opacity_slider.setValue(30)
            self.fill_opacity_label.setText("30%")
            self._block_signals = False
            attrs["fill_opacity"] = 30
        self.attribute_changed.emit(self.current_item_id, attrs)

    def _on_fill_color_cleared(self):
        if not self.current_item_id:
            return
        if self.fill_link_check.isChecked():
            self.fill_link_check.blockSignals(True)
            self.fill_link_check.setChecked(False)
            self.fill_link_check.blockSignals(False)
        self.current_fill_color = ""
        self.fill_color_preview.setStyleSheet("background-color: transparent; border: 1px solid #3d3d5c; border-radius: 4px;")
        self.fill_color_hex_label.setText("なし")
        self._block_signals = True
        self.fill_opacity_slider.setValue(0)
        self.fill_opacity_label.setText("0%")
        self._block_signals = False
        self.attribute_changed.emit(self.current_item_id, {"fill_color": "", "fill_opacity": 0})

    def _on_fill_link_toggled(self, checked: bool):
        if not self.current_item_id:
            return
        if checked:
            self.current_fill_color = self.current_color
            self.fill_color_preview.setStyleSheet(f"background-color: {self.current_color}; border-radius: 4px;")
            self.fill_color_hex_label.setText(self.current_color.upper())
            attrs = {"fill_color": self.current_color}
            if self.fill_opacity_slider.value() == 0:
                self._block_signals = True
                self.fill_opacity_slider.setValue(30)
                self.fill_opacity_label.setText("30%")
                self._block_signals = False
                attrs["fill_opacity"] = 30
            self.attribute_changed.emit(self.current_item_id, attrs)

    def _on_start_marker_changed(self, index):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"start_marker": self._start_marker_values[index]})

    def _on_end_marker_changed(self, index):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"end_marker": self._end_marker_values[index]})

    def _on_center_marker_changed(self, index):
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"center_marker": self._center_marker_values[index]})

    def _on_calc_toggled(self, checked: bool):
        if not self._block_signals and self.current_item_id:
            self.calculate_requested.emit(self.current_item_id, checked)

    def set_calculated_state(self, active: bool):
        """シグナルを発火せずに計算表示トグルの状態を同期する"""
        self.calc_btn.blockSignals(True)
        self.calc_btn.setChecked(bool(active))
        self.calc_btn.blockSignals(False)

    def _on_delete_clicked(self):
        if len(self.selected_item_ids) > 1:
            ids = list(self.selected_item_ids)
            self.delete_multiple_requested.emit(ids)
            self.clear_panel()
            return
        if self.current_item_id:
            self.delete_requested.emit(self.current_item_id)
            self.clear_panel()

    def _on_node_edit_toggled(self, checked):
        if not self._block_signals and self.current_item_id:
            if checked:
                self.node_edit_btn.setText("✅ 編集完了")
            else:
                self.node_edit_btn.setText("📐 頂点を編集")
            self.node_edit_toggled.emit(self.current_item_id, checked)

    def set_node_edit_active(self, active):
        if self.current_item_id or not active:
            self._block_signals = True
            self.node_edit_btn.blockSignals(True)
            self.node_edit_btn.setChecked(active)
            if active:
                self.node_edit_btn.setText("✅ 編集完了")
            else:
                self.node_edit_btn.setText("📐 頂点を編集")
            self.node_edit_btn.blockSignals(False)
            self._block_signals = False

    def _on_label_edit_toggled(self, checked):
        if not self._block_signals and self.current_item_id:
            if checked:
                self.label_edit_btn.setText("✅ 編集完了")
            else:
                self.label_edit_btn.setText("🏷️ ラベル位置を編集")
            self.label_edit_toggled.emit(self.current_item_id, checked)

    def set_label_edit_active(self, active):
        if self.current_item_id or not active:
            self._block_signals = True
            self.label_edit_btn.blockSignals(True)
            self.label_edit_btn.setChecked(active)
            if active:
                self.label_edit_btn.setText("✅ 編集完了")
            else:
                self.label_edit_btn.setText("🏷️ ラベル位置を編集")
            self.label_edit_btn.blockSignals(False)
            self._block_signals = False

    def _on_border_leader_ui_changed(self, *args):
        if not self._block_signals and self.current_item_id:
            has_b = self.has_border_check.isChecked()
            has_l = self.has_leader_check.isChecked()
            b_wid = self.bl_width_spin.value()
            
            # Enable/disable sub-panels dynamically
            self.bl_properties_widget.setVisible(has_b or has_l)
            self.node_edit_container.setVisible(has_l)
            
            self.attribute_changed.emit(self.current_item_id, {
                "has_border": has_b,
                "has_leader": has_l,
                "border_width": b_wid,
                "border_color": self.current_border_color
            })

    def _on_bl_color_clicked(self):
        if not self.current_item_id: return
        color = QColorDialog.getColor(QColor(self.current_border_color))
        if color.isValid():
            hex_color = color.name()
            self.bl_color_preview.setStyleSheet(f"background-color: {hex_color}; border-radius: 4px;")
            self.bl_color_hex_label.setText(hex_color.upper())
            self.current_border_color = hex_color
            self._on_border_leader_ui_changed()

    def _on_anno_marker_style_changed(self, index):
        if not self._block_signals and self.current_item_id:
            style = "square" if index == 0 else "check"
            self.attribute_changed.emit(self.current_item_id, {"marker_style": style})

    def _on_anno_marker_color_changed(self, hex_color):
        if not self._block_signals and self.current_item_id:
            self.current_color = hex_color
            for btn, c in zip(self.anno_color_buttons, self.anno_palette_colors):
                btn.setStyleSheet(f"QPushButton {{ background-color: {c}; border-radius: 9px; border: 1px solid #555; }} "
                                  f"QPushButton:checked {{ border: 2px solid #ffffff; }}")
            self.attribute_changed.emit(self.current_item_id, {"color": hex_color})

    def _on_anno_marker_opacity_changed(self, value):
        self.anno_marker_opacity_label.setText(f"{value}%")
        if not self._block_signals and self.current_item_id:
            self.attribute_changed.emit(self.current_item_id, {"stroke_opacity": value})

    def _on_arc_ui_changed(self):
        if not self._block_signals and self.current_item_id:
            show_radial = self.arc_radial_line_check.isChecked()
            self.attribute_changed.emit(self.current_item_id, {
                "show_radial_line": show_radial
            })
            
    def _on_arc_span_slider_changed(self, val):
        if not self._block_signals:
            self._block_signals = True
            self.arc_span_spin.setValue(val)
            self._block_signals = False
            if self.current_item_id:
                self.attribute_changed.emit(self.current_item_id, {"arc_span": float(val)})
                
    def _on_arc_span_spin_changed(self, val):
        if not self._block_signals:
            self._block_signals = True
            self.arc_span_slider.setValue(val)
            self._block_signals = False
            if self.current_item_id:
                self.attribute_changed.emit(self.current_item_id, {"arc_span": float(val)})

