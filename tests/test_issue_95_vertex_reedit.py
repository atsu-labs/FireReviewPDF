"""Issue #95: 頂点編集を再開して頂点をドラッグすると頂点が左上へ飛ぶ問題の回帰テスト。

根本原因は #96 と同一（SelectTool.mouse_release が release を消費し、
ハンドルのドラッグが正常終了しなかったこと）。ドラッグが未終了のまま
頂点編集を終えると Qt 側のドラッグ状態が残り、次セッションで作り直された
ハンドルでは座標変換がずれ、itemChange に「原点＋ドラッグ量」の位置が
渡って頂点へ書き込まれていた。#96 の修正で release が配送されるように
なったことで、本症状も解消することをこのテストで担保する。

1回目の編集では再現しないため、編集→終了→再開→ドラッグの2セッションを通し、
実マウス相当のイベント（press → 段階的 move → release）で検証する。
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
    v1 = canvas.mapFromScene(handle.scenePos())
    v2 = canvas.mapFromScene(handle.scenePos() + delta)
    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
    for i in range(1, steps + 1):
        v = v1 + (v2 - v1) * i / steps
        QTest.mouseMove(canvas.viewport(), QPoint(int(v.x()), int(v.y())))
    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
    qtbot.wait(50)


def _edit_session(qtbot, win, item_id, vertex_index, delta):
    canvas = win.canvas
    item = canvas.annotation_items[item_id]
    item.setSelected(True)
    canvas.start_node_editing(item_id)
    qtbot.wait(50)
    _drag_vertex(qtbot, canvas, canvas.vertex_handles[vertex_index], delta)
    canvas.end_node_editing()
    qtbot.wait(50)


class TestVertexReeditDrag:
    def test_second_session_drag_follows_mouse(self, qtbot, window):
        item_id, item = _draw_rectangle(qtbot, window)
        original = QPointF(item.polygon()[2])

        # 1回目の編集セッション（正常に動く）
        _edit_session(qtbot, window, item_id, 2, QPointF(50, 30))
        after_first = QPointF(item.polygon()[2])
        assert abs(after_first.x() - (original.x() + 50)) < 2
        assert abs(after_first.y() - (original.y() + 30)) < 2

        # 2回目の編集セッション: 頂点が左上（原点＋ドラッグ量）へ飛ばないこと
        _edit_session(qtbot, window, item_id, 2, QPointF(40, 20))
        after_second = QPointF(item.polygon()[2])
        assert abs(after_second.x() - (after_first.x() + 40)) < 2
        assert abs(after_second.y() - (after_first.y() + 20)) < 2

        # モデル側の座標もキャンバスと一致していること
        ann = window.canvas_controller._find_annotation(item_id)
        assert ann is not None
        assert abs(ann.points[2].x() - after_second.x()) < 2
        assert abs(ann.points[2].y() - after_second.y()) < 2
