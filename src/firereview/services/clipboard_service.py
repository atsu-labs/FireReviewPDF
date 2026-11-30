"""描画注釈のクリップボード連携および複製・配置計算サービス"""

import copy
import json
import math
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QByteArray, QMimeData, QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath

from firereview.models import Annotation, BaseAnnotation, DrawingModel
from firereview.services.measurement_service import MeasurementService

CLIPBOARD_MIME_TYPE = "application/x-firereview-annotations+json"
CLIPBOARD_FORMAT_VERSION = 1
DEFAULT_PASTE_OFFSET = QPointF(20.0, 20.0)
MEASURABLE_TYPES = ("line", "polyline", "polygon", "circle", "arc")


def _to_qpointf(pt: Any) -> QPointF:
    """座標表現（QPointF または (x, y) シーケンス）を QPointF に変換する"""
    if isinstance(pt, QPointF):
        return QPointF(pt.x(), pt.y())
    return QPointF(float(pt[0]), float(pt[1]))


def _merge_rects(rects: List[QRectF]) -> Optional[QRectF]:
    """有効な QRectF リストの外接矩形（幅・高さが 0 の線や点を含む）を結合して返す"""
    valid = [r for r in rects if r is not None and r.isValid()]
    if not valid:
        return None
    min_x = min(r.left() for r in valid)
    min_y = min(r.top() for r in valid)
    max_x = max(r.right() for r in valid)
    max_y = max(r.bottom() for r in valid)
    return QRectF(min_x, min_y, max_x - min_x, max_y - min_y)


class ClipboardService:
    """OSクリップボード（カスタムMIME）による注釈のシリアライズ・複製・配置計算を担うサービス"""

    MIME_TYPE = CLIPBOARD_MIME_TYPE
    FORMAT_VERSION = CLIPBOARD_FORMAT_VERSION
    DEFAULT_PASTE_OFFSET = DEFAULT_PASTE_OFFSET

    @classmethod
    def serialize_payload(
        cls,
        annotations: List[BaseAnnotation],
        source_doc_id: str,
        source_page: int,
        is_cut: bool = False,
        token: Optional[str] = None,
    ) -> Tuple[bytes, str]:
        """注釈リストをカスタムMIME格納用のUTF-8 JSONバイト列へシリアライズする"""
        used_token = token or str(uuid.uuid4())
        payload = {
            "version": cls.FORMAT_VERSION,
            "token": used_token,
            "source_doc_id": str(source_doc_id),
            "source_page": int(source_page),
            "is_cut": bool(is_cut),
            "annotations": [ann.to_dict() for ann in annotations],
        }
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return raw_bytes, used_token

    @classmethod
    def deserialize_payload(cls, raw_bytes: Any) -> Optional[Dict[str, Any]]:
        """カスタムMIMEバイト列を検証・デシリアライズする（不正時は None）"""
        if not raw_bytes:
            return None
        try:
            text = bytes(raw_bytes).decode("utf-8")
            data = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            return None

        if not isinstance(data, dict):
            return None
        if data.get("version") != cls.FORMAT_VERSION:
            return None
        annotations = data.get("annotations")
        if not isinstance(annotations, list) or not annotations:
            return None
        if not all(isinstance(item, dict) for item in annotations):
            return None
        return data

    @classmethod
    def write_to_clipboard(
        cls,
        clipboard: Any,
        annotations: List[BaseAnnotation],
        source_doc_id: str,
        source_page: int,
        is_cut: bool = False,
        max_retries: int = 5,
        retry_delay_sec: float = 0.02,
    ) -> Optional[str]:
        """注釈リストを独自MIMEデータとしてOSクリップボードへ書き込む（競合時はリトライする）"""
        if clipboard is None or not annotations:
            return None
        raw_bytes, token = cls.serialize_payload(
            annotations,
            source_doc_id=source_doc_id,
            source_page=source_page,
            is_cut=is_cut,
        )
        attempts = max(1, int(max_retries))
        for attempt in range(attempts):
            mime = QMimeData()
            # テキスト入力欄へ生JSONが誤貼付されないよう text/plain は設定しない
            mime.setData(cls.MIME_TYPE, QByteArray(raw_bytes))
            clipboard.setMimeData(mime)

            written = cls.read_from_clipboard(clipboard)
            if written is not None and written.get("token") == token:
                return token

            if attempt < attempts - 1 and retry_delay_sec > 0:
                time.sleep(retry_delay_sec)

        return None

    @classmethod
    def read_from_clipboard(cls, clipboard: Any) -> Optional[Dict[str, Any]]:
        """OSクリップボードから有効な注釈ペイロードを読み取る"""
        if clipboard is None:
            return None
        mime = clipboard.mimeData()
        if mime is None or not mime.hasFormat(cls.MIME_TYPE):
            return None
        raw = mime.data(cls.MIME_TYPE)
        return cls.deserialize_payload(bytes(raw))

    @classmethod
    def has_valid_annotations(cls, clipboard: Any) -> bool:
        """クリップボードに貼り付け可能な注釈データが存在するか判定する"""
        return cls.read_from_clipboard(clipboard) is not None

    @staticmethod
    def compute_annotation_bounding_rect(ann: BaseAnnotation) -> Optional[QRectF]:
        """単一注釈のシーン座標系における外接矩形を計算する"""
        pts = [_to_qpointf(p) for p in getattr(ann, "points", [])]
        if not pts:
            return None

        ann_type = getattr(ann, "type", "")
        if ann_type in ("line", "polyline", "polygon", "cloud"):
            xs = [p.x() for p in pts]
            ys = [p.y() for p in pts]
            return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

        if ann_type == "circle":
            center = pts[0]
            r = max(0.0, float(getattr(ann, "radius_px", 0.0)))
            return QRectF(center.x() - r, center.y() - r, 2.0 * r, 2.0 * r)

        if ann_type == "arc":
            center = pts[0]
            r = max(0.0, float(getattr(ann, "radius_px", 0.0)))
            if r <= 0.0:
                return QRectF(center.x(), center.y(), 0.0, 0.0)
            drag_angle = float(getattr(ann, "drag_angle", 0.0))
            arc_span = float(getattr(ann, "arc_span", 30.0))
            show_radial = bool(getattr(ann, "show_radial_line", False))
            center_marker = getattr(ann, "center_marker", "")

            path = QPainterPath()
            rect = QRectF(center.x() - r, center.y() - r, r * 2.0, r * 2.0)
            start_angle = -drag_angle - arc_span / 2.0
            path.arcMoveTo(rect, start_angle)
            path.arcTo(rect, start_angle, arc_span)
            if show_radial:
                path.moveTo(center)
                mid_rad = math.radians(drag_angle)
                mid_pt = QPointF(
                    center.x() + r * math.cos(mid_rad),
                    center.y() + r * math.sin(mid_rad),
                )
                path.lineTo(mid_pt)
            rects = [path.boundingRect()]
            if center_marker:
                rects.append(QRectF(center.x(), center.y(), 0.0, 0.0))
            return _merge_rects(rects)

        if ann_type == "marker":
            pos = pts[0]
            return QRectF(pos.x() - 14.0, pos.y() - 14.0, 28.0, 28.0)

        if ann_type == "text":
            pos = pts[0]
            font_size = max(1, int(getattr(ann, "font_size", 12) or 12))
            font = QFont("BIZ UDゴシック")
            font.setPixelSize(font_size)
            metrics = QFontMetricsF(font)
            lines = (getattr(ann, "text", "") or "").splitlines() or [""]
            width = max([metrics.horizontalAdvance(line) for line in lines] + [10.0])
            height = max(float(font_size), metrics.height() * len(lines))
            rects = [QRectF(pos.x(), pos.y(), width, height)]
            if getattr(ann, "has_leader", False) and len(pts) >= 2:
                lp = pts[1]
                rects.append(QRectF(lp.x(), lp.y(), 0.0, 0.0))
            return _merge_rects(rects)

        if ann_type == "legend":
            pos = pts[0]
            font_size = max(1, int(getattr(ann, "font_size", 12) or 12))
            width = float(max(150, int(font_size * 16.6)))
            title_h = max(24, int(font_size * 2.6))
            row_h = max(20, int(font_size * 2.5))
            height = float(title_h + row_h + 10)
            return QRectF(pos.x(), pos.y(), width, height)

        xs = [p.x() for p in pts]
        ys = [p.y() for p in pts]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    @classmethod
    def compute_group_bounding_rect(cls, annotations: List[BaseAnnotation]) -> Optional[QRectF]:
        """注釈群全体の外接矩形を計算する"""
        rects = []
        for ann in annotations:
            rect = cls.compute_annotation_bounding_rect(ann)
            if rect is not None:
                rects.append(rect)
        return _merge_rects(rects)

    @staticmethod
    def translate_annotation(ann: BaseAnnotation, delta: QPointF) -> None:
        """注釈の全座標点（テキストの引出線先端を含む）を指定量だけ平行移動する"""
        if delta.isNull():
            ann.points = [_to_qpointf(p) for p in getattr(ann, "points", [])]
            return
        ann.points = [_to_qpointf(p) + delta for p in getattr(ann, "points", [])]

    @staticmethod
    def clamp_delta_to_rect(
        group_rect: Optional[QRectF],
        delta: QPointF,
        bounds_rect: Optional[QRectF],
    ) -> QPointF:
        """移動後の外接矩形がページ境界内に収まるよう移動量を補正する"""
        if (
            group_rect is None
            or not group_rect.isValid()
            or bounds_rect is None
            or bounds_rect.isEmpty()
        ):
            return QPointF(delta.x(), delta.y())

        moved = group_rect.translated(delta)
        adj_dx = 0.0
        adj_dy = 0.0

        if moved.width() <= bounds_rect.width():
            if moved.left() < bounds_rect.left():
                adj_dx = bounds_rect.left() - moved.left()
            elif moved.right() > bounds_rect.right():
                adj_dx = bounds_rect.right() - moved.right()
        else:
            adj_dx = bounds_rect.left() - moved.left()

        if moved.height() <= bounds_rect.height():
            if moved.top() < bounds_rect.top():
                adj_dy = bounds_rect.top() - moved.top()
            elif moved.bottom() > bounds_rect.bottom():
                adj_dy = bounds_rect.bottom() - moved.bottom()
        else:
            adj_dy = bounds_rect.top() - moved.top()

        return QPointF(delta.x() + adj_dx, delta.y() + adj_dy)

    @classmethod
    def build_pasted_annotations(
        cls,
        ann_dicts: List[Dict[str, Any]],
        target_page: int,
        delta: QPointF,
        model: DrawingModel,
        measurement_service: MeasurementService,
        is_target_calibrated: bool,
        target_scale_factor: float,
    ) -> List[BaseAnnotation]:
        """クリップボード辞書リストから貼付用の新規注釈オブジェクト群を生成する"""
        clones: List[BaseAnnotation] = []
        for raw_dict in ann_dicts:
            ann = Annotation.from_dict(copy.deepcopy(raw_dict))
            ann.id = str(uuid.uuid4())
            ann.page_num = int(target_page)
            ann.label_offset = list(getattr(ann, "label_offset", None) or [0.0, 0.0])
            cls.translate_annotation(ann, delta)

            if ann.type in MEASURABLE_TYPES and getattr(ann, "is_calculated", False):
                if is_target_calibrated and target_scale_factor > 0:
                    measurement_service.calculate_annotation_values(
                        ann, target_scale_factor, model
                    )
                else:
                    ann.is_calculated = False
                    ann.real_value = 0.0
                    ann.text = ""

            clones.append(ann)
        return clones
