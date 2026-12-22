import ast
import os
import struct
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from firereview import app as app_module

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "src" / "firereview" / "ui" / "assets"
EXPECTED_ICON_SIZES = {16, 24, 32, 48, 64, 128, 256}


def _read_ico_sizes(ico_path: Path) -> set[tuple[int, int]]:
    """ICO ファイルのヘッダから格納されている解像度一覧を取得する（外部依存なし）"""
    data = ico_path.read_bytes()
    reserved, img_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert img_type == 1  # ICON
    sizes: set[tuple[int, int]] = set()
    for i in range(count):
        width, height = struct.unpack_from("<BB", data, 6 + i * 16)
        sizes.add((256 if width == 0 else width, 256 if height == 0 else height))
    return sizes


class TestIssue117Icons:
    def test_icon_assets_exist_and_contain_required_sizes(self):
        for stem in ("app_icon", "frpdf_icon"):
            svg_path = ASSETS_DIR / f"{stem}.svg"
            ico_path = ASSETS_DIR / f"{stem}.ico"
            assert svg_path.is_file(), f"Missing {svg_path}"
            assert ico_path.is_file(), f"Missing {ico_path}"

            sizes = _read_ico_sizes(ico_path)
            assert sizes == {(s, s) for s in EXPECTED_ICON_SIZES}, (
                f"{ico_path.name} sizes mismatch: {sorted(sizes)}"
            )

    def test_get_app_icon_path_normal_and_frozen(self, tmp_path):
        normal_path = Path(app_module.get_app_icon_path())
        assert normal_path.name == "app_icon.ico"
        assert normal_path.is_file()

        with patch.object(app_module.sys, "frozen", True, create=True), patch.object(
            app_module.sys, "_MEIPASS", str(tmp_path), create=True
        ):
            frozen_path = app_module.get_app_icon_path()
        expected = os.path.join(
            str(tmp_path), "firereview", "ui", "assets", "app_icon.ico"
        )
        assert frozen_path == expected

    def test_load_app_icon_returns_valid_qicon(self):
        _ = QApplication.instance() or QApplication([])
        icon = app_module.load_app_icon()
        assert not icon.isNull()
        assert icon.availableSizes()

    def test_spec_embeds_app_and_frpdf_icons_in_order(self):
        spec_text = (REPO_ROOT / "FireReviewPDF.spec").read_text(encoding="utf-8")
        tree = ast.parse(spec_text)
        icon_value = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "EXE":
                for kw in node.keywords:
                    if kw.arg == "icon":
                        icon_value = ast.literal_eval(kw.value)
        assert icon_value == [
            "src/firereview/ui/assets/app_icon.ico",
            "src/firereview/ui/assets/frpdf_icon.ico",
        ]
