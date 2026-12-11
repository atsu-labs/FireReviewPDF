import json
import os
import zipfile

import fitz
import pytest
from PySide6.QtCore import QPointF

from firereview.models import Annotation, DrawingModel
from firereview.services import project_store
from firereview.services.project_store import (
    _AUTO_TEMP_DIRS,
    BACKGROUND_PDF_ENTRY,
    PROJECT_JSON_ENTRY,
    load_project,
    save_project,
)


def _create_minimal_pdf(path: str) -> str:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 40), "FireReviewPDF Test")
    doc.save(path)
    doc.close()
    return path


class TestProjectStore:
    def test_save_and_load_roundtrip_and_zip_contents(self, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "sample.pdf"))
        with open(pdf_path, "rb") as f:
            expected_pdf_bytes = f.read()

        model = DrawingModel()
        model.scale_factor = 2.5
        model.is_calibrated = True
        model.unit = "mm"
        model.pdf_path = pdf_path
        model.bg_opacity = 0.75
        model.bg_grayscale = True
        model.page_calibrations = {0: 2.5, 1: 5.0}
        model.page_color_names = {0: {"#ff0000": "消火栓", "#00ff00": "避難誘導灯"}}

        ann_line = Annotation("polyline")
        ann_line.points = [QPointF(10, 20), QPointF(30, 40), QPointF(50, 60)]
        ann_line.color = "#ff0000"
        ann_line.line_width = 3
        ann_line.start_marker = "circle"
        ann_line.end_marker = "arrow"

        ann_circle = Annotation("circle")
        ann_circle.points = [QPointF(100, 100)]
        ann_circle.radius_px = 50.0
        ann_circle.center_marker = "cross"

        model.annotations = [ann_line, ann_circle]

        file_path = str(tmp_path / "test_project.frpdf")
        save_project(model, file_path)
        assert os.path.exists(file_path)

        # ZIP パッケージ構成（ZIP_DEFLATED / パス非依存メタデータ / 背景PDFバイナリ）を検証
        with zipfile.ZipFile(file_path, "r") as zf:
            assert set(zf.namelist()) == {PROJECT_JSON_ENTRY, BACKGROUND_PDF_ENTRY}
            assert zf.getinfo(PROJECT_JSON_ENTRY).compress_type == zipfile.ZIP_DEFLATED
            assert zf.getinfo(BACKGROUND_PDF_ENTRY).compress_type == zipfile.ZIP_DEFLATED
            raw_data = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
            assert raw_data["pdf_path"] == ""
            assert raw_data["pdf_filename"] == "sample.pdf"
            assert raw_data["page_color_names"]["0"]["#ff0000"] == "消火栓"
            assert zf.read(BACKGROUND_PDF_ENTRY) == expected_pdf_bytes

        # 元の背景PDFを削除しても .frpdf 単体で復元できることを確認
        os.remove(pdf_path)

        extract_dir = str(tmp_path / "extracted")
        loaded = load_project(file_path, extract_dir=extract_dir)
        assert loaded.pdf_path == os.path.join(extract_dir, BACKGROUND_PDF_ENTRY)
        assert os.path.exists(loaded.pdf_path)
        assert loaded.source_pdf_name == "sample.pdf"
        assert loaded.scale_factor == 2.5
        assert loaded.is_calibrated is True
        assert loaded.unit == "mm"
        assert loaded.bg_opacity == pytest.approx(0.75)
        assert loaded.bg_grayscale is True
        assert loaded.page_calibrations == {0: 2.5, 1: 5.0}
        assert loaded.page_color_names == {0: {"#ff0000": "消火栓", "#00ff00": "避難誘導灯"}}
        assert len(loaded.annotations) == 2

        l_line = loaded.annotations[0]
        assert l_line.type == "polyline"
        assert len(l_line.points) == 3
        assert l_line.points[0] == QPointF(10, 20)
        assert l_line.start_marker == "circle"
        assert l_line.end_marker == "arrow"

        l_circle = loaded.annotations[1]
        assert l_circle.type == "circle"
        assert l_circle.radius_px == 50.0
        assert l_circle.center_marker == "cross"

    def test_resave_loaded_project_preserves_original_filename(self, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "floor_plan.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path

        first_path = str(tmp_path / "first.frpdf")
        save_project(model, first_path)

        extract_dir = str(tmp_path / "extracted")
        loaded = load_project(first_path, extract_dir=extract_dir)
        assert os.path.basename(loaded.pdf_path) == BACKGROUND_PDF_ENTRY
        assert loaded.source_pdf_name == "floor_plan.pdf"

        second_path = str(tmp_path / "second.frpdf")
        save_project(loaded, second_path)

        with zipfile.ZipFile(second_path, "r") as zf:
            raw_data = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
            assert raw_data["pdf_path"] == ""
            assert raw_data["pdf_filename"] == "floor_plan.pdf"

    def test_save_fails_without_background_pdf(self, tmp_path):
        out_empty = str(tmp_path / "empty_bg.frpdf")
        with pytest.raises(OSError) as exc_info:
            save_project(DrawingModel(), out_empty)
        assert "背景PDFが開かれていない" in str(exc_info.value)
        assert not os.path.exists(out_empty)

        model = DrawingModel()
        model.pdf_path = str(tmp_path / "missing.pdf")
        out_missing = str(tmp_path / "missing_bg.frpdf")
        with pytest.raises(OSError) as exc_info2:
            save_project(model, out_missing)
        assert "元PDFファイルが見つからない" in str(exc_info2.value)
        assert not os.path.exists(out_missing)

    def test_load_non_existent_file(self, tmp_path):
        non_existent = str(tmp_path / "does_not_exist.frpdf")
        with pytest.raises(OSError) as exc_info:
            load_project(non_existent)
        assert "プロジェクトファイルの読み込みに失敗しました" in str(exc_info.value)

    def test_load_legacy_json_or_non_zip_is_rejected(self, tmp_path):
        legacy_json = tmp_path / "legacy.json"
        legacy_json.write_text(json.dumps({"scale_factor": 1.0}), encoding="utf-8")
        with pytest.raises(ValueError) as exc_info:
            load_project(str(legacy_json))
        assert ".frpdf 形式ではありません" in str(exc_info.value)

    def test_load_missing_project_json_entry(self, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        pkg_path = str(tmp_path / "no_json.frpdf")
        with zipfile.ZipFile(pkg_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(pdf_path, arcname=BACKGROUND_PDF_ENTRY)

        with pytest.raises(ValueError) as exc_info:
            load_project(pkg_path)
        assert PROJECT_JSON_ENTRY in str(exc_info.value)

    def test_load_broken_json_in_package(self, tmp_path):
        broken_pkg = str(tmp_path / "broken_json.frpdf")
        with zipfile.ZipFile(broken_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, "{ unclosed json content ...")

        with pytest.raises(ValueError) as exc_info:
            load_project(broken_pkg)
        assert "プロジェクトファイルのJSON解析に失敗しました" in str(exc_info.value)

    def test_load_invalid_model_structure(self, tmp_path):
        invalid_pkg = str(tmp_path / "invalid_struct.frpdf")
        with zipfile.ZipFile(invalid_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                PROJECT_JSON_ENTRY,
                json.dumps({"annotations": "invalid_not_list"}),
            )

        with pytest.raises(ValueError) as exc_info:
            load_project(invalid_pkg)
        assert "プロジェクトデータの復元に失敗しました" in str(exc_info.value)

    def test_load_without_background_pdf_entry_returns_empty_pdf_path(self, tmp_path):
        model = DrawingModel()
        model.scale_factor = 3.0
        ann = Annotation("marker")
        ann.points = [QPointF(20, 30)]
        model.annotations.append(ann)

        pkg_path = str(tmp_path / "no_bg.frpdf")
        with zipfile.ZipFile(pkg_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(model.to_dict()))

        loaded = load_project(pkg_path, extract_dir=str(tmp_path / "ext"))
        assert loaded.pdf_path == ""
        assert loaded.scale_factor == 3.0
        assert len(loaded.annotations) == 1

    def test_save_to_invalid_directory(self, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path

        dummy_file = tmp_path / "dummy_file.txt"
        dummy_file.write_text("not a directory", encoding="utf-8")
        invalid_path = str(dummy_file / "project.frpdf")
        with pytest.raises(OSError) as exc_info:
            save_project(model, invalid_path)
        assert "プロジェクトファイルの書き込みに失敗しました" in str(exc_info.value)

    def test_load_non_string_pdf_filename_falls_back_to_empty_string(self, tmp_path):
        model = DrawingModel()
        payload = model.to_dict()
        payload["pdf_filename"] = 12345

        pkg_path = str(tmp_path / "non_str_filename.frpdf")
        with zipfile.ZipFile(pkg_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(payload))

        loaded = load_project(pkg_path, extract_dir=str(tmp_path / "ext"))
        assert loaded.source_pdf_name == ""

        # DrawingModel.from_dict 単体でも文字列以外は空文字にフォールバックすること
        direct_model = DrawingModel.from_dict({"pdf_filename": ["invalid"]})
        assert direct_model.source_pdf_name == ""

    def test_load_unsupported_compression_not_implemented_handling(self, tmp_path, monkeypatch):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path
        ann = Annotation("marker")
        ann.points = [QPointF(10, 10)]
        model.annotations.append(ann)

        pkg_path = str(tmp_path / "pkg.frpdf")
        save_project(model, pkg_path)

        # 1) project.json 読み込み時の NotImplementedError は ValueError として扱う
        with monkeypatch.context() as mp:
            def raise_not_impl_read(self, name, pwd=None):
                raise NotImplementedError("unsupported compression")

            mp.setattr(zipfile.ZipFile, "read", raise_not_impl_read)
            with pytest.raises(ValueError) as exc_info:
                load_project(pkg_path, extract_dir=str(tmp_path / "ext1"))
            assert "JSON解析に失敗しました" in str(exc_info.value)

        # 2) background.pdf 抽出時の NotImplementedError は pdf_path="" で復旧経路へ渡す
        orig_open = zipfile.ZipFile.open
        with monkeypatch.context() as mp:
            def raise_not_impl_open(self, name, mode="r", pwd=None, *, force_zip64=False):
                if name == BACKGROUND_PDF_ENTRY:
                    raise NotImplementedError("unsupported compression")
                return orig_open(self, name, mode=mode, pwd=pwd, force_zip64=force_zip64)

            mp.setattr(zipfile.ZipFile, "open", raise_not_impl_open)
            loaded = load_project(pkg_path, extract_dir=str(tmp_path / "ext2"))
            assert loaded.pdf_path == ""
            assert len(loaded.annotations) == 1

    def test_load_background_extraction_oserror_cleans_auto_temp_dir(self, tmp_path, monkeypatch):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path
        pkg_path = str(tmp_path / "pkg.frpdf")
        save_project(model, pkg_path)

        created_dirs = []
        orig_mkdtemp = project_store.tempfile.mkdtemp

        def tracked_mkdtemp(*args, **kwargs):
            d = orig_mkdtemp(*args, **kwargs)
            created_dirs.append(d)
            return d

        def fail_copyfileobj(src, dst, *args, **kwargs):
            raise OSError("disk full")

        before_auto_dirs = set(_AUTO_TEMP_DIRS)
        monkeypatch.setattr(project_store.tempfile, "mkdtemp", tracked_mkdtemp)
        monkeypatch.setattr(project_store.shutil, "copyfileobj", fail_copyfileobj)

        with pytest.raises(OSError, match="disk full"):
            load_project(pkg_path)

        assert len(created_dirs) == 1
        assert not os.path.exists(created_dirs[0])
        assert set(_AUTO_TEMP_DIRS) == before_auto_dirs
