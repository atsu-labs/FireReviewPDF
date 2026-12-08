from PySide6.QtCore import Qt
from .base_tool import BaseCanvasTool

class TextTool(BaseCanvasTool):
    def mouse_press(self, event, scene):
        pos = self.canvas.mapToScene(event.pos())

        if event.button() == Qt.LeftButton:
            item = scene.itemAt(pos, self.canvas.transform())
            if self.canvas.editing_text_item is not None and item == self.canvas.editing_text_item:
                return False  # 編集中テキスト内部クリックはカーソル移動のため基底処理へ委譲

            if self.canvas.editing_text_item:
                self.canvas.editing_text_item.clearFocus()
                if not self.canvas.continuous_text_input:
                    return False

            self.canvas._start_inline_text_editing(pos)
            return True  # 同一クリックのフォールスルーによる即時focusOutを防止 (#93)

        return False
