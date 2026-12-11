"""Issue #97: ドラッグ式の長方形ツール（軸平行）の機能・回帰テスト。"""
import fitz
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from firereview.main_window import MainWindow
from firereview.models import Annotation, DrawingModel
from firereview.services.pdf_exporter import export_pdf_document
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.utils import make_axis_aligned_rect_points


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)


@pytest.fixture
def window(qtbot, tmp_path):
    pdf_path = str(tmp_path / "sample.pdf")
    doc = fitz.open()
    doc.new_page(width=595, height=842)
    doc.save(pdf_path)
    doc.close()

    win = MainWindow()
    qtbot.addWidget(win)
    win.resize(1200, 900)
    win.show()
    win.activateWindow()
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    win.canvas.resetTransform()
    qtbot.wait(50)
    yield win
    win.set_dirty(False)
    win.close()


def _send_mouse_event(widget, event_type, local_pos: QPoint, button, buttons, modifiers=Qt.NoModifier):
    local_f = QPointF(local_pos)
    global_f = QPointF(widget.mapToGlobal(local_pos))
    ev = QMouseEvent(event_type, local_f, global_f, button, buttons, modifiers)
    QApplication.sendEvent(widget, ev)


def _drag_rect(qtbot, canvas, start_scene: QPointF, end_scene: QPointF, modifiers=Qt.NoModifier):
    vp = canvas.viewport()
    p1 = canvas.mapFromScene(start_scene)
    p2 = canvas.mapFromScene(end_scene)
    mid = QPoint((p1.x() + p2.x()) // 2, (p1.y() + p2.y()) // 2)
    _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton, modifiers)
    _send_mouse_event(vp, QEvent.Type.MouseMove, mid, Qt.NoButton, Qt.LeftButton, modifiers)
    _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton, modifiers)
    _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p2, Qt.LeftButton, Qt.NoButton, modifiers)
    qtbot.wait(20)


class TestRectangleTool:
    def test_make_axis_aligned_rect_points_all_quadrants_and_shift_square(self):
        """4方向ドラッグおよびShift正方形制約で軸平行4頂点が正しく生成される"""
        start = QPointF(100, 100)
        cases = [
            (QPointF(220, 160), QPointF(100, 100), QPointF(220, 160), QPointF(100, 100), QPointF(220, 220)),
            (QPointF(40, 180), QPointF(40, 100), QPointF(100, 180), QPointF(20, 100), QPointF(100, 180)),
            (QPointF(170, 30), QPointF(100, 30), QPointF(170, 100), QPointF(100, 30), QPointF(170, 100)),
            (QPointF(50, 20), QPointF(50, 20), QPointF(100, 100), QPointF(20, 20), QPointF(100, 100)),
        ]
        for end, exp_tl, exp_br, sq_tl, sq_br in cases:
            pts = make_axis_aligned_rect_points(start, end, shift_held=False)
            assert pts == [
                QPointF(exp_tl.x(), exp_tl.y()),
                QPointF(exp_br.x(), exp_tl.y()),
                QPointF(exp_br.x(), exp_br.y()),
                QPointF(exp_tl.x(), exp_br.y()),
            ]
            sq_pts = make_axis_aligned_rect_points(start, end, shift_held=True)
            assert sq_pts == [
                QPointF(sq_tl.x(), sq_tl.y()),
                QPointF(sq_br.x(), sq_tl.y()),
                QPointF(sq_br.x(), sq_br.y()),
                QPointF(sq_tl.x(), sq_br.y()),
            ]
            assert (sq_pts[1].x() - sq_pts[0].x()) == pytest.approx(sq_pts[2].y() - sq_pts[1].y())

    def test_drag_creates_four_point_polygon_with_undo_and_redo(self, qtbot, window):
        """ドラッグ中のプレビュー表示、4点polygon生成、Undo名「長方形の追加」、Undo/Redo往復を検証"""
        canvas = window.canvas
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        assert canvas.continuous_shape is False

        vp = canvas.viewport()
        p1 = canvas.mapFromScene(QPointF(80, 100))
        p2 = canvas.mapFromScene(QPointF(240, 190))
        _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton)
        _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton)
        assert canvas.temp_rect is not None

        _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p2, Qt.LeftButton, Qt.NoButton)
        qtbot.wait(20)

        assert canvas.temp_rect is None
        assert canvas.drag_start is None
        assert canvas.tool_mode == ToolMode.SELECT
        assert len(window.model.annotations) == 1

        ann = window.model.annotations[0]
        assert ann.type == "polygon"
        assert len(ann.points) == 4
        xs = sorted({round(p.x(), 2) for p in ann.points})
        ys = sorted({round(p.y(), 2) for p in ann.points})
        assert xs == [80.0, 240.0]
        assert ys == [100.0, 190.0]
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "長方形の追加"

        # Undo / Redo 往復
        window.undo()
        assert len(window.model.annotations) == 0
        window.redo()
        assert len(window.model.annotations) == 1

        # 始点 (0, 0) からのドラッグも Falsy 判定にならず作成できること
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        _send_mouse_event(
            vp,
            QEvent.Type.MouseButtonPress,
            canvas.mapFromScene(QPointF(0, 0)),
            Qt.LeftButton,
            Qt.LeftButton,
        )
        canvas.drag_start = QPointF(0.0, 0.0)
        p_end = canvas.mapFromScene(QPointF(60, 40))
        _send_mouse_event(vp, QEvent.Type.MouseMove, p_end, Qt.NoButton, Qt.LeftButton)
        assert canvas.temp_rect is not None
        _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p_end, Qt.LeftButton, Qt.NoButton)
        qtbot.wait(20)
        assert len(window.model.annotations) == 2

    def test_shift_drag_creates_square_from_start_in_drag_direction(self, qtbot, window):
        """Shift押下ドラッグで始点起点・ドラッグ方向の正方形が作成される"""
        canvas = window.canvas

        # 右下方向
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        _drag_rect(qtbot, canvas, QPointF(100, 100), QPointF(220, 160), modifiers=Qt.ShiftModifier)
        ann1 = window.model.annotations[-1]
        pts1 = ann1.points
        assert [round(p.x()) for p in pts1] == [100, 220, 220, 100]
        assert [round(p.y()) for p in pts1] == [100, 100, 220, 220]

        # 左上方向
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        _drag_rect(qtbot, canvas, QPointF(300, 300), QPointF(250, 210), modifiers=Qt.ShiftModifier)
        ann2 = window.model.annotations[-1]
        pts2 = ann2.points
        assert [round(p.x()) for p in pts2] == [210, 300, 300, 210]
        assert [round(p.y()) for p in pts2] == [210, 210, 300, 300]

    def test_tiny_drag_or_click_is_ignored_and_keeps_tool(self, qtbot, window):
        """クリックのみ・極小ドラッグは無効となり注釈を追加せずツールも維持する"""
        canvas = window.canvas
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)

        # クリックのみ
        _drag_rect(qtbot, canvas, QPointF(150, 150), QPointF(150, 150))
        assert len(window.model.annotations) == 0
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

        # 幅が閾値未満
        _drag_rect(qtbot, canvas, QPointF(150, 150), QPointF(152, 200))
        assert len(window.model.annotations) == 0
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

        # 高さが閾値未満
        _drag_rect(qtbot, canvas, QPointF(150, 150), QPointF(200, 153))
        assert len(window.model.annotations) == 0
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

    def test_escape_during_drag_cancels_preview_and_creation(self, qtbot, window):
        """ドラッグ中にEscapeを押すとプレビューと作図をキャンセルできる"""
        canvas = window.canvas
        vp = canvas.viewport()
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)

        p1 = canvas.mapFromScene(QPointF(120, 120))
        p2 = canvas.mapFromScene(QPointF(260, 220))
        _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton)
        _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton)
        assert canvas.temp_rect is not None
        assert canvas.drag_start is not None

        QTest.keyClick(canvas, Qt.Key_Escape)
        qtbot.wait(10)
        assert canvas.temp_rect is None
        assert canvas.drag_start is None
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

        _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p2, Qt.LeftButton, Qt.NoButton)
        qtbot.wait(10)
        assert len(window.model.annotations) == 0

    def test_shape_settings_and_continuous_drawing(self, qtbot, window):
        """線色・線幅・塗り・連続描画の図形設定が長方形ツールに反映される"""
        canvas = window.canvas
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        window.tool_controller.on_options_color_link_changed(False)
        window.tool_controller.on_options_shape_color_changed("#00aa55")
        window.tool_controller.on_options_line_width_changed(4)
        window.tool_controller.on_options_fill_color_changed("#ffaa00")
        window.tool_controller.on_options_fill_opacity_changed(45)
        window.options_bar.tool_shape_continuous_check.setChecked(True)
        qtbot.wait(10)

        assert canvas.continuous_shape is True

        _drag_rect(qtbot, canvas, QPointF(60, 60), QPointF(160, 140))
        assert len(window.model.annotations) == 1
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

        _drag_rect(qtbot, canvas, QPointF(200, 60), QPointF(300, 140))
        assert len(window.model.annotations) == 2
        assert canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG

        for ann in window.model.annotations:
            assert ann.color == "#00aa55"
            assert ann.line_width == 4
            assert ann.fill_color == "#ffaa00"
            assert ann.fill_opacity == 45

    def test_rectangle_supports_area_calculation_vertex_edit_and_pdf_export(self, qtbot, window, tmp_path):
        """面積計算・頂点編集・プロパティ表示名・PDF出力が既存polygon経路で正常動作する"""
        canvas = window.canvas
        window.model.set_calibration(QPointF(0, 0), QPointF(100, 0), 1000.0, page_num=0)

        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        _drag_rect(qtbot, canvas, QPointF(100, 100), QPointF(200, 150))
        ann = window.model.annotations[0]

        canvas.select_annotations([ann.id])
        window.on_item_selected(ann.id)
        assert window.prop_panel.type_title.text() == "多角形"

        window.on_calculate_requested(ann.id)
        assert ann.is_calculated is True
        # 100px * 50px, 10mm/px -> 1000mm * 500mm = 500,000 mm^2
        assert ann.real_value == pytest.approx(500000.0, rel=1e-2)
        assert ann.text != ""

        # 頂点編集で自由変形できる（長方形制約なし）
        canvas.start_node_editing(ann.id)
        new_pts = list(ann.points)
        new_pts[2] = QPointF(230, 180)
        canvas.item_points_updated.emit(ann.id, new_pts)
        canvas.end_node_editing()
        assert ann.points[2] == QPointF(230, 180)

        # PDF 書き出し（テキストなし長方形で書き出し経路を検証）
        export_model = DrawingModel()
        export_model.pdf_path = window.model.pdf_path
        rect_ann = Annotation("polygon")
        rect_ann.page_num = 0
        rect_ann.points = make_axis_aligned_rect_points(QPointF(50, 50), QPointF(150, 120))
        rect_ann.text = ""
        export_model.annotations.append(rect_ann)

        out_pdf = str(tmp_path / "rect_out.pdf")
        export_pdf_document(export_model, out_pdf)
        doc = fitz.open(out_pdf)
        assert len(doc) == 1
        assert len(doc[0].get_drawings()) >= 1
        doc.close()

    def test_toolbar_order_shortcuts_options_bar_and_polygon_undo_name(self, qtbot, window):
        """ツールバー並び順、オプションバー表示、R/Pショートカット、多角形Undo名を検証"""
        tips = [btn.toolTip() for btn in window.toolbar.tool_btns]
        idx_line = tips.index("直線（折れ線） (L)")
        idx_rect = tips.index("長方形 (R)")
        idx_poly = tips.index("多角形 (P)")
        assert idx_rect == idx_line + 1
        assert idx_poly == idx_rect + 1

        # MainWindow 経由の R / P ショートカット
        window.set_tool(ToolMode.SELECT)
        QTest.keyClick(window, Qt.Key_R)
        assert window.canvas.tool_mode == ToolMode.DRAW_RECTANGLE_DRAG
        assert not window.options_bar.shape_options_widget.isHidden()
        assert not window.options_bar.tool_fill_container.isHidden()

        QTest.keyClick(window, Qt.Key_P)
        assert window.canvas.tool_mode == ToolMode.POLYGON_AREA

        # PDFCanvas 経由の R / P ショートカットシグナル
        requested = []
        window.canvas.request_tool_change.connect(requested.append)
        window.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key_R, Qt.NoModifier))
        window.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key_P, Qt.NoModifier))
        assert requested[-2:] == [ToolMode.DRAW_RECTANGLE_DRAG, ToolMode.POLYGON_AREA]

        # 多角形ツールの Undo 名
        window.on_polygon_complete([QPointF(10, 10), QPointF(60, 10), QPointF(60, 60)])
        assert window.undo_stack.command(window.undo_stack.count() - 1).text() == "多角形の追加"

    def test_page_change_during_drag_resets_temp_rect_without_crash(self, qtbot, window):
        """ドラッグ中のページ再描画(set_page_image)でtemp_rectとdrag_startがリセットされクラッシュしない"""
        canvas = window.canvas
        vp = canvas.viewport()
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)

        p1 = canvas.mapFromScene(QPointF(100, 100))
        p2 = canvas.mapFromScene(QPointF(220, 180))
        _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton)
        _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton)
        assert canvas.temp_rect is not None
        assert canvas.drag_start is not None

        # ページ切替相当の再描画（内部で scene.clear() と set_page_image() が呼ばれる）
        window.update_page_view()
        assert canvas.temp_rect is None
        assert canvas.drag_start is None

        # リセット直後のマウスイベントで RuntimeError 等が発生しないこと
        _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton)
        _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p2, Qt.LeftButton, Qt.NoButton)
        qtbot.wait(10)
        assert len(window.model.annotations) == 0

        # その後も新規ドラッグで長方形を正常作成できる
        _drag_rect(qtbot, canvas, QPointF(60, 60), QPointF(160, 140))
        assert len(window.model.annotations) == 1

    def test_new_press_cleans_stale_temp_rect_and_uses_updated_style(self, qtbot, window):
        """リリースされずに残ったtemp_rectが次回press時に破棄され最新スタイルで再生成される"""
        canvas = window.canvas
        vp = canvas.viewport()
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        window.tool_controller.on_options_shape_color_changed("#112233")

        p1 = canvas.mapFromScene(QPointF(80, 80))
        p2 = canvas.mapFromScene(QPointF(150, 140))
        _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p1, Qt.LeftButton, Qt.LeftButton)
        _send_mouse_event(vp, QEvent.Type.MouseMove, p2, Qt.NoButton, Qt.LeftButton)
        stale_rect = canvas.temp_rect
        assert stale_rect is not None
        assert stale_rect.pen().color().name() == "#112233"

        # リリース前にスタイル変更し、新たにドラッグ開始
        window.tool_controller.on_options_shape_color_changed("#ff00aa")
        p3 = canvas.mapFromScene(QPointF(180, 180))
        p4 = canvas.mapFromScene(QPointF(260, 240))
        _send_mouse_event(vp, QEvent.Type.MouseButtonPress, p3, Qt.LeftButton, Qt.LeftButton)
        assert canvas.temp_rect is None
        assert stale_rect.scene() is None

        _send_mouse_event(vp, QEvent.Type.MouseMove, p4, Qt.NoButton, Qt.LeftButton)
        assert canvas.temp_rect is not None
        assert canvas.temp_rect.pen().color().name() == "#ff00aa"

        _send_mouse_event(vp, QEvent.Type.MouseButtonRelease, p4, Qt.LeftButton, Qt.NoButton)
        qtbot.wait(20)
        assert len(window.model.annotations) == 1
        assert window.model.annotations[0].color == "#ff00aa"

    def test_switch_from_cloud_to_rectangle_restores_shape_options(self, qtbot, window):
        """雲マーク(独立設定)から長方形へ切り替えた際に通常図形設定が復元される"""
        canvas = window.canvas
        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        window.tool_controller.on_options_color_link_changed(False)
        window.tool_controller.on_options_shape_color_changed("#00aa55")
        window.tool_controller.on_options_line_width_changed(4)
        window.tool_controller.on_options_fill_color_changed("#ffaa00")
        window.tool_controller.on_options_fill_opacity_changed(45)

        window.set_tool(ToolMode.DRAW_CLOUD)
        assert canvas.current_shape_color == "#ff0000"
        assert canvas.current_fill_opacity == 0

        window.set_tool(ToolMode.DRAW_RECTANGLE_DRAG)
        assert canvas.current_shape_color == "#00aa55"
        assert canvas.current_shape_line_width == 4
        assert canvas.current_fill_color == "#ffaa00"
        assert canvas.current_fill_opacity == 45

        _drag_rect(qtbot, canvas, QPointF(80, 80), QPointF(180, 150))
        assert len(window.model.annotations) == 1
        ann = window.model.annotations[0]
        assert ann.color == "#00aa55"
        assert ann.line_width == 4
        assert ann.fill_color == "#ffaa00"
        assert ann.fill_opacity == 45
