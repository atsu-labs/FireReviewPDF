import pytest
from firereview.models import (
    DrawingModel,
    Annotation,
    make_marker_name_key,
    resolve_marker_name,
)


class TestMarkerLegendNameHelpers:
    def test_make_marker_name_key_with_style(self):
        assert make_marker_name_key("check", "#FF1744") == "check:#ff1744"
        assert make_marker_name_key("square", "#ff1744") == "square:#ff1744"

    def test_make_marker_name_key_without_style(self):
        assert make_marker_name_key(None, "#FF1744") == "#ff1744"
        assert make_marker_name_key("", "#ff1744") == "#ff1744"

    def test_check_rename_does_not_affect_same_color_square(self):
        color_names = {"check:#ff1744": "確認済"}
        assert resolve_marker_name(color_names, "check", "#ff1744") == "確認済"
        assert resolve_marker_name(color_names, "square", "#ff1744") == "赤"

    def test_square_rename_does_not_affect_same_color_check(self):
        color_names = {"square:#2979ff": "消火栓"}
        assert resolve_marker_name(color_names, "square", "#2979ff") == "消火栓"
        assert resolve_marker_name(color_names, "check", "#2979ff") == "青"

    def test_legacy_color_only_key_fallback_and_override(self):
        color_names = {"#ff1744": "旧名前"}
        assert resolve_marker_name(color_names, "check", "#ff1744") == "旧名前"
        assert resolve_marker_name(color_names, "square", "#ff1744") == "旧名前"

        color_names["check:#ff1744"] = "新チェック名"
        assert resolve_marker_name(color_names, "check", "#ff1744") == "新チェック名"
        assert resolve_marker_name(color_names, "square", "#ff1744") == "旧名前"

    def test_unknown_color_falls_back_to_uppercase_hex(self):
        assert resolve_marker_name({}, "check", "#12ab34") == "#12AB34"


class TestMarkerLegendNameModelSerialization:
    def test_style_specific_keys_round_trip(self):
        model = DrawingModel()
        model.page_color_names = {
            0: {
                "check:#ff1744": "確認済",
                "square:#ff1744": "要確認",
            }
        }
        data = model.to_dict()
        restored = DrawingModel.from_dict(data)
        assert restored.page_color_names == {
            0: {
                "check:#ff1744": "確認済",
                "square:#ff1744": "要確認",
            }
        }
