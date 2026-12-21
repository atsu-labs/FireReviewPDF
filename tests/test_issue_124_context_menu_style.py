"""Issue #124: PDFCanvas 各コンテキストメニューの QMenu スタイル共通化の回帰テスト。"""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtGui import QAction, QFontMetrics
from PySide6.QtWidgets import QApplication, QGraphicsPolygonItem, QMenu

from firereview.main_window import MainWindow
from firereview.ui.styles import GLOBAL_STYLE


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


class TestIssue124ContextMenuStyleUnification:
    def test_global_style_defines_all_qmenu_rules(self):
        """GLOBAL_STYLE に QMenu の共通スタイル定義が揃っていること"""
        for selector in (
            "QMenu {",
            "QMenu::item {",
            "QMenu::item:selected {",
            "QMenu::item:disabled {",
            "QMenu::separator {",
        ):
            assert selector in GLOBAL_STYLE

    def test_all_canvas_context_menus_inherit_global_style(self, qapp, monkeypatch):
        """PDFCanvas の全 6 コンテキストメニューが個別 styleSheet を持たず GLOBAL_STYLE を継承すること"""
        captured_menus = []

        class FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr("firereview.ui.canvas.view.QMenu", FakeMenu)

        win = MainWindow()
        try:
            canvas = win.canvas
            poly = QGraphicsPolygonItem()
            poly.setData(0, "poly-1")
            canvas.scene.addItem(poly)
            canvas.annotation_items["poly-1"] = poly
            handle = SimpleNamespace(parent_item=poly, index=0)

            invocations = [
                lambda: canvas._show_multi_object_context_menu(QPoint(0, 0), ["poly-1", "poly-2"]),
                lambda: canvas._show_object_context_menu(QPoint(0, 0), "poly-1"),
                lambda: canvas._show_canvas_context_menu(QPoint(0, 0), QPointF(10, 10)),
                lambda: canvas._show_vertex_context_menu(QPoint(0, 0), handle),
                lambda: canvas._show_edge_context_menu(QPoint(0, 0), poly, 0, QPointF(5, 5)),
                lambda: canvas._show_edit_exit_context_menu(QPoint(0, 0)),
            ]
            for invoke in invocations:
                invoke()

            assert len(captured_menus) == 6
            for menu in captured_menus:
                assert menu.parent() is canvas
                assert menu.styleSheet() == ""
                fm = QFontMetrics(menu.font())
                max_text_w = max(
                    (fm.horizontalAdvance(a.text()) for a in menu.actions() if not a.isSeparator()),
                    default=0,
                )
                assert menu.sizeHint().width() >= max_text_w

            # GLOBAL_STYLE 適用済みの親配下 QMenu で絵文字付き項目のサイズ計算が崩れないこと
            sample = QMenu(canvas)
            sample.addAction(QAction("📋 選択した 2 件をコピー", sample))
            fm = QFontMetrics(sample.font())
            assert sample.sizeHint().width() > fm.horizontalAdvance("📋 選択した 2 件をコピー")
        finally:
            win.close()
