"""Issue #144: 直線（polyline）の頂点編集中に始点・終点マーカーが追従しない問題の回帰テスト。

_update_item_geometry() の QGraphicsPathItem 分岐で端点マーカー（arrow / circle）が
再生成されていなかったため、ドラッグ中はマーカーが元の位置・向きのまま取り残されていた。
共通ヘルパー _refresh_polyline_endpoint_markers() により、頂点移動中・確定後・
Undo/Redo 後を通じて位置・向き・サイズ（線幅）・色が正しく反映されることを検証する。
"""
import math

import fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsPathItem,
    QMessageBox,
)

from firereview.main_window import MainWindow
from firereview.services.units import compute_marker_size_pt, pt_to_canvas_px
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


def _create_polyline(
    win,
    points,
    *,
    start_marker="",
    end_marker="",
    color="#ff3366",
    line_width=2.5,
):
    """CanvasController 経由で折れ線注釈を追加し、(item_id, item) を返す。"""
    tc = win.tool_controller
    tc.current_shape_color = color
    tc.current_line_width = line_width
    tc.current_start_marker = start_marker
    tc.current_end_marker = end_marker
    win.canvas_controller.on_polyline_complete([QPointF(p) for p in points])
    item_id, item = next(iter(win.canvas.annotation_items.items()))
    win.canvas.set_tool_mode(ToolMode.SELECT)
    return item_id, item


def _marker_children(item):
    return [c for c in item.childItems() if c.data(2) == "marker"]


def _path_points(item):
    path = item.path()
    return [QPointF(path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())]


def _expected_arrow_vertices(point, neighbor, line_width_pt):
    marker_size_px = pt_to_canvas_px(compute_marker_size_pt(line_width_pt))
    dx = point.x() - neighbor.x()
    dy = point.y() - neighbor.y()
    length = math.sqrt(dx * dx + dy * dy)
    dx /= length
    dy /= length
    perp_x, perp_y = -dy, dx
    bx = point.x() - dx * marker_size_px
    by = point.y() - dy * marker_size_px
    wing1 = QPointF(bx + perp_x * marker_size_px * 0.45, by + perp_y * marker_size_px * 0.45)
    wing2 = QPointF(bx - perp_x * marker_size_px * 0.45, by - perp_y * marker_size_px * 0.45)
    return (wing1, QPointF(point), wing2)


def _arrow_vertices(marker_item):
    assert isinstance(marker_item, QGraphicsPathItem)
    path = marker_item.path()
    assert path.elementCount() >= 3
    return tuple(QPointF(path.elementAt(i).x, path.elementAt(i).y) for i in range(3))


def _assert_point_close(actual, expected, tol=1e-2):
    assert abs(actual.x() - expected.x()) < tol, f"x mismatch: {actual.x()} != {expected.x()}"
    assert abs(actual.y() - expected.y()) < tol, f"y mismatch: {actual.y()} != {expected.y()}"


def _assert_arrow_matches(marker_item, point, neighbor, line_width_pt, color):
    actual = _arrow_vertices(marker_item)
    expected = _expected_arrow_vertices(point, neighbor, line_width_pt)
    for a, e in zip(actual, expected):
        _assert_point_close(a, e)
    assert marker_item.brush().color().name() == color.lower()


def _assert_circle_matches(marker_item, center, line_width_pt, color):
    assert isinstance(marker_item, QGraphicsEllipseItem)
    rect = marker_item.rect()
    expected_size = pt_to_canvas_px(compute_marker_size_pt(line_width_pt))
    _assert_point_close(rect.center(), center)
    assert abs(rect.width() - expected_size) < 1e-2
    assert abs(rect.height() - expected_size) < 1e-2
    assert marker_item.brush().color().name() == color.lower()
    assert marker_item.pen().color().name() == color.lower()


def _split_circle_and_arrow(item):
    markers = _marker_children(item)
    assert len(markers) == 2
    circles = [m for m in markers if isinstance(m, QGraphicsEllipseItem)]
    arrows = [m for m in markers if isinstance(m, QGraphicsPathItem)]
    assert len(circles) == 1
    assert len(arrows) == 1
    return circles[0], arrows[0]


def _arrow_closest_to(markers, target_pt):
    return min(
        markers,
        key=lambda m: (
            (_arrow_vertices(m)[1].x() - target_pt.x()) ** 2
            + (_arrow_vertices(m)[1].y() - target_pt.y()) ** 2
        ),
    )


class TestVertexEndpointMarkers:
    def test_on_vertex_moved_updates_circle_and_arrow_markers(self, qtbot, window):
        canvas = window.canvas
        color = "#ff3366"
        line_width = 2.5
        p0, p1 = QPointF(200, 250), QPointF(500, 250)
        item_id, item = _create_polyline(
            window,
            [p0, p1],
            start_marker="circle",
            end_marker="arrow",
            color=color,
            line_width=line_width,
        )
        canvas.start_node_editing(item_id)
        qtbot.wait(50)

        # ドロップ確定前の on_vertex_moved() で始点丸・終点矢印の向きが追従する
        new_p0 = QPointF(220, 420)
        canvas.on_vertex_moved(item, 0, new_p0)
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, new_p0, line_width, color)
        _assert_arrow_matches(arrow, p1, new_p0, line_width, color)

        # 終点移動でも矢印の位置・向き・サイズ・色がリアルタイムに追従する
        new_p1 = QPointF(620, 320)
        canvas.on_vertex_moved(item, 1, new_p1)
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, new_p0, line_width, color)
        _assert_arrow_matches(arrow, new_p1, new_p0, line_width, color)

    def test_real_mouse_drag_updates_markers_before_release(self, qtbot, window):
        canvas = window.canvas
        color = "#3366ff"
        line_width = 2.0
        p0, p1 = QPointF(220, 300), QPointF(520, 300)
        item_id, item = _create_polyline(
            window,
            [p0, p1],
            start_marker="circle",
            end_marker="arrow",
            color=color,
            line_width=line_width,
        )
        item.setSelected(True)
        canvas.start_node_editing(item_id)
        qtbot.wait(50)

        # 終点ハンドルをドラッグし、mouseRelease 前の時点で矢印マーカーが追従することを確認
        end_handle = canvas.vertex_handles[1]
        v_start = canvas.mapFromScene(end_handle.scenePos())
        v_mid = canvas.mapFromScene(end_handle.scenePos() + QPointF(80, 90))
        QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v_start)
        QTest.mouseMove(canvas.viewport(), QPoint(int(v_mid.x()), int(v_mid.y())))
        qtbot.wait(20)

        mid_pts = _path_points(item)
        assert (mid_pts[1] - p1).manhattanLength() > 40
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, mid_pts[0], line_width, color)
        _assert_arrow_matches(arrow, mid_pts[1], mid_pts[0], line_width, color)

        QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v_mid)
        qtbot.wait(50)

        # 始点ハンドルもドラッグ中（release 前）に丸マーカー移動と矢印向き更新が反映される
        start_handle = canvas.vertex_handles[0]
        s_start = canvas.mapFromScene(start_handle.scenePos())
        s_mid = canvas.mapFromScene(start_handle.scenePos() + QPointF(-40, -100))
        QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, s_start)
        QTest.mouseMove(canvas.viewport(), QPoint(int(s_mid.x()), int(s_mid.y())))
        qtbot.wait(20)

        mid_pts2 = _path_points(item)
        assert (mid_pts2[0] - p0).manhattanLength() > 40
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, mid_pts2[0], line_width, color)
        _assert_arrow_matches(arrow, mid_pts2[1], mid_pts2[0], line_width, color)

        QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, s_mid)
        qtbot.wait(50)

    def test_moving_interior_vertices_updates_arrow_orientation(self, qtbot, window):
        canvas = window.canvas
        color = "#009988"
        line_width = 1.5
        pts = [QPointF(180, 220), QPointF(340, 220), QPointF(480, 360), QPointF(640, 360)]
        item_id, item = _create_polyline(
            window,
            pts,
            start_marker="arrow",
            end_marker="arrow",
            color=color,
            line_width=line_width,
        )
        canvas.start_node_editing(item_id)
        qtbot.wait(50)

        init_markers = _marker_children(item)
        assert len(init_markers) == 2
        init_start_wings = _arrow_vertices(_arrow_closest_to(init_markers, pts[0]))[0]
        init_end_wings = _arrow_vertices(_arrow_closest_to(init_markers, pts[3]))[0]

        # 2番目の頂点を移動すると、始点矢印の頂点は固定のまま翼座標（向き）が更新される
        new_p1 = QPointF(300, 420)
        canvas.on_vertex_moved(item, 1, new_p1)
        markers = _marker_children(item)
        assert len(markers) == 2
        start_arrow = _arrow_closest_to(markers, pts[0])
        end_arrow = _arrow_closest_to(markers, pts[3])
        _assert_arrow_matches(start_arrow, pts[0], new_p1, line_width, color)
        _assert_arrow_matches(end_arrow, pts[3], pts[2], line_width, color)
        assert (_arrow_vertices(start_arrow)[0] - init_start_wings).manhattanLength() > 1.0

        # 最後から2番目の頂点を移動すると、終点矢印の向きがリアルタイムに更新される
        new_p2 = QPointF(540, 180)
        canvas.on_vertex_moved(item, 2, new_p2)
        markers = _marker_children(item)
        assert len(markers) == 2
        start_arrow = _arrow_closest_to(markers, pts[0])
        end_arrow = _arrow_closest_to(markers, pts[3])
        _assert_arrow_matches(start_arrow, pts[0], new_p1, line_width, color)
        _assert_arrow_matches(end_arrow, pts[3], new_p2, line_width, color)
        assert (_arrow_vertices(end_arrow)[0] - init_end_wings).manhattanLength() > 1.0

    def test_commit_and_undo_redo_preserve_marker_attributes(self, qtbot, window):
        canvas = window.canvas
        color = "#12ab34"
        line_width = 3.0
        pts = [QPointF(200, 260), QPointF(360, 260), QPointF(540, 320)]
        item_id, item = _create_polyline(
            window,
            pts,
            start_marker="circle",
            end_marker="arrow",
            color=color,
            line_width=line_width,
        )
        orig_pts = _path_points(item)

        item.setSelected(True)
        canvas.start_node_editing(item_id)
        qtbot.wait(50)

        handle = canvas.vertex_handles[2]
        v1 = canvas.mapFromScene(handle.scenePos())
        v2 = canvas.mapFromScene(handle.scenePos() + QPointF(60, 110))
        QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v1)
        for i in range(1, 5):
            v = v1 + (v2 - v1) * i / 4
            QTest.mouseMove(canvas.viewport(), QPoint(int(v.x()), int(v.y())))
        QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, v2)
        qtbot.wait(50)

        moved_pts = _path_points(item)
        assert (moved_pts[2] - orig_pts[2]).manhattanLength() > 40
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, moved_pts[0], line_width, color)
        _assert_arrow_matches(arrow, moved_pts[2], moved_pts[1], line_width, color)

        canvas.end_node_editing()
        qtbot.wait(50)

        # Undo 後も元の位置・向き・線幅（サイズ）・色が復元される
        window.undo()
        qtbot.wait(50)
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, orig_pts[0], line_width, color)
        _assert_arrow_matches(arrow, orig_pts[2], orig_pts[1], line_width, color)

        # Redo 後も編集後の位置・向き・線幅（サイズ）・色が復元される
        window.canvas_controller.redo()
        qtbot.wait(50)
        circle, arrow = _split_circle_and_arrow(item)
        _assert_circle_matches(circle, moved_pts[0], line_width, color)
        _assert_arrow_matches(arrow, moved_pts[2], moved_pts[1], line_width, color)

    def test_no_markers_and_other_shapes_unaffected(self, qtbot, window):
        canvas = window.canvas

        # マーカー未設定の polyline
        _, plain_line = _create_polyline(
            window,
            [QPointF(100, 100), QPointF(250, 100)],
            start_marker="",
            end_marker="",
        )
        canvas.on_vertex_moved(plain_line, 1, QPointF(300, 160))
        assert _marker_children(plain_line) == []
        _assert_point_close(_path_points(plain_line)[1], QPointF(300, 160))

        # polygon
        canvas.add_polygon_annotation(
            [QPointF(100, 200), QPointF(220, 200), QPointF(220, 320), QPointF(100, 320)],
            item_id="poly-1",
        )
        poly_item = canvas.annotation_items["poly-1"]
        canvas.on_vertex_moved(poly_item, 2, QPointF(260, 350))
        assert _marker_children(poly_item) == []
        _assert_point_close(QPointF(poly_item.polygon()[2]), QPointF(260, 350))

        # cloud
        canvas.add_cloud_annotation(
            [QPointF(320, 200), QPointF(440, 200), QPointF(440, 320), QPointF(320, 320)],
            item_id="cloud-1",
        )
        cloud_item = canvas.annotation_items["cloud-1"]
        canvas.on_vertex_moved(cloud_item, 1, QPointF(470, 210))
        canvas._refresh_polyline_endpoint_markers(cloud_item, "arrow", "circle")
        assert _marker_children(cloud_item) == []
        _assert_point_close(cloud_item.points()[1], QPointF(470, 210))

        # arc（中心マーカーが保持されること）
        canvas.add_arc_annotation(
            QPointF(400, 500),
            80.0,
            0.0,
            90.0,
            item_id="arc-1",
            center_marker="cross",
        )
        arc_item = canvas.annotation_items["arc-1"]
        arc_markers_before = _marker_children(arc_item)
        assert len(arc_markers_before) == 1
        canvas.on_vertex_moved(arc_item, 0, QPointF(420, 520))
        canvas._refresh_polyline_endpoint_markers(arc_item, "arrow", "circle")
        assert _marker_children(arc_item) == arc_markers_before
