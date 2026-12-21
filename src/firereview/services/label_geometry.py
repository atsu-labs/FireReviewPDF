"""図形ラベルの基準位置計算とオフセット定数（キャンバス描画・PDF出力で共通利用）。"""

import math
from typing import Optional, Sequence, Tuple

POLYLINE_LABEL_Y_OFFSET: float = -15.0
CIRCLE_LABEL_Y_OFFSET: float = -10.0
ARC_LABEL_RADIAL_OFFSET: float = 10.0
FALLBACK_LABEL_Y_OFFSET: float = -15.0

PointXY = Tuple[float, float]


def compute_line_label_ref_pos(
    x1: float, y1: float, x2: float, y2: float
) -> PointXY:
    """直線ラベルの基準位置（線分の中点）を返す。"""
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def compute_polyline_label_ref_pos(
    end_x: float,
    end_y: float,
    y_offset: float = POLYLINE_LABEL_Y_OFFSET,
) -> PointXY:
    """折れ線・矢印ラベルの基準位置（終点 + Yオフセット）を返す。"""
    return (end_x, end_y + y_offset)


def compute_polygon_label_ref_pos(
    points_xy: Sequence[PointXY],
) -> Optional[PointXY]:
    """多角形ラベルの基準位置（全頂点の平均座標）を返す。頂点がない場合は None。"""
    if not points_xy:
        return None
    n = len(points_xy)
    return (
        sum(x for x, _ in points_xy) / n,
        sum(y for _, y in points_xy) / n,
    )


def compute_circle_label_ref_pos(
    cx: float,
    cy: float,
    radius: float,
    y_offset: float = CIRCLE_LABEL_Y_OFFSET,
) -> PointXY:
    """円ラベルの基準位置（上端 + Yオフセット）を返す。"""
    return (cx, cy - radius + y_offset)


def compute_arc_label_ref_pos(
    cx: float,
    cy: float,
    radius: float,
    drag_angle_deg: float,
    radial_offset: float = ARC_LABEL_RADIAL_OFFSET,
) -> PointXY:
    """円弧ラベルの基準位置（中心から drag_angle 方向に radius + radial_offset）を返す。"""
    mid_rad = math.radians(drag_angle_deg)
    label_radius = radius + radial_offset
    return (
        cx + label_radius * math.cos(mid_rad),
        cy + label_radius * math.sin(mid_rad),
    )
