"""Issue #94: 既存テキスト注釈のインプレース編集中に Backspace / Delete を押すと
文字ではなく注釈オブジェクト自体が削除される問題の回帰テスト。

根本原因: view.py keyPressEvent の Delete / Backspace 分岐（セクション3）は
新規テキスト入力中の一時アイテム editing_text_item だけをガードしており、
ダブルクリックで既存 CustomTextItem をインプレース編集中（editing_text_item は
None のまま）はガードが働かず、選択中の注釈が request_delete で削除されていた。
コピー/切り取り/貼り付けは #90 で get_active_text_editor_item() を使うよう修正済み
のため、Delete / Backspace 分岐も同じヘルパーを使うことで解消する。

ダブルクリック相当の実マウスイベントでインプレース編集に入り、実キーイベントで
検証する。
"""
import fitz
import pytest
from PySide6.QtCore import Qt, QPointF, QEvent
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
    assert win.document_manager.open_pdf(pdf_path) is True
    win.update_page_view()
    win.fit_to_page()
    qtbot.wait(50)
    yield win
    win.set_dirty(False)
    win.close()


def _add_text_annotation(window, text="テスト注記"):
    window.on_text_editing_finished(QPointF(100, 100), text, "", "BIZ UDゴシック", 12, "#ff0000")
    ann = window.model.annotations[-1]
    return ann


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
    assert canvas.editing_text_item is None  # 既存注釈の編集では一時アイテムは使われない
    assert item.textInteractionFlags() & Qt.TextEditorInteraction
    assert canvas.scene.focusItem() is item
    assert canvas.get_active_text_editor_item() is item
    # カーソルを末尾に置く（Backspace が末尾の1文字を消す状態にする）
    cursor = item.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    item.setTextCursor(cursor)
    return item


def _send_key_to_canvas(canvas, key, text=""):
    ev = QKeyEvent(QEvent.Type.KeyPress, key, Qt.NoModifier, text)
    canvas.keyPressEvent(ev)


class TestBackspaceDuringInplaceEditing:
    def test_backspace_edits_text_instead_of_deleting_annotation(self, qtbot, window):
        """インプレース編集中の Backspace は注釈を消さず、末尾の1文字を消す"""
        ann = _add_text_annotation(window, "テスト注記")
        item = _start_inplace_editing(qtbot, window, ann)

        _send_key_to_canvas(window.canvas, Qt.Key_Backspace)

        # 注釈は残っていること
        assert len(window.model.annotations) == 1
        assert ann.id in window.canvas.annotation_items
        # 末尾の1文字だけが消えていること
        assert item.toPlainText() == "テスト注"

    def test_delete_key_edits_text_instead_of_deleting_annotation(self, qtbot, window):
        """インプレース編集中の Delete は注釈を消さず、カーソル位置の1文字を消す"""
        ann = _add_text_annotation(window, "テスト注記")
        item = _start_inplace_editing(qtbot, window, ann)
        # カーソルを先頭に置く（Delete が先頭の1文字を消す状態にする）
        cursor = item.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        item.setTextCursor(cursor)

        _send_key_to_canvas(window.canvas, Qt.Key_Delete)

        assert len(window.model.annotations) == 1
        assert ann.id in window.canvas.annotation_items
        assert item.toPlainText() == "スト注記"

    def test_backspace_outside_editing_still_deletes_annotation(self, qtbot, window):
        """編集中でない場合の Backspace は従来通り選択中の注釈を削除する"""
        ann = _add_text_annotation(window, "テスト注記")
        window.set_tool(ToolMode.SELECT)
        window.canvas.select_annotations([ann.id])
        assert window.canvas.get_active_text_editor_item() is None

        _send_key_to_canvas(window.canvas, Qt.Key_Backspace)

        assert len(window.model.annotations) == 0
        assert ann.id not in window.canvas.annotation_items

    def test_tool_shortcut_key_types_character_during_inplace_editing(self, qtbot, window):
        """インプレース編集中に別ツールへの切替キー（T）を押してもツールは切り替わらず文字が入力される"""
        ann = _add_text_annotation(window, "テスト注記")
        item = _start_inplace_editing(qtbot, window, ann)
        assert window.canvas.tool_mode == ToolMode.SELECT
        tool_changes = []
        window.canvas.request_tool_change.connect(tool_changes.append)

        _send_key_to_canvas(window.canvas, Qt.Key_T, text="t")

        assert tool_changes == []
        assert window.canvas.tool_mode == ToolMode.SELECT
        assert len(window.model.annotations) == 1
        assert ann.id in window.canvas.annotation_items
        assert item.toPlainText() == "テスト注記t"

    def test_space_key_types_space_instead_of_temporary_pan_during_inplace_editing(self, qtbot, window):
        """インプレース編集中の Space キーは一時パンにならず半角スペースが入力される"""
        ann = _add_text_annotation(window, "テスト注記")
        item = _start_inplace_editing(qtbot, window, ann)

        _send_key_to_canvas(window.canvas, Qt.Key_Space, text=" ")

        assert not getattr(window.canvas, "_space_held", False)
        assert len(window.model.annotations) == 1
        assert ann.id in window.canvas.annotation_items
        assert item.toPlainText() == "テスト注記 "
