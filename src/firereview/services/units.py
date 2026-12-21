"""PDF実ポイント(pt)と150 DPIキャンバス座標(px)間の単位変換定数・ヘルパー。"""

CANVAS_DPI: float = 150.0
PDF_PT_PER_INCH: float = 72.0
PT_TO_CANVAS_PX: float = CANVAS_DPI / PDF_PT_PER_INCH
CANVAS_PX_TO_PT: float = PDF_PT_PER_INCH / CANVAS_DPI


def pt_to_canvas_px(pt: float, dpi: float = CANVAS_DPI) -> float:
    """PDF実ポイント(pt)を指定DPIのキャンバス座標(px)へ変換する。"""
    return float(pt) * (dpi / PDF_PT_PER_INCH)


def font_pt_to_pixel_size(font_size_pt: float, dpi: float = CANVAS_DPI) -> int:
    """フォントサイズ(pt)をキャンバス用 QFont.setPixelSize の整数px値へ変換する。"""
    return max(1, round(pt_to_canvas_px(font_size_pt, dpi=dpi)))


MARKER_LINE_WIDTH_SCALE: float = 3.0
MARKER_MIN_SIZE_PT: float = 10.0 * CANVAS_PX_TO_PT
MARKER_CIRCLE_STROKE_PT: float = 0.5
MARKER_CROSS_STROKE_PT: float = 1.0


def compute_marker_size_pt(line_width_pt: float) -> float:
    """線幅(pt)から端点・中心マーカーの基準サイズ(pt)を返す（画面・PDF共通）。"""
    return max(float(line_width_pt) * MARKER_LINE_WIDTH_SCALE, MARKER_MIN_SIZE_PT)
