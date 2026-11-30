import json
import pytest
from PySide6.QtCore import Qt, QPointF, QEvent, QMimeData, QObject, Signal, QByteArray
from PySide6.QtGui import QKeyEvent, QKeySequence, QMouseEvent, QPixmap, QTextCursor
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QMessageBox

from firereview.controllers import BatchAddCommand, BatchRemoveCommand
from firereview.main_window import MainWindow
from firereview.models import Annotation
from firereview.services.clipboard_service import CLIPBOARD_MIME_TYPE, ClipboardService
from firereview.ui.canvas.enums import ToolMode


class FakeClipboard(QObject):
    """Windows OSクリップボード競合を回避するための決定論的テスト用クリップボード"""

    dataChanged = Signal()

    def __init__(self):
        super().__init__()
        self._mime_data = None

    def setMimeData(self, mime_data: QMimeData, mode=None):
        self._mime_data = mime_data
        self.dataChanged.emit()

    def mimeData(self, mode=None):
        return self._mime_data

    def setText(self, text: str, mode=None):
        mime = QMimeData()
        mime.setText(text)
        self.setMimeData(mime)

    def text(self, mode=None) -> str:
        if self._mime_data is not None and self._mime_data.hasText():
            return self._mime_data.text()
        return ""

    def clear(self, mode=None):
        self._mime_data = None
        self.dataChanged.emit()


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)


@pytest.fixture(autouse=True)
def fake_clipboard(monkeypatch):
    cb = FakeClipboard()
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: cb))
    yield cb
    cb.clear()


def _setup_multipage_window(qtbot, monkeypatch, page_count=3, width=600, height=600):
    win = MainWindow()
    qtbot.addWidget(win)
    win.resize(900, 700)

    pix = QPixmap(width, height)
    pix.fill(Qt.white)

    monkeypatch.setattr(win.pdf_handler, "get_page_count", lambda: page_count)
    monkeypatch.setattr(
        win.pdf_handler,
        "get_page_pixmap",
        lambda page_idx, dpi=150, grayscale=False: pix if 0 <= page_idx < page_count else None,
    )
    win.navigator.set_page_count(page_count)
    win.update_page_view()
    win.set_tool(ToolMode.SELECT)
    return win


@pytest.fixture
def window(qtbot, monkeypatch):
    win = _setup_multipage_window(qtbot, monkeypatch, page_count=3, width=600, height=600)
    yield win
    win.set_dirty(False)
    win.close()


def send_key(widget, key, modifiers=Qt.NoModifier):
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, modifiers)
    widget.keyPressEvent(ev)


def right_click_scene(canvas, scene_pt: QPointF):
    vp_pt = canvas.mapFromScene(scene_pt)
    ev = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(vp_pt),
        QPointF(canvas.viewport().mapToGlobal(vp_pt)),
        Qt.RightButton,
        Qt.RightButton,
        Qt.NoModifier,
    )
    canvas.mousePressEvent(ev)


def _select_ids(win: MainWindow, ids: list):
    win.set_tool(ToolMode.SELECT)
    win.canvas.select_annotations(ids)
    win.on_selection_changed(ids)


class TestCopyCutPasteAllTypes:
    def test_copy_paste_all_nine_annotation_types(self, window):
        """全9種類の注釈について単一コピー＆貼り付けで全属性複製とUUID再採番が行われる"""
        # 1. line
        line_ann = window._add_to_model("line", [QPointF(20, 20), QPointF(100, 20)], text="L1")
        line_ann.color = "#ff0000"
        line_ann.line_width = 4
        window.canvas.render_single_annotation(line_ann) if hasattr(window.canvas, "render_single_annotation") else window.canvas_controller.render_single_annotation(line_ann)

        # 2. polyline
        window.tool_controller.current_start_marker = "circle"
        window.tool_controller.current_end_marker = "arrow"
        window.on_polyline_complete([QPointF(30, 50), QPointF(90, 50), QPointF(110, 80)])
        poly_line_ann = window.model.annotations[-1]

        # 3. polygon
        window.tool_controller.current_fill_color = "#00ff00"
        window.tool_controller.current_fill_opacity = 45
        window.on_polygon_complete([QPointF(150, 20), QPointF(220, 20), QPointF(220, 80)])
        polygon_ann = window.model.annotations[-1]

        # 4. cloud
        window.on_cloud_complete([QPointF(250, 20), QPointF(330, 20), QPointF(330, 90), QPointF(250, 90)])
        cloud_ann = window.model.annotations[-1]

        # 5. circle
        window.tool_controller.current_center_marker = "cross"
        window.on_circle_drag_complete(QPointF(100, 200), 35.0)
        circle_ann = window.model.annotations[-1]

        # 6. arc
        window.tool_controller.current_arc_span = 60.0
        window.tool_controller.current_arc_show_radial_line = True
        window.on_arc_drag_complete(QPointF(220, 200), 40.0, 30.0)
        arc_ann = window.model.annotations[-1]

        # 7. marker
        window.tool_controller.current_marker_style = "check"
        window.tool_controller.current_marker_color = "#2979ff"
        window.on_marker_complete(QPointF(320, 200))
        marker_ann = window.model.annotations[-1]

        # 8. text (枠線・引出線あり)
        window.on_text_editing_finished(QPointF(80, 300), "テスト注記", "", "BIZ UDゴシック", 16, "#ff1744")
        text_ann = window.model.annotations[-1]
        window.on_property_changed(
            text_ann.id,
            {
                "has_border": True,
                "border_color": "#00e676",
                "border_width": 3,
                "has_leader": True,
            },
        )
        window.on_canvas_item_points_updated(text_ann.id, [QPointF(80, 300), QPointF(150, 360)])

        # 9. legend
        window.on_legend_complete(QPointF(360, 280))
        legend_ann = window.model.annotations[-1]

        originals = [
            line_ann,
            poly_line_ann,
            polygon_ann,
            cloud_ann,
            circle_ann,
            arc_ann,
            marker_ann,
            text_ann,
            legend_ann,
        ]
        assert len(originals) == 9

        for orig in originals:
            orig_pts = [QPointF(p.x(), p.y()) for p in orig.points]
            _select_ids(window, [orig.id])

            send_key(window, Qt.Key_C, Qt.ControlModifier)
            send_key(window, Qt.Key_V, Qt.ControlModifier)

            pasted = window.model.annotations[-1]
            assert pasted.id != orig.id
            assert pasted.type == orig.type
            assert pasted.page_num == window.current_page
            assert pasted.color == orig.color
            assert len(pasted.points) == len(orig_pts)

            for p_new, p_old in zip(pasted.points, orig_pts):
                assert p_new.x() == pytest.approx(p_old.x() + 20.0)
                assert p_new.y() == pytest.approx(p_old.y() + 20.0)

            assert window.canvas.get_selected_annotation_ids() == [pasted.id]
            assert pasted.id in window.canvas.annotation_items

            if orig.type == "circle":
                assert pasted.radius_px == pytest.approx(orig.radius_px)
                assert pasted.center_marker == "cross"
            elif orig.type == "arc":
                assert pasted.radius_px == pytest.approx(orig.radius_px)
                assert pasted.arc_span == pytest.approx(60.0)
                assert pasted.show_radial_line is True
            elif orig.type == "marker":
                assert pasted.marker_style == "check"
            elif orig.type == "text":
                assert pasted.has_border is True
                assert pasted.border_color == "#00e676"
                assert pasted.border_width == 3
                assert pasted.has_leader is True
                assert pasted.points[1] == QPointF(170, 380)


class TestMultiSelectionAndPlacementRules:
    def test_multi_select_copy_paste_preserves_relative_positions_and_selection(self, window):
        """複数選択した注釈をコピー＆貼り付けすると相対位置を保って複製され全件選択状態になる"""
        window.on_marker_complete(QPointF(100, 100))
        window.on_marker_complete(QPointF(180, 150))
        m1, m2 = window.model.annotations

        _select_ids(window, [m1.id, m2.id])
        window.set_dirty(False)

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        assert window.is_dirty is False

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        assert len(window.model.annotations) == 4
        assert window.is_dirty is True

        p1, p2 = window.model.annotations[2], window.model.annotations[3]
        assert p1.points[0] == QPointF(120, 120)
        assert p2.points[0] == QPointF(200, 170)
        assert (p2.points[0] - p1.points[0]) == (m2.points[0] - m1.points[0])

        assert window.canvas.get_selected_annotation_ids() == [p1.id, p2.id]
        assert window.prop_panel.type_title.text() == "複数選択中 (2件)"
        assert window.navigator.selected_ids == {p1.id, p2.id}

    def test_consecutive_paste_staircase_offset_and_cut_first_paste_same_pos(self, window):
        """同一ページ連続貼付は階段状オフセット、切り取り直後の初回貼付は元座標に復元される"""
        window.on_marker_complete(QPointF(100, 100))
        m1 = window.model.annotations[0]
        _select_ids(window, [m1.id])

        # コピー後3回連続貼付: +20, +40, +60
        send_key(window, Qt.Key_C, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)

        assert window.model.annotations[1].points[0] == QPointF(120, 120)
        assert window.model.annotations[2].points[0] == QPointF(140, 140)
        assert window.model.annotations[3].points[0] == QPointF(160, 160)

        # 切り取り直後の初回貼付は (100, 100)、2回目は (120, 120)
        _select_ids(window, [m1.id])
        send_key(window, Qt.Key_X, Qt.ControlModifier)
        assert m1 not in window.model.annotations

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        restored = window.model.annotations[-1]
        assert restored.id != m1.id
        assert restored.points[0] == QPointF(100, 100)

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        second = window.model.annotations[-1]
        assert second.points[0] == QPointF(120, 120)

    def test_cross_page_paste_keeps_coordinates_on_first_paste_then_offsets(self, window):
        """別ページへの初回貼付は同じ座標を維持し、2回目以降はオフセットされる"""
        window.on_polygon_complete([QPointF(50, 60), QPointF(130, 60), QPointF(130, 120)])
        poly = window.model.annotations[0]
        _select_ids(window, [poly.id])

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        window.go_to_page(1)
        assert window.current_page == 1

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        pasted_first = window.model.annotations[-1]
        assert pasted_first.page_num == 1
        assert pasted_first.points == [QPointF(50, 60), QPointF(130, 60), QPointF(130, 120)]

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        pasted_second = window.model.annotations[-1]
        assert pasted_second.page_num == 1
        assert pasted_second.points == [QPointF(70, 80), QPointF(150, 80), QPointF(150, 140)]

    def test_boundary_clamp_keeps_group_inside_page(self, window):
        """ページ端の複数オブジェクトを貼付してもページ領域外へはみ出さず相対位置も崩れない"""
        window.on_marker_complete(QPointF(550, 550))
        window.on_marker_complete(QPointF(580, 580))
        m1, m2 = window.model.annotations
        _select_ids(window, [m1.id, m2.id])

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)

        p1, p2 = window.model.annotations[2], window.model.annotations[3]
        page_rect = window.canvas.background_item.boundingRect()
        group_rect = ClipboardService.compute_group_bounding_rect([p1, p2])
        assert group_rect is not None
        assert page_rect.contains(group_rect)
        assert (p2.points[0] - p1.points[0]) == QPointF(30, 30)

    def test_paste_at_centers_group_at_clicked_position(self, window):
        """「ここに貼り付け」で対象群の外接矩形中心が指定座標へ配置される"""
        window.on_marker_complete(QPointF(100, 100))
        window.on_marker_complete(QPointF(160, 140))
        m1, m2 = window.model.annotations
        _select_ids(window, [m1.id, m2.id])

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        window.on_paste_at(QPointF(350, 300))

        p1, p2 = window.model.annotations[2], window.model.annotations[3]
        group_rect = ClipboardService.compute_group_bounding_rect([p1, p2])
        assert group_rect.center().x() == pytest.approx(350.0)
        assert group_rect.center().y() == pytest.approx(300.0)
        assert (p2.points[0] - p1.points[0]) == QPointF(60, 40)


class TestOSClipboardAndCrossWindow:
    def test_os_clipboard_custom_mime_and_cross_window_paste(self, window, qtbot, monkeypatch):
        """カスタムMIMEのみでOSクリップボードに書き込まれ、別ウィンドウへ貼り付けできる"""
        window.on_circle_drag_complete(QPointF(140, 160), 25.0)
        circle = window.model.annotations[0]
        _select_ids(window, [circle.id])

        send_key(window, Qt.Key_C, Qt.ControlModifier)

        cb = QApplication.clipboard()
        mime = cb.mimeData()
        assert mime.hasFormat(CLIPBOARD_MIME_TYPE) is True
        assert mime.hasText() is False

        other_win = _setup_multipage_window(qtbot, monkeypatch, page_count=2, width=600, height=600)
        try:
            other_win._update_edit_actions_state()
            assert other_win.menubar.paste_action.isEnabled() is True

            send_key(other_win, Qt.Key_V, Qt.ControlModifier)
            assert len(other_win.model.annotations) == 1
            pasted = other_win.model.annotations[0]
            assert pasted.id != circle.id
            assert pasted.points[0] == QPointF(140, 160)
            assert pasted.radius_px == pytest.approx(25.0)
        finally:
            other_win.set_dirty(False)
            other_win.close()

    def test_external_clipboard_overwrite_disables_paste(self, window):
        """他アプリによるテキストコピーを模擬してクリップボードが上書きされると貼り付け無効になる"""
        window.on_marker_complete(QPointF(100, 100))
        _select_ids(window, [window.model.annotations[0].id])

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        assert window.menubar.paste_action.isEnabled() is True

        QApplication.clipboard().setText("external plain text")
        QApplication.processEvents()

        assert window.menubar.paste_action.isEnabled() is False
        before_count = len(window.model.annotations)
        window.paste()
        assert len(window.model.annotations) == before_count


class TestMeasurementAndMarkerSummarySync:
    def test_calculated_shapes_recalculate_or_reset_across_page_scales(self, window):
        """計算済み図形を別ページへ貼付時、キャリブレーション済みなら再計算・未キャリブならリセットされる"""
        # Page 0: 1/100, Page 1: 1/50, Page 2: 未キャリブレーション
        window.model.set_calibration_by_ratio(100, dpi=150.0, page_num=0, all_pages=False, total_pages=3)
        window.model.set_calibration_by_ratio(50, dpi=150.0, page_num=1, all_pages=False, total_pages=3)

        line_ann = window._add_to_model("line", [QPointF(50, 50), QPointF(200, 50)])
        window.canvas_controller.render_single_annotation(line_ann)
        window.on_calculate_requested(line_ann.id)

        window.on_polygon_complete([QPointF(50, 100), QPointF(150, 100), QPointF(150, 200), QPointF(50, 200)])
        poly_ann = window.model.annotations[-1]
        window.on_calculate_requested(poly_ann.id)

        window.on_circle_drag_complete(QPointF(300, 150), 40.0)
        circle_ann = window.model.annotations[-1]
        window.on_calculate_requested(circle_ann.id)

        window.on_arc_drag_complete(QPointF(420, 150), 50.0, 0.0)
        arc_ann = window.model.annotations[-1]
        window.on_calculate_requested(arc_ann.id)

        # 未計算図形の任意テキスト（保持されるべき）
        window.on_polyline_complete([QPointF(50, 250), QPointF(120, 250)])
        uncalc_ann = window.model.annotations[-1]
        window.on_property_changed(uncalc_ann.id, {"text": "注記A"})

        assert line_ann.is_calculated is True
        old_line_val = line_ann.real_value
        old_poly_val = poly_ann.real_value

        _select_ids(window, [line_ann.id, poly_ann.id, circle_ann.id, arc_ann.id, uncalc_ann.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)

        # Page 1 (1/50) へ貼り付け -> ピクセル寸法そのまま・実寸法は半分(面積は1/4)で再計算
        window.go_to_page(1)
        send_key(window, Qt.Key_V, Qt.ControlModifier)

        page1_anns = [a for a in window.model.annotations if a.page_num == 1]
        assert len(page1_anns) == 5
        p_line, p_poly, p_circle, p_arc, p_uncalc = page1_anns

        assert p_line.is_calculated is True
        assert p_line.points == line_ann.points
        assert p_line.real_value == pytest.approx(old_line_val * 0.5)
        assert p_line.text != line_ann.text

        assert p_poly.is_calculated is True
        assert p_poly.real_value == pytest.approx(old_poly_val * 0.25)

        assert p_circle.is_calculated is True
        assert p_circle.radius_px == pytest.approx(40.0)
        assert p_circle.real_value == pytest.approx(circle_ann.real_value * 0.5)

        assert p_arc.is_calculated is True
        assert p_arc.radius_px == pytest.approx(50.0)
        assert p_arc.real_value == pytest.approx(arc_ann.real_value * 0.5)

        assert p_uncalc.is_calculated is False
        assert p_uncalc.text == "注記A"

        # Page 2 (未キャリブレーション) へ貼り付け -> 計算済み図形は未計算リセット、任意テキストは維持
        window.go_to_page(2)
        send_key(window, Qt.Key_V, Qt.ControlModifier)

        page2_anns = [a for a in window.model.annotations if a.page_num == 2]
        assert len(page2_anns) == 5
        for calc_ann in page2_anns[:4]:
            assert calc_ann.is_calculated is False
            assert calc_ann.real_value == 0.0
            assert calc_ann.text == ""
        assert page2_anns[4].text == "注記A"

    def test_marker_and_legend_summary_sync_and_legend_on_empty_page(self, window):
        """マーカーの切り取り・貼付で集計/凡例/ツール有効状態が同期し、0件ページへも凡例貼付可能"""
        window.on_marker_complete(QPointF(100, 100))
        marker = window.model.annotations[0]
        window.on_legend_complete(QPointF(200, 100))
        legend = window.model.annotations[1]

        legend_btn = next(
            b for b in window.toolbar.tool_btns if b.property("tool_mode") == ToolMode.DRAW_LEGEND
        )
        assert legend_btn.isEnabled() is True

        # マーカーのみ切り取り -> 凡例ボタン無効、ページ内集計0件
        _select_ids(window, [marker.id])
        send_key(window, Qt.Key_X, Qt.ControlModifier)
        assert legend_btn.isEnabled() is False
        assert window.navigator.sum_count_label.text() == "0"

        # 別ページ(マーカー0件)へ凡例のみコピー＆貼り付けできる
        _select_ids(window, [legend.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)
        window.go_to_page(1)
        pasted_legends = window.canvas_controller.paste_annotations()
        assert len(pasted_legends) == 1
        assert pasted_legends[0].type == "legend"
        assert pasted_legends[0].page_num == 1


class TestFocusConflictAndGuards:
    def test_text_widget_focus_delegates_clipboard_to_text_editor(self, window, monkeypatch):
        """プロパティパネルのQPlainTextEditやQLineEditフォーカス時はテキスト編集を優先する"""
        window.on_text_editing_finished(QPointF(100, 100), "元の文字", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[0]
        _select_ids(window, [text_ann.id])

        # 注釈がクリップボードに存在する状態（paste_action 有効）でも入力欄フォーカスを優先する
        send_key(window, Qt.Key_C, Qt.ControlModifier)
        assert window.menubar.paste_action.isEnabled() is True

        # QPlainTextEdit にフォーカスを移して Ctrl+C / Ctrl+V -> ウィジェットの copy / paste へ委譲
        text_edit = window.prop_panel.text_edit
        text_edit.setFocus()
        copy_calls = []
        paste_calls = []
        monkeypatch.setattr(text_edit, "copy", lambda: copy_calls.append(True))
        monkeypatch.setattr(text_edit, "paste", lambda: paste_calls.append(True))

        send_key(window, Qt.Key_C, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)
        assert copy_calls == [True]
        assert paste_calls == [True]
        assert len(window.model.annotations) == 1

        # QLineEdit にフォーカスがある場合も同様に切り取りがウィジェットへ委譲され注釈は消えない
        line_edit = QLineEdit(window)
        line_edit.show()
        line_edit.setFocus()
        line_edit.setText("ABC")
        cut_calls = []
        monkeypatch.setattr(line_edit, "cut", lambda: cut_calls.append(True))

        send_key(window, Qt.Key_X, Qt.ControlModifier)
        assert cut_calls == [True]
        assert len(window.model.annotations) == 1

    def test_write_to_clipboard_retries_and_cut_aborts_on_write_failure(self, window):
        """クリップボード書込リトライで回復でき、全試行失敗時の切り取りは対象を削除せず中断する"""
        window.on_marker_complete(QPointF(120, 120))
        marker = window.model.annotations[0]

        class FlakyClipboard:
            def __init__(self, fail_count):
                self.fail_count = fail_count
                self.calls = 0
                self._mime = None

            def setMimeData(self, mime, mode=None):
                self.calls += 1
                if self.calls > self.fail_count:
                    self._mime = mime

            def mimeData(self, mode=None):
                return self._mime

        flaky = FlakyClipboard(fail_count=2)
        token = ClipboardService.write_to_clipboard(
            flaky,
            [marker],
            source_doc_id="doc1",
            source_page=0,
            is_cut=False,
            max_retries=5,
            retry_delay_sec=0.0,
        )
        assert token is not None
        assert flaky.calls == 3

        # すべて失敗する場合は None が返り、cut_annotations は削除を実行しない
        failing = FlakyClipboard(fail_count=100)
        window.canvas_controller._clipboard_provider = lambda: failing
        _select_ids(window, [marker.id])
        undo_before = window.undo_stack.count()

        result = window.canvas_controller.cut_annotations()
        assert result is False
        assert len(window.model.annotations) == 1
        assert marker.id in window.canvas.annotation_items
        assert window.undo_stack.count() == undo_before

    def test_inline_canvas_text_editor_focus_delegates_clipboard(self, window):
        """キャンバス上のインラインテキスト編集中はオブジェクト複製せずテキスト編集を行う"""
        # 1. 新規インラインテキスト編集中 (editing_text_item)
        window.canvas._start_inline_text_editing(QPointF(50, 50))
        editor = window.canvas.editing_text_item
        assert editor is not None
        editor.setPlainText("Hello")
        cur = editor.textCursor()
        cur.select(QTextCursor.SelectionType.Document)
        editor.setTextCursor(cur)

        window.copy()
        assert QApplication.clipboard().text() == "Hello"
        assert QApplication.clipboard().mimeData().hasFormat(CLIPBOARD_MIME_TYPE) is False

        cur.movePosition(QTextCursor.MoveOperation.End)
        editor.setTextCursor(cur)
        window.paste()
        assert editor.toPlainText() == "HelloHello"
        assert len(window.model.annotations) == 0

        # インライン編集をキャンセル
        send_key(window.canvas, Qt.Key_Escape)

        # 2. 既存 CustomTextItem ダブルクリック編集 (TextEditorInteraction)
        window.on_text_editing_finished(QPointF(100, 100), "既存文", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[0]
        _select_ids(window, [ann.id])
        item = window.canvas.annotation_items[ann.id]
        item.setTextInteractionFlags(Qt.TextEditorInteraction)
        item.setFocus()

        cur2 = item.textCursor()
        cur2.select(QTextCursor.SelectionType.Document)
        item.setTextCursor(cur2)

        assert window.canvas_controller.can_copy_or_cut() is False
        assert window.canvas_controller.can_paste() is False

        window.cut()
        assert item.toPlainText() == ""
        assert QApplication.clipboard().text() == "既存文"
        assert len(window.model.annotations) == 1

    def test_guards_block_clipboard_during_busy_or_no_pdf(self, qtbot, monkeypatch):
        """PDF未読込・頂点編集・個別編集・作図途中ではクリップボード操作がガードされる"""
        # PDF未読込時
        empty_win = MainWindow()
        qtbot.addWidget(empty_win)
        try:
            assert empty_win.canvas_controller.can_paste() is False
            assert empty_win.menubar.paste_action.isEnabled() is False
        finally:
            empty_win.close()

        win = _setup_multipage_window(qtbot, monkeypatch, page_count=1)
        try:
            win.on_polyline_complete([QPointF(20, 20), QPointF(100, 20), QPointF(100, 80)])
            poly = win.model.annotations[0]
            _select_ids(win, [poly.id])
            win.copy()
            assert win.canvas_controller.can_paste() is True

            # 頂点編集中
            win.on_node_edit_toggled(poly.id, True)
            assert win.canvas_controller.can_copy_or_cut() is False
            assert win.canvas_controller.can_paste() is False
            assert win.canvas_controller.copy_annotations() is False
            assert win.canvas_controller.paste_annotations() == []
            win.on_node_edit_toggled(poly.id, False)

            # 個別編集モード中
            win.on_object_edit_toggled_from_panel(poly.id, True)
            assert win.canvas_controller.can_copy_or_cut() is False
            assert win.canvas_controller.can_paste() is False
            win.on_object_edit_toggled_from_panel(poly.id, False)

            # 作図途中
            win.set_tool(ToolMode.DRAW_LINE)
            win.canvas.temp_points = [QPointF(10, 10)]
            assert win.canvas_controller.can_copy_or_cut() is False
            assert win.canvas_controller.can_paste() is False
        finally:
            win.set_dirty(False)
            win.close()


class TestMenuBarAndContextMenu:
    def test_edit_menu_actions_shortcuts_and_enable_states(self, window):
        """メニューバー「編集」のアクション・ショートカット・有効/無効制御が正しい"""
        edit_menu = window.menubar.edit_menu
        actions = {act.text(): act for act in edit_menu.actions() if act.text()}
        assert actions["切り取り"].shortcut() == QKeySequence("Ctrl+X")
        assert actions["コピー"].shortcut() == QKeySequence("Ctrl+C")
        assert actions["貼り付け"].shortcut() == QKeySequence("Ctrl+V")

        assert window.menubar.cut_action.isEnabled() is False
        assert window.menubar.copy_action.isEnabled() is False
        assert window.menubar.paste_action.isEnabled() is False

        window.on_marker_complete(QPointF(100, 100))
        m1 = window.model.annotations[0]
        _select_ids(window, [m1.id])

        assert window.menubar.cut_action.isEnabled() is True
        assert window.menubar.copy_action.isEnabled() is True
        assert window.menubar.paste_action.isEnabled() is False

        window.menubar.copy_action.trigger()
        assert window.menubar.paste_action.isEnabled() is True

        window.menubar.paste_action.trigger()
        assert len(window.model.annotations) == 2

    def test_context_menus_for_single_multi_and_blank_canvas(self, window, monkeypatch):
        """単一・複数オブジェクトと空白箇所の右クリックメニューが正しい項目・動作を持つ"""
        window.on_marker_complete(QPointF(100, 100))
        window.on_marker_complete(QPointF(200, 100))
        m1, m2 = window.model.annotations

        captured_menus = []

        class FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr("firereview.ui.canvas.view.QMenu", FakeMenu)

        # 1. 空白箇所右クリック（貼り付けデータなし -> 無効）
        window.set_tool(ToolMode.SELECT)
        right_click_scene(window.canvas, QPointF(400, 400))
        assert len(captured_menus) == 1
        blank_actions = {a.text(): a for a in captured_menus[-1].actions() if a.text()}
        assert "📋 ここに貼り付け" in blank_actions
        assert blank_actions["📋 ここに貼り付け"].isEnabled() is False

        # 2. 単一オブジェクト右クリック -> 「📋 コピー」「✂️ 切り取り」を実行
        right_click_scene(window.canvas, QPointF(100, 100))
        single_actions = {a.text(): a for a in captured_menus[-1].actions() if a.text()}
        assert "📋 コピー" in single_actions
        assert "✂️ 切り取り" in single_actions
        single_actions["📋 コピー"].trigger()

        # 3. 空白箇所右クリック（貼り付けデータあり -> 有効＆クリック位置に貼付）
        right_click_scene(window.canvas, QPointF(300, 300))
        blank_actions2 = {a.text(): a for a in captured_menus[-1].actions() if a.text()}
        assert blank_actions2["📋 ここに貼り付け"].isEnabled() is True
        blank_actions2["📋 ここに貼り付け"].trigger()
        assert len(window.model.annotations) == 3
        assert window.model.annotations[-1].points[0] == QPointF(300, 300)

        # 4. 複数選択時の右クリック -> 「切り取り」で一括切り取り
        _select_ids(window, [m1.id, m2.id])
        right_click_scene(window.canvas, QPointF(100, 100))
        multi_actions = {a.text(): a for a in captured_menus[-1].actions() if a.text()}
        assert "📋 選択した 2 件をコピー" in multi_actions
        assert "✂️ 選択した 2 件を切り取り" in multi_actions
        multi_actions["✂️ 選択した 2 件を切り取り"].trigger()
        assert len(window.model.annotations) == 1


class TestUndoRedoIntegration:
    def test_single_and_batch_cut_paste_undo_redo_and_page_jump(self, window):
        """切り取り・貼り付け（複数一括＆別ページ含む）が1アクション単位でUndo/Redoできる"""
        window.on_marker_complete(QPointF(80, 80))
        window.on_marker_complete(QPointF(160, 80))
        m1, m2 = window.model.annotations

        # 1. 複数切り取り -> 1回のUndoで全復元、Redoで全削除
        _select_ids(window, [m1.id, m2.id])
        send_key(window, Qt.Key_X, Qt.ControlModifier)
        assert len(window.model.annotations) == 0
        assert isinstance(window.undo_stack.command(window.undo_stack.index() - 1), BatchRemoveCommand)

        window.undo()
        assert len(window.model.annotations) == 2
        window.redo()
        assert len(window.model.annotations) == 0

        # 2. 別ページ（Page 1）へ複数貼り付け -> BatchAddCommand、Page 0へ戻ってもUndoでPage 1へ自動遷移し全削除
        window.go_to_page(1)
        pasted = window.canvas_controller.paste_annotations()
        assert len(pasted) == 2
        assert isinstance(window.undo_stack.command(window.undo_stack.index() - 1), BatchAddCommand)
        assert len([a for a in window.model.annotations if a.page_num == 1]) == 2

        window.go_to_page(0)
        window.undo()
        assert window.current_page == 1
        assert len([a for a in window.model.annotations if a.page_num == 1]) == 0
        assert window.prop_panel.current_item_id is None

        window.go_to_page(0)
        window.redo()
        assert window.current_page == 1
        assert len([a for a in window.model.annotations if a.page_num == 1]) == 2


class TestReviewFixesRegression:
    def test_zero_dimension_lines_bounding_rect_paste_at_and_clamp(self, window):
        """水平・垂直線の外接矩形がNoneにならず、ここに貼り付けと境界クランプが正しく機能する"""
        page_rect = window.canvas.background_item.boundingRect()

        # 1. 水平線 (高さ0)
        hline = window._add_to_model("line", [QPointF(580, 20), QPointF(620, 20)])
        window.canvas_controller.render_single_annotation(hline)
        h_rect = ClipboardService.compute_group_bounding_rect([hline])
        assert h_rect is not None
        assert h_rect.left() == pytest.approx(580.0)
        assert h_rect.right() == pytest.approx(620.0)
        assert h_rect.top() == pytest.approx(20.0)
        assert h_rect.height() == pytest.approx(0.0)

        _select_ids(window, [hline.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)

        # 右クリック「ここに貼り付け」で線分中心が (250, 300) に配置される
        window.on_paste_at(QPointF(250, 300))
        pasted_at = window.model.annotations[-1]
        center_x = (pasted_at.points[0].x() + pasted_at.points[1].x()) / 2.0
        center_y = (pasted_at.points[0].y() + pasted_at.points[1].y()) / 2.0
        assert center_x == pytest.approx(250.0)
        assert center_y == pytest.approx(300.0)

        # Ctrl+V でページ端を跨ぐ場合も全頂点がページ境界内にクランプされる
        send_key(window, Qt.Key_V, Qt.ControlModifier)
        clamped_h = window.model.annotations[-1]
        for pt in clamped_h.points:
            assert page_rect.left() <= pt.x() <= page_rect.right()
            assert page_rect.top() <= pt.y() <= page_rect.bottom()

        # 2. 垂直折れ線 (幅0)
        window.on_polyline_complete([QPointF(590, 550), QPointF(590, 600)])
        vline = window.model.annotations[-1]
        v_rect = ClipboardService.compute_group_bounding_rect([vline])
        assert v_rect is not None
        assert v_rect.width() == pytest.approx(0.0)
        assert v_rect.height() == pytest.approx(50.0)

        _select_ids(window, [vline.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)

        window.on_paste_at(QPointF(250, 300))
        v_pasted_at = window.model.annotations[-1]
        v_center_x = (v_pasted_at.points[0].x() + v_pasted_at.points[1].x()) / 2.0
        v_center_y = (v_pasted_at.points[0].y() + v_pasted_at.points[1].y()) / 2.0
        assert v_center_x == pytest.approx(250.0)
        assert v_center_y == pytest.approx(300.0)

        send_key(window, Qt.Key_V, Qt.ControlModifier)
        clamped_v = window.model.annotations[-1]
        for pt in clamped_v.points:
            assert page_rect.left() <= pt.x() <= page_rect.right()
            assert page_rect.top() <= pt.y() <= page_rect.bottom()

    def test_leader_text_and_arc_center_marker_bounding_rect_and_clamp(self, window):
        """引出線付きテキストの先端点および円弧の中心マーカーが外接矩形・配置・クランプに含まれる"""
        page_rect = window.canvas.background_item.boundingRect()

        window.on_text_editing_finished(QPointF(520, 520), "L", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        window.on_property_changed(text_ann.id, {"has_leader": True})
        window.on_canvas_item_points_updated(text_ann.id, [QPointF(520, 520), QPointF(595, 595)])

        t_rect = ClipboardService.compute_annotation_bounding_rect(text_ann)
        assert t_rect is not None
        assert t_rect.left() <= 595.0 <= t_rect.right()
        assert t_rect.top() <= 595.0 <= t_rect.bottom()

        _select_ids(window, [text_ann.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)

        pasted_text = window.model.annotations[-1]
        assert (pasted_text.points[1] - pasted_text.points[0]) == QPointF(75, 75)
        pasted_rect = ClipboardService.compute_annotation_bounding_rect(pasted_text)
        assert pasted_rect is not None
        assert page_rect.left() <= pasted_rect.left()
        assert pasted_rect.right() <= page_rect.right()
        assert page_rect.top() <= pasted_rect.top()
        assert pasted_rect.bottom() <= page_rect.bottom()
        assert page_rect.left() <= pasted_text.points[1].x() <= page_rect.right()
        assert page_rect.top() <= pasted_text.points[1].y() <= page_rect.bottom()

        window.on_paste_at(QPointF(200, 200))
        pasted_at = window.model.annotations[-1]
        at_rect = ClipboardService.compute_annotation_bounding_rect(pasted_at)
        assert at_rect is not None
        assert at_rect.center().x() == pytest.approx(200.0)
        assert at_rect.center().y() == pytest.approx(200.0)

        arc = Annotation("arc")
        arc.points = [QPointF(100, 100)]
        arc.radius_px = 50.0
        arc.drag_angle = 0.0
        arc.arc_span = 30.0
        arc.center_marker = "cross"
        arc.show_radial_line = False
        arc_rect = ClipboardService.compute_annotation_bounding_rect(arc)
        assert arc_rect is not None
        assert arc_rect.left() <= 100.0 <= arc_rect.right()
        assert arc_rect.top() <= 100.0 <= arc_rect.bottom()

    def test_label_editing_mode_guards_clipboard_and_context_menu(self, window, monkeypatch):
        """ラベル位置調整モード中はクリップボード操作がガードされ、右クリックメニューにも表示されない"""
        window.model.set_calibration_by_ratio(100, dpi=150.0, page_num=0, all_pages=False, total_pages=3)
        line_ann = window._add_to_model("line", [QPointF(50, 50), QPointF(200, 50)])
        window.canvas_controller.render_single_annotation(line_ann)
        window.on_calculate_requested(line_ann.id)

        _select_ids(window, [line_ann.id])
        window.copy()
        assert window.canvas_controller.can_paste() is True

        captured_menus = []

        class FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr("firereview.ui.canvas.view.QMenu", FakeMenu)

        window.canvas.start_label_editing(line_ann.id)
        assert window.canvas.editing_label_item_id == line_ann.id
        assert window.canvas_controller.can_copy_or_cut() is False
        assert window.canvas_controller.can_paste() is False
        assert window.canvas_controller.copy_annotations() is False
        assert window.canvas_controller.cut_annotations() is False
        assert window.canvas_controller.paste_annotations() == []

        window.canvas._show_object_context_menu(QPointF(0, 0).toPoint(), line_ann.id)
        assert len(captured_menus) == 1
        menu_texts = [a.text() for a in captured_menus[-1].actions() if a.text()]
        assert "📋 コピー" not in menu_texts
        assert "✂️ 切り取り" not in menu_texts

        window.canvas.end_label_editing()
        _select_ids(window, [line_ann.id])
        assert window.canvas_controller.can_copy_or_cut() is True
        assert window.canvas_controller.can_paste() is True

    def test_single_add_undo_and_remove_redo_sync_remaining_selection(self, window):
        """単一AddCommand.undo / RemoveCommand.redo 後に残存選択状態とパネルが同期する"""
        window.on_marker_complete(QPointF(80, 80))
        m1 = window.model.annotations[0]

        # 1. 単一貼付(m2)後にm1と複数選択し、Undoでm1単一選択へ同期される
        _select_ids(window, [m1.id])
        send_key(window, Qt.Key_C, Qt.ControlModifier)
        send_key(window, Qt.Key_V, Qt.ControlModifier)
        m2 = window.model.annotations[1]

        _select_ids(window, [m1.id, m2.id])
        assert window.prop_panel.type_title.text() == "複数選択中 (2件)"

        window.undo()
        assert [a.id for a in window.model.annotations] == [m1.id]
        assert window.canvas.get_selected_annotation_ids() == [m1.id]
        assert window.prop_panel.current_item_id == m1.id
        assert window.navigator.selected_ids == {m1.id}

        # 2. 別ページへの単一貼付後、Page 0でm1選択中にUndoしてページ遷移してもパネル選択が残留しない
        window.go_to_page(1)
        pasted_p1 = window.canvas_controller.paste_annotations()
        assert len(pasted_p1) == 1

        window.go_to_page(0)
        _select_ids(window, [m1.id])
        assert window.prop_panel.current_item_id == m1.id

        window.undo()
        assert window.current_page == 1
        assert [a for a in window.model.annotations if a.page_num == 1] == []
        assert window.canvas.get_selected_annotation_ids() == []
        assert window.prop_panel.current_item_id is None
        assert window.navigator.selected_ids == set()

        # 3. 単一切り取り(RemoveCommand)のUndo後に複数選択し、Redoで残存単一選択へ同期される
        window.go_to_page(0)
        window.on_marker_complete(QPointF(160, 80))
        m4 = [a for a in window.model.annotations if a.page_num == 0 and a.id != m1.id][0]
        _select_ids(window, [m4.id])
        send_key(window, Qt.Key_X, Qt.ControlModifier)
        window.undo()

        _select_ids(window, [m1.id, m4.id])
        assert window.prop_panel.type_title.text() == "複数選択中 (2件)"

        window.redo()
        assert [a.id for a in window.model.annotations if a.page_num == 0] == [m1.id]
        assert window.canvas.get_selected_annotation_ids() == [m1.id]
        assert window.prop_panel.current_item_id == m1.id
        assert window.navigator.selected_ids == {m1.id}

    @pytest.mark.parametrize(
        "payload",
        [
            {"version": 1, "annotations": [{"type": "unknown", "points": [[10, 10]]}]},
            {"version": 1, "annotations": [{"type": "marker", "points": "bad"}]},
            {"version": 1, "annotations": [{"type": "line", "points": [[10, 10]]}]},
            {"version": 1, "annotations": [{"type": "cloud", "points": [[10, 10], [20, 20]]}]},
            {"version": True, "annotations": [{"type": "marker", "points": [[10, 10]]}]},
            {"version": 1, "source_page": "abc", "annotations": [{"type": "marker", "points": [[10, 10]]}]},
            {"version": 1, "annotations": [{"type": "marker", "points": [[10, 10]], "label_offset": [10]}]},
            {"version": 1, "annotations": [{"type": "circle", "points": [[10, 10]], "radius_px": "bad"}]},
            {"version": 1, "annotations": [{"type": "circle", "points": [[10, 10]], "radius_px": True}]},
        ],
    )
    def test_malformed_custom_mime_payload_is_safely_rejected(self, window, payload):
        """破損・改変されたカスタムMIMEペイロードを検証で弾き、貼り付け時に例外を起こさない"""
        raw = json.dumps(payload).encode("utf-8")
        assert ClipboardService.deserialize_payload(raw) is None

        mime = QMimeData()
        mime.setData(CLIPBOARD_MIME_TYPE, QByteArray(raw))
        QApplication.clipboard().setMimeData(mime)

        assert window.canvas_controller.can_paste() is False
        assert window.canvas_controller.paste_annotations() == []
        assert len(window.model.annotations) == 0
