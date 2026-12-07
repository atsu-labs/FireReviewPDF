"""Issue #96: 頂点ドラッグが Undo に記録されず、モデルにも反映されない問題の回帰テスト。

SelectTool.mouse_release が左ボタンの release を常に消費していたため、
シーングラバーの VertexHandleItem に mouseReleaseEvent が届かず、
ドラッグ完了通知（item_points_updated）が発火しなかった。

API の直接呼び出しでは再現しないため、実マウス相当のイベント
（press → 段階的 move → release）で検証する。
"""
import fitz
import pytest
from PySide6.QtCore import Qt, QPointF, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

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
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    win.fit_to_page()
    qtbot.wait(50)
    yield win
    win.set_dirty(False)


def _draw_rectangle(qtbot, win):
    """ポリゴンツールで矩形を描き、(item_id, item) を返す。"""
    canvas = win.canvas
    canvas.set_tool_mode(ToolMode.POLYGON_AREA)
    corners = [QPointF(300, 300), QPointF(700, 300), QPointF(700, 550), QPointF(300, 550)]
    for c in corners:
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, canvas.mapFromScene(c))
    QTest.mouseClick(canvas.viewport(), Qt.RightButton, Qt.NoModifier, canvas.mapFromScene(corners[0]))
    qtbot.wait(50)
    assert len(canvas.annotation_items) == 1
    item_id, item = next(iter(canvas.annotation_items.items()))
    canvas.set_tool_mode(ToolMode.SELECT)
    return item_id, item


def _drag_vertex(qtbot, canvas, handle, delta, steps=5):
    """頂点ハンドルを実マウス相当の段階的 move でドラッグする。"""
    v1 = canvas.mapFromScene(handle.scenePos())
    v2 = canvas.mapFromScene(handle.scenePos() + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(v.x()), int(v.y())))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(50)


def _setup_dragged_vertex(qtbot, win):
    """矩形を描いて頂点2をドラッグした状態を作る。"""
    canvas = win.canvas
    item_id, item = _draw_rectangle(qtbot, win)
    item.setSelected(True)
    canvas.start_node_editing(item_id)
    qtbot.wait(50)
    handle = canvas.vertex_handles[2]
    original = QPointF(item.polygon()[2])
    _drag_vertex(qtbot, canvas, handle, QPointF(50, 30))
    return item_id, item, original


class TestVertexDragUndo:
    def test_vertex_drag_emits_points_updated_and_pushes_undo(self, qtbot, window):
        canvas = window.canvas
        emissions = []
        canvas.item_points_updated.connect(lambda iid, pts: emissions.append((iid, list(pts))))

        item_id, item, original = _setup_dragged_vertex(qtbot, window)
        moved = QPointF(item.polygon()[2])
        assert moved != original

        # ドラッグ完了が通知され、モデルへも反映されること
        assert len(emissions) == 1
        assert emissions[0][0] == item_id
        ann = window.canvas_controller._find_annotation(item_id)
        assert ann is not None
        assert QPointF(ann.points[2]) == moved

        # Undo スタックに「頂点の編集」が積まれること
        stack = window.undo_stack
        assert stack.count() >= 2
        assert stack.command(stack.count() - 1).text() == "頂点の編集"

    def test_vertex_drag_undo_redo_roundtrip(self, qtbot, window):
        canvas = window.canvas
        item_id, item, original = _setup_dragged_vertex(qtbot, window)
        moved = QPointF(item.polygon()[2])
        ann = window.canvas_controller._find_annotation(item_id)

        canvas.end_node_editing()
        qtbot.wait(50)

        window.undo()
        qtbot.wait(50)
        assert QPointF(item.polygon()[2]) == original
        assert QPointF(ann.points[2]) == original

        window.canvas_controller.redo()
        qtbot.wait(50)
        assert QPointF(item.polygon()[2]) == moved
        assert QPointF(ann.points[2]) == moved
