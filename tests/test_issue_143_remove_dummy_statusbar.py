import pytest
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel

from firereview.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def main_window(qapp):
    win = MainWindow()
    yield win
    win.close()


class TestRemoveDummyStatusBar:
    """Issue #143: ダミーの座標表示付きステータスバーが削除されていることを検証する。"""

    def test_coord_label_and_status_bar_removed(self, main_window):
        # coord_label 属性および _setup_status_bar メソッドが存在しないこと
        assert not hasattr(main_window, "coord_label")
        assert not hasattr(main_window, "_setup_status_bar")

        # 子 QLabel にダミー座標テキストが存在しないこと
        for label in main_window.findChildren(QLabel):
            text = label.text()
            assert "X: 0.0px" not in text
            assert "Y: 0.0px" not in text

    def test_main_layout_has_no_dummy_status_bar_frame(self, main_window):
        layout = main_window.main_layout

        # 構成が toolbar, options_bar, content_area の 3 要素であること
        assert layout.count() == 3
        assert layout.itemAt(0).widget() is main_window.toolbar
        assert layout.itemAt(1).widget() is main_window.options_bar

        content_layout = layout.itemAt(2).layout()
        assert isinstance(content_layout, QHBoxLayout)
        assert content_layout.count() == 3
        assert content_layout.itemAt(0).widget() is main_window.navigator
        assert content_layout.itemAt(1).widget() is main_window.canvas
        assert content_layout.itemAt(2).widget() is main_window.prop_panel

        # main_layout 直下に高さ 25px 固定のダミーステータスバーフレームがないこと
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if isinstance(widget, QFrame):
                assert not (
                    widget.minimumHeight() == 25
                    and widget.maximumHeight() == 25
                )
