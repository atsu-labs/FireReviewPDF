"""Issue #101: 既存テキスト注釈のインプレース編集中に Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z を押すと
編集中のテキストではなくキャンバス側の Undo / Redo が実行される問題の回帰テスト。

根本原因:
1. MainWindow.undo() / redo() が canvas.editing_text_item のみを見ており、
   既存注釈のインプレース編集 (canvas.get_active_text_editor_item()) を対象外としていた。
2. 編集中テキストのドキュメントに Undo / Redo 履歴が残っていない場合でも
   canvas_controller.undo() / redo() へフォールバックしていた。
3. CustomTextItem の初期化時・編集終了時に QTextDocument の Undo/Redo スタックが
   クリアされず、別セッションの履歴が混入する状態になっていた。
"""
import fitz
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QTextCursor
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
    win.activateWindow()
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    win.fit_to_page()
    qtbot.wait(50)
    yield win
    win.set_dirty(False)
    win.close()


def _send_key_to_window(window, key, modifiers=Qt.NoModifier):
    ev = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    window.keyPressEvent(ev)


def _start_inplace_editing(qtbot, window, ann):
    """既存テキスト注釈をダブルクリックしてインプレース編集に入る"""
    canvas = window.canvas
    window.set_tool(ToolMode.SELECT)
    item = canvas.annotation_items[ann.id]
    item.setSelected(True)
    center = item.mapToScene(item.boundingRect().center())
    view_pos = canvas.mapFromScene(center)
    QTest.mouseDClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, view_pos)
    qtbot.wait(50)
    assert canvas.editing_text_item is None
    assert item.textInteractionFlags() & Qt.TextEditorInteraction
    assert canvas.scene.focusItem() is item
    assert canvas.get_active_text_editor_item() is item
    cursor = item.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    item.setTextCursor(cursor)
    return item


class TestInplaceTextUndoRedo:
    def test_ctrl_z_undoes_text_instead_of_canvas_during_inplace_editing(self, qtbot, window):
        """インプレース編集中のメニューUndo・Ctrl+Zはテキスト変更のみを元に戻す"""
        window.on_marker_complete(QPointF(50, 50))
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        assert window.undo_stack.count() == 2
        assert window.undo_stack.index() == 2
        assert window.menubar.undo_action.isEnabled() is True

        item = _start_inplace_editing(qtbot, window, text_ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        assert item.toPlainText() == "初期ABC"

        # 1. メニューバーの元に戻すアクション経由
        window.menubar.undo_action.trigger()
        assert item.toPlainText() == "初期"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.index() == 2
        assert window.canvas.get_active_text_editor_item() is item

        # 2. MainWindow の Ctrl+Z ショートカット経由
        QTest.keyClicks(window.canvas, "XYZ")
        qtbot.wait(10)
        assert item.toPlainText() == "初期XYZ"

        _send_key_to_window(window, Qt.Key_Z, Qt.ControlModifier)
        assert item.toPlainText() == "初期"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.index() == 2
        assert window.canvas.get_active_text_editor_item() is item

    def test_extra_ctrl_z_when_doc_undo_empty_does_not_undo_canvas(self, qtbot, window):
        """編集中テキストのUndo履歴が尽きた後にCtrl+Zしてもキャンバス側Undoは発火しない"""
        window.on_marker_complete(QPointF(50, 50))
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        assert window.undo_stack.index() == 2

        item = _start_inplace_editing(qtbot, window, text_ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        assert item.toPlainText() == "初期ABC"

        window.undo()
        assert item.toPlainText() == "初期"
        assert item.document().isUndoAvailable() is False

        # さらに window.undo() / Ctrl+Z を実行してもキャンバス側は戻らない
        window.undo()
        _send_key_to_window(window, Qt.Key_Z, Qt.ControlModifier)
        assert item.toPlainText() == "初期"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.index() == 2
        assert window.canvas.get_active_text_editor_item() is item

    def test_ctrl_y_and_ctrl_shift_z_redo_text_instead_of_canvas_during_inplace_editing(self, qtbot, window):
        """インプレース編集中のCtrl+Y / メニューやり直し / Ctrl+Shift+Zはテキストのみやり直す"""
        window.on_marker_complete(QPointF(50, 50))
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        window.on_marker_complete(QPointF(200, 200))
        assert len(window.model.annotations) == 3

        # キャンバス側で1回Undoし、Redoスタックにマーカー2を積む
        window.undo()
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True
        assert window.menubar.redo_action.isEnabled() is True

        item = _start_inplace_editing(qtbot, window, text_ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        assert item.toPlainText() == "初期ABC"

        window.undo()
        assert item.toPlainText() == "初期"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True

        # 1. Ctrl+Y
        _send_key_to_window(window, Qt.Key_Y, Qt.ControlModifier)
        assert item.toPlainText() == "初期ABC"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True

        # 2. メニューやり直しアクション
        window.undo()
        assert item.toPlainText() == "初期"
        window.menubar.redo_action.trigger()
        assert item.toPlainText() == "初期ABC"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True

        # 3. Ctrl+Shift+Z
        window.undo()
        assert item.toPlainText() == "初期"
        _send_key_to_window(window, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        assert item.toPlainText() == "初期ABC"
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True

    def test_extra_ctrl_y_when_doc_redo_empty_does_not_redo_canvas(self, qtbot, window):
        """編集中テキストのRedo履歴が空の状態でCtrl+Yしてもキャンバス側Redoは発火しない"""
        window.on_marker_complete(QPointF(50, 50))
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        window.on_marker_complete(QPointF(200, 200))
        window.undo()
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True

        item = _start_inplace_editing(qtbot, window, text_ann)
        assert item.document().isRedoAvailable() is False

        window.redo()
        _send_key_to_window(window, Qt.Key_Y, Qt.ControlModifier)
        assert len(window.model.annotations) == 2
        assert window.undo_stack.canRedo() is True
        assert window.canvas.get_active_text_editor_item() is item

    def test_second_inplace_edit_session_does_not_undo_previous_committed_session(self, qtbot, window):
        """2回目のインプレース編集セッション開始時は前回編集のドキュメントUndo履歴が引き継がれない"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]
        undo_count_before = window.undo_stack.count()

        # 1回目の編集で "初期1" に変更して確定
        item1 = _start_inplace_editing(qtbot, window, text_ann)
        QTest.keyClicks(window.canvas, "1")
        qtbot.wait(10)
        assert item1.toPlainText() == "初期1"
        item1.clearFocus()
        qtbot.wait(20)
        assert text_ann.text == "初期1"
        undo_count_after_first = window.undo_stack.count()
        assert undo_count_after_first == undo_count_before + 1

        # 2回目の編集セッション開始直後はドキュメント側Undo履歴が空で、window.undo()でも変わらないこと
        item2 = _start_inplace_editing(qtbot, window, text_ann)
        assert item2.document().isUndoAvailable() is False
        window.undo()
        assert item2.toPlainText() == "初期1"
        assert text_ann.text == "初期1"
        assert window.undo_stack.index() == undo_count_after_first

    def test_new_inline_editing_extra_ctrl_z_does_not_undo_canvas(self, qtbot, window):
        """新規インラインテキスト編集中も履歴枯渇後のCtrl+Zでキャンバス側Undoが動かない"""
        window.on_marker_complete(QPointF(50, 50))
        assert len(window.model.annotations) == 1
        assert window.undo_stack.index() == 1

        window.canvas._start_inline_text_editing(QPointF(150, 150))
        editor = window.canvas.editing_text_item
        assert editor is not None
        QTest.keyClicks(window.canvas, "New")
        qtbot.wait(10)
        assert editor.toPlainText() == "New"

        window.undo()
        assert editor.toPlainText() == ""
        assert editor.document().isUndoAvailable() is False

        # さらに window.undo() / Ctrl+Z してもマーカーは消えない
        window.undo()
        _send_key_to_window(window, Qt.Key_Z, Qt.ControlModifier)
        assert len(window.model.annotations) == 1
        assert window.undo_stack.index() == 1
        assert window.canvas.editing_text_item is editor

    def test_undo_redo_outside_editing_still_affects_canvas(self, qtbot, window):
        """インプレース編集を確定して終了した後は従来通りキャンバスUndo/Redoが機能する"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        text_ann = window.model.annotations[-1]

        item = _start_inplace_editing(qtbot, window, text_ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        item.clearFocus()
        qtbot.wait(20)

        assert window.canvas.get_active_text_editor_item() is None
        assert text_ann.text == "初期ABC"

        window.undo()
        assert text_ann.text == "初期"

        window.redo()
        assert text_ann.text == "初期ABC"
