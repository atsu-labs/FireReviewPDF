"""Issue #102: テキスト注釈のインプレース編集中に Escape を押しても
編集状態が終了せず選択解除だけ行われる問題の回帰テスト。

仕様:
- インプレース編集中に Escape を押すと、編集開始前の文字列へロールバックして
  編集状態（フォーカス・TextEditorInteraction）を終了し、注釈の選択状態は維持する。
- 2回目の Escape で選択解除（またはラベル移動モード終了）が行われる。
"""
import fitz
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from firereview.main_window import MainWindow
from firereview.ui.canvas import ToolMode
from firereview.ui.canvas.items import CustomTextItem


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


class TestInplaceTextEscape:
    def test_escape_rolls_back_and_exits_inplace_editing_while_keeping_selection(self, qtbot, window):
        """Escapeで編集前の文字列へロールバックして編集終了し、選択状態は維持する"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]
        window.set_dirty(False)
        undo_count = window.undo_stack.count()

        item = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        assert item.toPlainText() == "初期ABC"

        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)

        assert item.toPlainText() == "初期"
        assert ann.text == "初期"
        assert item.textInteractionFlags() == Qt.NoTextInteraction
        assert window.canvas.scene.focusItem() is None
        assert window.canvas.get_active_text_editor_item() is None
        assert item.isSelected() is True
        assert window.undo_stack.count() == undo_count
        assert window.is_dirty is False
        assert window.canvas_controller.can_copy_or_cut() is True

    def test_second_escape_clears_selection_after_inplace_edit_cancel(self, qtbot, window):
        """1回目のEscapeで編集終了した後の2回目のEscapeで選択解除が行われる"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]

        item = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)

        # 1回目: 編集キャンセル・選択維持
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert item.isSelected() is True
        assert window.canvas.get_active_text_editor_item() is None

        # 2回目: 選択解除とシグナル通知
        cleared_calls = []
        changed_calls = []
        window.canvas.selection_cleared.connect(lambda: cleared_calls.append(True))
        window.canvas.selection_changed.connect(lambda ids: changed_calls.append(ids))

        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)

        assert item.isSelected() is False
        assert len(window.canvas.scene.selectedItems()) == 0
        assert len(cleared_calls) == 1
        assert changed_calls == [[]]

    def test_escape_without_text_change_exits_editing_and_keeps_selection(self, qtbot, window):
        """文字を変更せずEscapeを押した場合も編集状態を終了し選択状態を維持する"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]

        item = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)

        assert item.toPlainText() == "初期"
        assert ann.text == "初期"
        assert item.textInteractionFlags() == Qt.NoTextInteraction
        assert window.canvas.get_active_text_editor_item() is None
        assert item.isSelected() is True

    def test_escape_after_clearing_all_text_restores_initial_text(self, qtbot, window):
        """全削除後にEscapeを押した場合も編集開始前の文字列へ復元される"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]
        undo_count = window.undo_stack.count()

        item = _start_inplace_editing(qtbot, window, ann)
        cursor = item.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        item.setTextCursor(cursor)
        QTest.keyClick(window.canvas, Qt.Key_Backspace)
        qtbot.wait(10)
        assert item.toPlainText() == ""

        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)

        assert item.toPlainText() == "初期"
        assert ann.text == "初期"
        assert item.textInteractionFlags() == Qt.NoTextInteraction
        assert window.canvas.get_active_text_editor_item() is None
        assert window.undo_stack.count() == undo_count

    def test_escape_in_second_session_rolls_back_to_second_session_initial_text(self, qtbot, window):
        """2回目の編集セッションでのEscapeは前回確定文字列へ戻る"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]

        # 1回目セッションで "初期1" に変更して確定
        item1 = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "1")
        qtbot.wait(10)
        item1.clearFocus()
        qtbot.wait(20)
        assert ann.text == "初期1"
        undo_count_after_first = window.undo_stack.count()

        # 2回目セッションで "2" を追記したあと Escape -> "初期1" へ戻る
        item2 = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "2")
        qtbot.wait(10)
        assert item2.toPlainText() == "初期12"

        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)

        assert item2.toPlainText() == "初期1"
        assert ann.text == "初期1"
        assert window.undo_stack.count() == undo_count_after_first

    def test_can_commit_new_edit_normally_after_escape_cancel(self, qtbot, window):
        """Escapeでキャンセルした後に再度編集して確定すれば正常にモデルとUndoに反映される"""
        window.on_text_editing_finished(QPointF(100, 100), "初期", "", "BIZ UDゴシック", 12, "#ff0000")
        ann = window.model.annotations[-1]
        undo_count_initial = window.undo_stack.count()

        # 1回目: Escape でキャンセル
        item = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "ABC")
        qtbot.wait(10)
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert ann.text == "初期"
        assert window.undo_stack.count() == undo_count_initial

        # 2回目: 編集して確定
        item = _start_inplace_editing(qtbot, window, ann)
        QTest.keyClicks(window.canvas, "DEF")
        qtbot.wait(10)
        item.clearFocus()
        qtbot.wait(20)

        assert ann.text == "初期DEF"
        assert item.toPlainText() == "初期DEF"
        assert window.undo_stack.count() == undo_count_initial + 1

    def test_escape_cancels_label_inplace_text_edit_before_exiting_label_mode(self, qtbot, window):
        """ラベル編集モード中にラベルをインプレース編集した場合、1回目Escapeで文字編集終了、2回目でラベルモード終了"""
        window.on_polyline_complete([QPointF(100, 100), QPointF(300, 100)])
        line_ann = window.model.annotations[-1]
        window.on_property_changed(line_ann.id, {"text": "10.0m"})

        window.set_tool(ToolMode.SELECT)
        window.canvas.start_label_editing(line_ann.id)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id == line_ann.id

        label_item = next(
            sc_item
            for sc_item in window.canvas.scene.items()
            if isinstance(sc_item, CustomTextItem)
            and sc_item.data(0) == line_ann.id
            and sc_item.data(3) == "label"
        )

        # ダブルクリックしてインプレース編集に入り末尾に "XYZ" を追記
        center = label_item.mapToScene(label_item.boundingRect().center())
        QTest.mouseDClick(
            window.canvas.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            window.canvas.mapFromScene(center),
        )
        qtbot.wait(50)
        assert window.canvas.get_active_text_editor_item() is label_item
        cursor = label_item.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        label_item.setTextCursor(cursor)
        QTest.keyClicks(window.canvas, "XYZ")
        qtbot.wait(10)
        assert label_item.toPlainText() == "10.0mXYZ"

        # 1回目のEscape: ラベルテキスト編集をキャンセルして元の "10.0m" に戻し、ラベルモードは維持
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert label_item.toPlainText() == "10.0m"
        assert line_ann.text == "10.0m"
        assert label_item.textInteractionFlags() == Qt.NoTextInteraction
        assert window.canvas.get_active_text_editor_item() is None
        assert window.canvas.editing_label_item_id == line_ann.id

        # 2回目のEscape: ラベル移動モードを終了
        QTest.keyClick(window.canvas, Qt.Key_Escape)
        qtbot.wait(20)
        assert window.canvas.editing_label_item_id is None
