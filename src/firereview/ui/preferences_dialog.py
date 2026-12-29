from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, QLabel,
    QFrame, QRadioButton, QComboBox, QPushButton,
    QMessageBox, QDialogButtonBox, QGroupBox
)

from ..services.file_association import (
    AssociationState,
    AssociationStatus,
    FileAssociationService,
)


class PreferencesDialog(QDialog):
    TAB_GENERAL = 0
    TAB_CALIBRATION = 1
    TAB_ASSOCIATION = 2

    trigger_canvas_calibration = Signal(bool)  # True = all pages, False = current page only
    settings_updated = Signal()

    def __init__(
        self,
        parent,
        model,
        current_page,
        total_pages,
        dpi=150.0,
        association_service=None,
        initial_tab: int = TAB_GENERAL,
    ):
        super().__init__(parent)
        self.main_window = parent
        self.model = model
        self.current_page = current_page
        self.total_pages = total_pages
        self.dpi = dpi
        self.association_service = association_service or FileAssociationService()
        self._initial_tab = initial_tab

        self.selected_unit = self.model.unit

        self.setWindowTitle("環境設定")
        self.setMinimumSize(500, 500)
        self.resize(520, 520)
        self.setStyleSheet("""
            QDialog {
                background-color: #1e1e2e;
            }
            QLabel {
                color: #ffffff;
                border: none;
            }
            QTabWidget::pane {
                border: 1px solid #333344;
                background-color: #1e1e2d;
                border-radius: 6px;
            }
            QTabBar::tab {
                background-color: #151521;
                color: #888899;
                border: 1px solid #333344;
                border-bottom: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                padding: 8px 16px;
                font-weight: bold;
            }
            QTabBar::tab:selected {
                background-color: #1e1e2d;
                color: #ffffff;
                border-bottom: 2px solid #7c4dff;
            }
            QTabBar::tab:hover {
                background-color: #242438;
            }
            QGroupBox {
                border: 1px solid #333344;
                border-radius: 6px;
                margin-top: 12px;
                font-weight: bold;
                color: #aaaacc;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }
            QRadioButton {
                color: #ffffff;
                font-size: 12px;
                spacing: 8px;
            }
            QRadioButton:hover {
                color: #ffffff;
            }
            QRadioButton::indicator {
                width: 16px;
                height: 16px;
                border-radius: 9px;
                border: 2px solid #777799;
                background-color: #242436;
            }
            QRadioButton::indicator:hover {
                border-color: #9999cc;
            }
            QRadioButton::indicator:checked {
                border: 2px solid #7c4dff;
                background-color: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5, stop: 0 #7c4dff, stop: 0.55 #7c4dff, stop: 0.6 transparent, stop: 1 transparent);
            }
            QRadioButton::indicator:disabled {
                border: 2px solid #444455;
                background-color: #1a1a26;
            }
        """)

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)

        # Tab Widget
        self.tabs = QTabWidget()
        self.tab_general = QWidget()
        self.tab_calibration = QWidget()
        self.tab_association = QWidget()

        self._setup_general_tab()
        self._setup_calibration_tab()
        self._setup_association_tab()

        self.tabs.addTab(self.tab_general, "全般（単位設定）")
        self.tabs.addTab(self.tab_calibration, "キャリブレーション")
        self.tabs.addTab(self.tab_association, "関連付け")
        if (
            isinstance(self._initial_tab, int)
            and not isinstance(self._initial_tab, bool)
            and 0 <= self._initial_tab < self.tabs.count()
        ):
            self.tabs.setCurrentIndex(self._initial_tab)
        layout.addWidget(self.tabs)

        # Standard dialog buttons (OK / Cancel)
        self.button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.button_box.setStyleSheet("""
            QPushButton {
                background-color: #2a2a3d;
                color: #ffffff;
                border: 1px solid #555566;
                border-radius: 4px;
                padding: 6px 20px;
            }
            QPushButton:hover {
                background-color: #7c4dff;
                border-color: #7c4dff;
            }
        """)
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def _setup_general_tab(self):
        layout = QVBoxLayout(self.tab_general)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        title = QLabel("表示単位を選択してください")
        title.setStyleSheet("font-size: 13px; color: #aaaacc; font-weight: bold;")
        layout.addWidget(title)

        def _card_style(active):
            border = "#7c4dff" if active else "#333355"
            bg = "#2e2e45" if active else "#1e1e2e"
            return f"QFrame {{ background-color: {bg}; border: 2px solid {border}; border-radius: 8px; }}"

        # Create Unit Selection Cards
        self.m_card = QFrame()
        self.m_card.setStyleSheet(_card_style(self.selected_unit == 'm'))
        self.m_card.setCursor(Qt.PointingHandCursor)
        m_layout = QHBoxLayout(self.m_card)
        m_layout.setContentsMargins(15, 12, 15, 12)
        m_text_col = QVBoxLayout()
        m_lbl = QLabel("m (メートル)")
        m_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #ffffff;")
        m_desc = QLabel("土木・建築図面の広範囲な計測に適しています。")
        m_desc.setStyleSheet("font-size: 11px; color: #888899;")
        m_text_col.addWidget(m_lbl)
        m_text_col.addWidget(m_desc)
        m_layout.addLayout(m_text_col)
        m_layout.addStretch()
        self.m_check = QLabel("✓" if self.selected_unit == 'm' else "")
        self.m_check.setStyleSheet("font-size: 20px; font-weight: bold; color: #7c4dff;")
        m_layout.addWidget(self.m_check)

        self.mm_card = QFrame()
        self.mm_card.setStyleSheet(_card_style(self.selected_unit == 'mm'))
        self.mm_card.setCursor(Qt.PointingHandCursor)
        mm_layout = QHBoxLayout(self.mm_card)
        mm_layout.setContentsMargins(15, 12, 15, 12)
        mm_text_col = QVBoxLayout()
        mm_lbl = QLabel("mm (ミリメートル)")
        mm_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #ffffff;")
        mm_desc = QLabel("詳細設計図面や、高精度な計測に適しています。")
        mm_desc.setStyleSheet("font-size: 11px; color: #888899;")
        mm_text_col.addWidget(mm_lbl)
        mm_text_col.addWidget(mm_desc)
        mm_layout.addLayout(mm_text_col)
        mm_layout.addStretch()
        self.mm_check = QLabel("✓" if self.selected_unit == 'mm' else "")
        self.mm_check.setStyleSheet("font-size: 20px; font-weight: bold; color: #7c4dff;")
        mm_layout.addWidget(self.mm_check)

        # Mouse click events to toggle unit selection
        def _select_unit(unit_key):
            self.selected_unit = unit_key
            is_m = (unit_key == 'm')
            self.m_card.setStyleSheet(_card_style(is_m))
            self.m_check.setText("✓" if is_m else "")
            self.mm_card.setStyleSheet(_card_style(not is_m))
            self.mm_check.setText("✓" if not is_m else "")

        self.m_card.mousePressEvent = lambda event: _select_unit('m')
        self.mm_card.mousePressEvent = lambda event: _select_unit('mm')

        layout.addWidget(self.m_card)
        layout.addWidget(self.mm_card)
        layout.addStretch()

    def _setup_calibration_tab(self):
        layout = QVBoxLayout(self.tab_calibration)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        # 1. Current Calibration Status
        self.status_group = QGroupBox("現在のキャリブレーション状態")
        status_layout = QVBoxLayout(self.status_group)
        status_layout.setContentsMargins(12, 12, 12, 12)
        
        self.lbl_current_page_status = QLabel("現在のページ: 未設定")
        self.lbl_current_page_status.setStyleSheet("font-size: 12px; color: #ffffff;")
        status_layout.addWidget(self.lbl_current_page_status)
        
        layout.addWidget(self.status_group)

        # 2. Calibration Scope (Current vs All)
        self.scope_group = QGroupBox("適用範囲設定")
        scope_layout = QHBoxLayout(self.scope_group)
        scope_layout.setContentsMargins(15, 12, 15, 12)
        
        self.rad_scope_current = QRadioButton("現在のページのみに適用")
        self.rad_scope_all = QRadioButton("すべてのページに適用")
        self.rad_scope_current.setChecked(True)
        
        scope_layout.addWidget(self.rad_scope_current)
        scope_layout.addWidget(self.rad_scope_all)
        
        layout.addWidget(self.scope_group)

        # 3. Calibration Methods
        self.method_group = QGroupBox("キャリブレーション方法の選択")
        method_layout = QVBoxLayout(self.method_group)
        method_layout.setContentsMargins(15, 15, 15, 15)
        method_layout.setSpacing(12)

        # Method A: 1/N Ratio Input
        ratio_title = QLabel("方法A: 縮尺比率 (1/N) を直接入力")
        ratio_title.setStyleSheet("font-weight: bold; color: #7c4dff;")
        method_layout.addWidget(ratio_title)

        h_ratio_layout = QHBoxLayout()
        lbl_one_over = QLabel("縮尺比率 =  1 / ")
        lbl_one_over.setStyleSheet("font-size: 14px; font-weight: bold;")
        h_ratio_layout.addWidget(lbl_one_over)

        self.ratio_combo = QComboBox()
        self.ratio_combo.setEditable(True)
        self.ratio_combo.addItems(["10", "20", "30", "50", "100", "200", "250", "300", "500", "600", "1000"])
        self.ratio_combo.setCurrentText("100")
        self.ratio_combo.setStyleSheet("""
            QComboBox {
                background-color: #2a2a3d;
                border: 1px solid #3d3d5c;
                border-radius: 4px;
                padding: 4px 10px;
                color: white;
                font-size: 14px;
                font-weight: bold;
                min-width: 100px;
            }
        """)
        h_ratio_layout.addWidget(self.ratio_combo)
        
        self.btn_apply_ratio = QPushButton("比率を適用")
        self.btn_apply_ratio.setStyleSheet("""
            QPushButton {
                background-color: #7c4dff;
                color: white;
                font-weight: bold;
                border-radius: 4px;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background-color: #966eff;
            }
        """)
        self.btn_apply_ratio.clicked.connect(self._apply_ratio_calibration)
        h_ratio_layout.addWidget(self.btn_apply_ratio)
        method_layout.addLayout(h_ratio_layout)

        # Separator line
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setFrameShadow(QFrame.Sunken)
        sep.setStyleSheet("background-color: #333344; max-height: 1px; border: none; margin: 5px 0;")
        method_layout.addWidget(sep)

        # Method B: 2-Point Selection
        twopt_title = QLabel("方法B: 図面上の2点間で指定")
        twopt_title.setStyleSheet("font-weight: bold; color: #7c4dff;")
        method_layout.addWidget(twopt_title)

        self.btn_canvas_calib = QPushButton("図面上で2点を指定してキャリブレーションを開始")
        self.btn_canvas_calib.setStyleSheet("""
            QPushButton {
                background-color: #2a2a3d;
                border: 1px solid #3d3d5c;
                border-radius: 4px;
                padding: 8px;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #3d3d5c;
                border-color: #7c4dff;
            }
        """)
        self.btn_canvas_calib.clicked.connect(self._start_canvas_calibration)
        method_layout.addWidget(self.btn_canvas_calib)

        layout.addWidget(self.method_group)
        layout.addStretch()

        self.update_status_display()

    def update_status_display(self):
        # Update current calibration status text
        is_calibrated = self.model.is_page_calibrated(self.current_page)
        if is_calibrated:
            scale_factor = self.model.get_scale_factor(self.current_page)
            ratio_text = self._format_scale_ratio(scale_factor)
            status_str = f"現在のページ (P.{self.current_page + 1}): キャリブレーション済み ({ratio_text})"
        else:
            status_str = f"現在のページ (P.{self.current_page + 1}): 未キャリブレーション"
        self.lbl_current_page_status.setText(status_str)

    def _format_scale_ratio(self, scale_factor):
        mm_per_pixel_on_pdf = 25.4 / self.dpi
        if scale_factor <= 0 or mm_per_pixel_on_pdf <= 0:
            return ""
        ratio = scale_factor / mm_per_pixel_on_pdf
        rounded = round(ratio)
        
        # Use tolerance constant from MainWindow if available
        tolerance = getattr(self.main_window, "SCALE_RATIO_ROUNDING_TOLERANCE", 0.05)
        if abs(ratio - rounded) < tolerance:
            return f"1/{rounded}"
        return f"1/{ratio:.1f}"

    def _apply_ratio_calibration(self):
        ratio_str = self.ratio_combo.currentText().strip()
        try:
            ratio_denominator = float(ratio_str)
        except ValueError:
            QMessageBox.critical(self, "エラー", "縮尺比率の分母には有効な数値を入力してください。")
            return

        if ratio_denominator <= 0:
            QMessageBox.critical(self, "エラー", "縮尺比率は0より大きい数値を入力してください。")
            return

        all_pages = self.rad_scope_all.isChecked()
        
        success = self.model.set_calibration_by_ratio(
            ratio_denominator,
            dpi=self.dpi,
            page_num=self.current_page,
            all_pages=all_pages,
            total_pages=self.total_pages
        )

        if success:
            QMessageBox.information(self, "完了", "縮尺比率によるキャリブレーションを適用しました。")
            self.update_status_display()
            self.settings_updated.emit()
        else:
            QMessageBox.critical(self, "エラー", "キャリブレーションの適用に失敗しました。")

    def _start_canvas_calibration(self):
        all_pages = self.rad_scope_all.isChecked()
        self.trigger_canvas_calibration.emit(all_pages)

    def _setup_association_tab(self):
        layout = QVBoxLayout(self.tab_association)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        desc = QLabel(
            "Windows エクスプローラーで .frpdf ファイルをダブルクリックして "
            "FireReviewPDF で開けるようにします（管理者権限不要）。"
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("font-size: 12px; color: #aaaacc;")
        layout.addWidget(desc)

        self.assoc_group = QGroupBox("現在の関連付け状態")
        group_layout = QVBoxLayout(self.assoc_group)
        group_layout.setContentsMargins(15, 15, 15, 15)
        group_layout.setSpacing(8)

        self.lbl_assoc_status = QLabel()
        group_layout.addWidget(self.lbl_assoc_status)

        cmd_title = QLabel("登録済みコマンド:")
        cmd_title.setStyleSheet("font-size: 11px; color: #aaaacc;")
        group_layout.addWidget(cmd_title)

        self.lbl_assoc_command = QLabel()
        self.lbl_assoc_command.setWordWrap(True)
        self.lbl_assoc_command.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_assoc_command.setStyleSheet(
            "font-size: 11px; color: #ffffff; background-color: #151521; "
            "border: 1px solid #333344; border-radius: 4px; padding: 6px;"
        )
        group_layout.addWidget(self.lbl_assoc_command)

        self.lbl_assoc_notice = QLabel()
        self.lbl_assoc_notice.setWordWrap(True)
        self.lbl_assoc_notice.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_assoc_notice.setStyleSheet("font-size: 11px; color: #cccccc;")
        group_layout.addWidget(self.lbl_assoc_notice)

        layout.addWidget(self.assoc_group)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_register_assoc = QPushButton(".frpdf を関連付ける（登録／更新）")
        self.btn_register_assoc.setStyleSheet("""
            QPushButton {
                background-color: #7c4dff;
                color: white;
                font-weight: bold;
                border-radius: 4px;
                padding: 8px 12px;
            }
            QPushButton:hover {
                background-color: #966eff;
            }
            QPushButton:disabled {
                background-color: #262638;
                color: #666677;
            }
        """)
        self.btn_register_assoc.clicked.connect(self._on_register_association)
        btn_layout.addWidget(self.btn_register_assoc)

        self.btn_unregister_assoc = QPushButton("関連付けを解除する")
        self.btn_unregister_assoc.setStyleSheet("""
            QPushButton {
                background-color: #2a2a3d;
                border: 1px solid #555566;
                color: #ffffff;
                font-weight: bold;
                border-radius: 4px;
                padding: 8px 12px;
            }
            QPushButton:hover {
                background-color: #3d3d5c;
                border-color: #7c4dff;
            }
            QPushButton:disabled {
                background-color: #1c1c29;
                border-color: #333344;
                color: #666677;
            }
        """)
        self.btn_unregister_assoc.clicked.connect(self._on_unregister_association)
        btn_layout.addWidget(self.btn_unregister_assoc)

        layout.addLayout(btn_layout)
        layout.addStretch()

        self._refresh_association_status()

    def _refresh_association_status(self, status: Optional[AssociationStatus] = None):
        if status is None:
            status = self.association_service.get_status()
        state_labels = {
            AssociationState.REGISTERED: ("状態: 登録済み", "#4caf50"),
            AssociationState.NOT_REGISTERED: ("状態: 未登録", "#ffca28"),
            AssociationState.DIFFERENT_PATH: ("状態: 別パス／別アプリで登録済み", "#ff9800"),
            AssociationState.UNSUPPORTED: ("状態: 非対応（Windows 専用）", "#888899"),
        }
        label_text, color = state_labels.get(status.state, ("状態: 不明", "#ffffff"))
        self.lbl_assoc_status.setText(label_text)
        self.lbl_assoc_status.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {color};")
        self.lbl_assoc_command.setText(status.registered_command or "なし")

        notice_lines = [status.message]
        if status.current_exe_path:
            prefix = "現在の EXE" if status.is_frozen else "現在の実行パス"
            notice_lines.append(f"{prefix}: {status.current_exe_path}")
        self.lbl_assoc_notice.setText("\n".join(notice_lines))

        self.btn_register_assoc.setEnabled(status.can_register)
        self.btn_unregister_assoc.setEnabled(status.can_unregister)

    def _on_register_association(self):
        try:
            status = self.association_service.register()
        except Exception as e:
            self._refresh_association_status()
            QMessageBox.critical(self, "エラー", f".frpdf の関連付け登録に失敗しました:\n{e}")
            return
        self._refresh_association_status(status)
        QMessageBox.information(
            self,
            "関連付け完了",
            ".frpdf ファイルを現在の FireReviewPDF に関連付けました。",
        )

    def _on_unregister_association(self):
        try:
            status = self.association_service.unregister()
        except Exception as e:
            self._refresh_association_status()
            QMessageBox.critical(self, "エラー", f".frpdf の関連付け解除に失敗しました:\n{e}")
            return
        self._refresh_association_status(status)
        QMessageBox.information(
            self,
            "関連付け解除",
            ".frpdf ファイルの関連付けを解除しました。",
        )

    def _on_accept(self):
        # Apply Unit Change if changed
        if self.selected_unit != self.model.unit:
            self.main_window.apply_unit_change(self.selected_unit)
            self.settings_updated.emit()
        self.accept()
