import fitz
from PySide6.QtGui import QColor
from firereview.models import DEFAULT_TEXT_COLOR
from .base import BasePdfRenderer, PdfRenderContext
from .fonts import get_font_object


class TextPdfRenderer(BasePdfRenderer):
    """テキスト・引出線注釈のPDFレンダラー"""

    def render(self, ctx: PdfRenderContext, ann) -> None:
        if not ann.points:
            return

        raw_text = ann.text or ""
        has_visible_text = bool(raw_text.strip())
        has_border = getattr(ann, "has_border", False)
        has_leader = getattr(ann, "has_leader", False)

        # 可視テキストも枠線・引出線もない場合は描画・フォント登録を行わない
        if not has_visible_text and not has_border and not has_leader:
            return

        pos = ctx.to_pdf_pt(ann.points[0])
        fontsize = float(ann.font_size)
        lines = raw_text.split('\n')

        if has_visible_text:
            page_font = ctx.page_font
            dy = ctx.get_baseline_shift(ann.font_size, page_font=page_font)
            font_obj = get_font_object(page_font)
        else:
            # 枠線・引出線のみ描画する場合はページへのフォント埋め込みを行わずに寸法だけ算出する
            metric_font = ctx._page_font or "bizudgothic"
            font_obj = get_font_object(metric_font)

        line_spacing_ratio = (
            (font_obj.ascender - font_obj.descender)
            if hasattr(font_obj, "ascender") and hasattr(font_obj, "descender") and (font_obj.ascender - font_obj.descender) > 0
            else 1.0
        )
        line_height = fontsize * line_spacing_ratio

        if has_visible_text:
            for i, line in enumerate(lines):
                if not line.strip():
                    continue
                dy_pt = fitz.Point(0, dy + i * line_height) * ctx.rot_matrix
                ctx.page.insert_text(
                    pos + dy_pt,
                    line,
                    color=ctx.color,
                    fontsize=fontsize,
                    fontname=page_font,
                    fill_opacity=ctx.stroke_opacity,
                    rotate=ctx.page_rotation,
                )

        if has_border or has_leader:
            b_color_value = QColor(getattr(ann, "border_color", DEFAULT_TEXT_COLOR))
            b_color = (
                b_color_value.red() / 255.0,
                b_color_value.green() / 255.0,
                b_color_value.blue() / 255.0,
            )
            b_width = float(getattr(ann, "border_width", 1.0))

            num_lines = max(1, len(lines))
            text_w = max(font_obj.text_length(line, fontsize=fontsize) for line in lines) if lines else 0
            text_h = line_height * (num_lines - 1) + fontsize
            margin = 4 * ctx.dpi_factor

            c0 = pos + fitz.Point(-margin, -margin) * ctx.rot_matrix
            c1 = pos + fitz.Point(text_w + margin, -margin) * ctx.rot_matrix
            c2 = pos + fitz.Point(text_w + margin, text_h + margin) * ctx.rot_matrix
            c3 = pos + fitz.Point(-margin, text_h + margin) * ctx.rot_matrix

            if has_border:
                ctx.page.draw_polyline(
                    [c0, c1, c2, c3, c0],
                    color=b_color,
                    width=b_width,
                    stroke_opacity=ctx.stroke_opacity,
                )

            if has_leader and len(ann.points) >= 2:
                p2 = ctx.to_pdf_pt(ann.points[1])
                corners = [c0, c1, c2, c3]
                best_pt = corners[0]
                min_dist = float('inf')
                for pt in corners:
                    dx = pt.x - p2.x
                    dy = pt.y - p2.y
                    dist = dx * dx + dy * dy
                    if dist < min_dist:
                        min_dist = dist
                        best_pt = pt

                ctx.page.draw_line(
                    best_pt,
                    p2,
                    color=b_color,
                    width=b_width,
                    stroke_opacity=ctx.stroke_opacity,
                )
