"""Issue #93: テキストツールで図面をクリックすると選択ツールに切り替わり
テキスト入力できないことがある不具合の回帰テスト。

根本原因:
1. TextTool.mouse_press が _start_inline_text_editing(pos) 呼び出し後に False を返し、
   PDFCanvas.mousePressEvent が super().mousePressEvent(event) にフォールスルーしていた。
2. 新規作成直後の空 CustomTextItem("") は documentMargin(0) のため幅 0 となり、
   非整数ズームや小数座標で QGraphicsView 側のヒットテストに失敗して即時 focusOut が発生し、
   _on_inline_text_finished("") により選択ツールへ戻っていた。
3. editing_text_item の Z 値が未設定 (0.0) のため、MarkerItem(50) や LegendItem(40) と
   重なった状態でテキスト内をクリックすると背後アイテム側がヒットしていた。
"""
import fitz
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode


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
    win.fit_to_page()
    qtbot.wait(50)
    yield win
    win.set_dirty(False)
    win.close()


def _send_key_to_canvas(canvas, key, text=""):
    ev = QKeyEvent(QEvent.Type.KeyPress, key, Qt.NoModifier, text)
    QApplication.sendEvent(canvas, ev)


def _click_fractional_viewport_pos(canvas, local_pos_f: QPointF):
    global_pos = QPointF(canvas.viewport().mapToGlobal(local_pos_f.toPoint()))
    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        local_pos_f,
        global_pos,
        Qt.LeftButton,
        Qt.LeftButton,
        Qt.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        local_pos_f,
        global_pos,
        Qt.LeftButton,
        Qt.NoButton,
        Qt.NoModifier,
    )
    QApplication.sendEvent(canvas.viewport(), press)
    QApplication.sendEvent(canvas.viewport(), release)


class TestTextToolClickInplaceStart:
    def test_text_tool_click_keeps_editing_at_non_integer_zoom_scales(self, qtbot, window):
        """fitInView相当および非整数ズーム倍率(0.67, 1.25)でクリックしても選択ツールに戻らない"""
        canvas = window.canvas

        # fit_to_page() で再現する座標群を含む各ズーム倍率で検証
        window.fit_to_page()
        qtbot.wait(20)
        fit_view_points = [
            QPoint(122, 100),
            QPoint(206, 206),
            QPoint(207, 207),
            QPoint(214, 214),
        ]
        for view_pt in fit_view_points:
            window.set_tool(ToolMode.TEXT)
            assert canvas.continuous_text_input is False
            assert canvas.viewport().rect().contains(view_pt)

            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, view_pt)
            qtbot.wait(20)

            assert canvas.editing_text_item is not None, (
                f"fit_to_page, view_pt={view_pt}: editing_text_item vanished immediately"
            )
            assert canvas.scene.focusItem() is canvas.editing_text_item
            assert canvas.tool_mode == ToolMode.TEXT

            _send_key_to_canvas(canvas, Qt.Key_Escape)
            qtbot.wait(10)
            assert canvas.editing_text_item is None

        # 0.67 / 1.25 などの非整数ズーム倍率でも複数座標で検証
        sample_scene_points = [
            QPointF(150, 150),
            QPointF(241, 183),
            QPointF(337, 265),
            QPointF(423, 379),
        ]
        for scale in (0.67, 1.25):
            canvas.resetTransform()
            canvas.scale(scale, scale)
            qtbot.wait(20)

            for scene_pt in sample_scene_points:
                window.set_tool(ToolMode.TEXT)
                canvas.centerOn(scene_pt)
                qtbot.wait(10)
                view_pt = canvas.mapFromScene(scene_pt)
                assert canvas.viewport().rect().contains(view_pt)

                QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, view_pt)
                qtbot.wait(20)

                assert canvas.editing_text_item is not None, (
                    f"scale={scale}, pt={scene_pt}: editing_text_item vanished immediately"
                )
                assert canvas.scene.focusItem() is canvas.editing_text_item
                assert canvas.tool_mode == ToolMode.TEXT

                _send_key_to_canvas(canvas, Qt.Key_Escape)
                qtbot.wait(10)
                assert canvas.editing_text_item is None

    def test_text_tool_click_fractional_scene_pos_and_commit(self, qtbot, window):
        """小数シーン座標および拡大率1.0小数座標でのクリック→文字入力→別箇所クリック確定ができる"""
        canvas = window.canvas

        # 1. fit_to_page の小数シーン座標 (例: 206, 206 -> 小数座標) で直接再現・入力・確定
        window.fit_to_page()
        qtbot.wait(20)
        frac_view_pt = QPoint(206, 206)
        frac_scene_pt = canvas.mapToScene(frac_view_pt)
        assert (frac_scene_pt.x() % 1.0) != 0.0 and (frac_scene_pt.y() % 1.0) != 0.0

        window.set_tool(ToolMode.TEXT)
        assert canvas.continuous_text_input is False
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, frac_view_pt)
        qtbot.wait(20)

        assert canvas.editing_text_item is not None
        assert canvas.scene.focusItem() is canvas.editing_text_item
        assert canvas.tool_mode == ToolMode.TEXT

        QTest.keyClicks(canvas, "Note")
        _send_key_to_canvas(canvas, 0, text="-テスト")
        qtbot.wait(10)
        assert canvas.editing_text_item is not None
        assert canvas.editing_text_item.toPlainText() == "Note-テスト"

        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(350, 350))
        qtbot.wait(30)

        assert canvas.editing_text_item is None
        assert canvas.tool_mode == ToolMode.SELECT
        assert len(window.model.annotations) == 1
        ann1 = window.model.annotations[0]
        assert ann1.type == "text"
        assert ann1.text == "Note-テスト"
        assert ann1.id in canvas.annotation_items

        # 2. 拡大率 1.0 の小数イベント座標 (200.4, 200.4) でも入力・確定できること
        canvas.resetTransform()
        qtbot.wait(20)
        assert canvas.transform().m11() == pytest.approx(1.0)

        window.set_tool(ToolMode.TEXT)
        _click_fractional_viewport_pos(canvas, QPointF(200.4, 200.4))
        qtbot.wait(20)

        assert canvas.editing_text_item is not None
        assert canvas.scene.focusItem() is canvas.editing_text_item
        assert canvas.tool_mode == ToolMode.TEXT

        QTest.keyClicks(canvas, "ScaleOne")
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(400, 400))
        qtbot.wait(30)

        assert canvas.editing_text_item is None
        assert canvas.tool_mode == ToolMode.SELECT
        assert len(window.model.annotations) == 2
        assert window.model.annotations[1].text == "ScaleOne"

    def test_text_tool_continuous_input_on_non_integer_zoom(self, qtbot, window):
        """連続入力ON＋非整数ズーム倍率(1.25 / 0.67)で連続してテキスト注釈を追加できる"""
        canvas = window.canvas
        canvas.resetTransform()
        canvas.scale(1.25, 1.25)
        qtbot.wait(20)

        window.set_tool(ToolMode.TEXT)
        window.options_bar.tool_continuous_check.setChecked(True)
        qtbot.wait(10)
        assert canvas.continuous_text_input is True

        s1 = QPointF(337, 265)
        s2 = QPointF(423, 379)
        canvas.centerOn(s1)
        qtbot.wait(10)
        p1 = canvas.mapFromScene(s1)

        # 1件目開始・入力
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, p1)
        qtbot.wait(20)
        assert canvas.editing_text_item is not None
        assert canvas.tool_mode == ToolMode.TEXT
        QTest.keyClicks(canvas, "First")

        # 2件目クリックで1件目を確定しつつ即2件目の編集を開始
        canvas.resetTransform()
        canvas.scale(0.67, 0.67)
        canvas.centerOn(s2)
        qtbot.wait(10)
        p2 = canvas.mapFromScene(s2)
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, p2)
        qtbot.wait(20)
        assert len(window.model.annotations) == 1
        assert window.model.annotations[0].text == "First"
        assert canvas.editing_text_item is not None
        assert canvas.scene.focusItem() is canvas.editing_text_item
        assert canvas.tool_mode == ToolMode.TEXT

        # 2件目入力→連続入力OFFにして別箇所クリックで確定
        QTest.keyClicks(canvas, "Second")
        window.options_bar.tool_continuous_check.setChecked(False)
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(350, 350))
        qtbot.wait(30)

        assert canvas.editing_text_item is None
        assert canvas.tool_mode == ToolMode.SELECT
        assert [a.text for a in window.model.annotations] == ["First", "Second"]

    def test_text_tool_click_outside_page_bounds_starts_editing(self, qtbot, window):
        """scene.itemAtがNoneとなるページ外領域のクリックでも編集状態が開始される"""
        canvas = window.canvas
        window.fit_to_page()
        qtbot.wait(20)

        outside_view_pt = QPoint(10, 10)
        outside_scene_pt = canvas.mapToScene(outside_view_pt)
        if canvas.scene.itemAt(outside_scene_pt, canvas.transform()) is not None:
            outside_view_pt = QPoint(canvas.viewport().width() - 10, 10)
            outside_scene_pt = canvas.mapToScene(outside_view_pt)

        assert canvas.scene.itemAt(outside_scene_pt, canvas.transform()) is None

        window.set_tool(ToolMode.TEXT)
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, outside_view_pt)
        qtbot.wait(20)

        assert canvas.editing_text_item is not None
        assert canvas.scene.focusItem() is canvas.editing_text_item
        assert canvas.tool_mode == ToolMode.TEXT

    def test_inline_text_editor_zvalue_above_marker_and_legend(self, qtbot, window):
        """編集中のテキストアイテムはMarker(z=50)・Legend(z=40)より前面に配置される"""
        canvas = window.canvas
        canvas.resetTransform()
        qtbot.wait(20)

        marker_pos = QPointF(200, 200)
        legend_pos = QPointF(215, 190)
        window.on_marker_complete(marker_pos)
        window.on_legend_complete(legend_pos)
        qtbot.wait(20)

        marker_ann = [a for a in window.model.annotations if a.type == "marker"][0]
        legend_ann = [a for a in window.model.annotations if a.type == "legend"][0]
        marker_item = canvas.annotation_items[marker_ann.id]
        legend_item = canvas.annotation_items[legend_ann.id]

        window.set_tool(ToolMode.TEXT)
        canvas.centerOn(marker_pos)
        qtbot.wait(10)
        start_view_pt = canvas.mapFromScene(QPointF(195, 195))

        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, start_view_pt)
        qtbot.wait(20)

        editor = canvas.editing_text_item
        assert editor is not None
        assert editor.zValue() > marker_item.zValue()
        assert editor.zValue() > legend_item.zValue()
        assert editor.zValue() >= 100

        # マーカー・凡例と重なる領域まで文字を入力し、両者の重なり部分をクリックしても編集が終了しないこと
        QTest.keyClicks(canvas, "OverlapMarkerLegend")
        qtbot.wait(10)

        pt_on_marker = QPointF(200, 200)
        pt_on_legend = QPointF(225, 200)
        assert marker_item.contains(marker_item.mapFromScene(pt_on_marker))
        assert legend_item.contains(legend_item.mapFromScene(pt_on_legend))

        for overlap_scene_pt in (pt_on_marker, pt_on_legend):
            assert editor.contains(editor.mapFromScene(overlap_scene_pt))
            assert canvas.scene.itemAt(overlap_scene_pt, canvas.transform()) is editor

            overlap_view_pt = canvas.mapFromScene(overlap_scene_pt)
            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, overlap_view_pt)
            qtbot.wait(20)

            assert canvas.editing_text_item is editor
            assert canvas.scene.focusItem() is editor
            assert canvas.tool_mode == ToolMode.TEXT
