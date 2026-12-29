from datetime import datetime
import json
import os
import re
import shutil
import zipfile

import fitz
import pytest
from PySide6.QtWidgets import QMessageBox

from firereview.main_window import MainWindow
from firereview.models import DrawingModel
from firereview.services import project_store
from firereview.services.document_manager import DocumentManager
from firereview.services.project_store import (
    BACKGROUND_PDF_ENTRY,
    PROJECT_JSON_ENTRY,
    save_project,
)


def _create_minimal_pdf(path: str) -> str:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 40), "Issue 139 Test")
    doc.save(path)
    doc.close()
    return path


def _create_frpdf_with_custom_updated_at(pdf_path: str, frpdf_path: str, updated_at=..., include_key=True):
    """project.json の updated_at を任意の状態にした .frpdf を作成する"""
    model = DrawingModel()
    model.pdf_path = pdf_path
    payload = model.to_dict()
    payload["format_version"] = 1
    payload["pdf_path"] = ""
    payload["pdf_filename"] = os.path.basename(pdf_path)
    if include_key:
        payload["updated_at"] = updated_at
    else:
        payload.pop("updated_at", None)

    with zipfile.ZipFile(frpdf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(PROJECT_JSON_ENTRY, json.dumps(payload, ensure_ascii=False))
        zf.write(pdf_path, arcname=BACKGROUND_PDF_ENTRY)


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
    """テスト中のモーダルダイアログ表示によるハングを防止する"""
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    yield win
    win.set_dirty(False)
    win.document_manager.cleanup_temp_dir()


class TestUpdatedAtPersistence:
    def test_model_updated_at_roundtrip_and_non_string_fallback(self):
        model = DrawingModel()
        assert model.updated_at == ""

        model.updated_at = "2026-05-01T09:30:00+09:00"
        data = model.to_dict()
        assert data["updated_at"] == "2026-05-01T09:30:00+09:00"

        restored = DrawingModel.from_dict(data)
        assert restored.updated_at == "2026-05-01T09:30:00+09:00"

        # 文字列以外は空文字にフォールバックすること
        invalid = DrawingModel.from_dict({"updated_at": 123456})
        assert invalid.updated_at == ""

    def test_save_project_failure_does_not_overwrite_model_updated_at(self, tmp_path, monkeypatch):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path
        model.updated_at = "2025-01-01T00:00:00+09:00"

        def fail_replace(src, dst):
            raise OSError("replace failed")

        monkeypatch.setattr(project_store.os, "replace", fail_replace)

        with pytest.raises(OSError, match="書き込みに失敗"):
            save_project(model, str(tmp_path / "fail.frpdf"))

        assert model.updated_at == "2025-01-01T00:00:00+09:00"

    def test_document_manager_updated_at_parses_z_and_handles_oserror(self, tmp_path):
        dm = DocumentManager()
        assert dm.get_navigator_project_name() == ("ファイル未読込", "")
        assert dm.get_navigator_updated_at_text() == "更新: -"

        dm.current_project_path = str(tmp_path / "missing.frpdf")
        dm.model.updated_at = "2026-03-10T01:23:45Z"
        expected_local = datetime.fromisoformat("2026-03-10T01:23:45Z").astimezone()
        assert dm.get_navigator_updated_at_text() == f"更新: {expected_local.strftime('%Y/%m/%d %H:%M')}"

        # 欠損ファイルで mtime フォールバックも失敗する場合は「更新: -」
        dm.model.updated_at = ""
        assert dm.get_navigator_updated_at_text() == "更新: -"


class TestNavigatorProjectInfo:
    def test_initial_unloaded_state(self, window):
        assert window.navigator.proj_name_label.fullText() == "ファイル未読込"
        assert window.navigator.proj_name_label.text() == "ファイル未読込"
        assert window.navigator.proj_name_label.toolTip() == ""
        assert window.navigator.proj_date_label.text() == "更新: -"

    def test_open_pdf_and_swap_pdf_update_navigator(self, window, tmp_path):
        pdf1 = _create_minimal_pdf(str(tmp_path / "floor_plan_1F.pdf"))
        pdf2 = _create_minimal_pdf(str(tmp_path / "floor_plan_2F.pdf"))

        assert window.open_pdf_path(pdf1) is True
        assert window.navigator.proj_name_label.fullText() == "floor_plan_1F"
        assert window.navigator.proj_name_label.toolTip() == "floor_plan_1F.pdf"
        assert window.navigator.proj_date_label.text() == "更新: 未保存"

        # 背景PDF差し替えでもナビゲーター表示が追従すること
        assert window.document_manager.swap_pdf(pdf2) is True
        assert window.navigator.proj_name_label.fullText() == "floor_plan_2F"
        assert window.navigator.proj_name_label.toolTip() == "floor_plan_2F.pdf"
        assert window.navigator.proj_date_label.text() == "更新: 未保存"

    def test_save_project_records_updated_at_and_updates_on_clean_overwrite(self, window, tmp_path, monkeypatch):
        pdf_path = _create_minimal_pdf(str(tmp_path / "source.pdf"))
        frpdf_path = str(tmp_path / "review_proj.frpdf")

        assert window.open_pdf_path(pdf_path) is True
        window.current_project_path = frpdf_path
        window.set_dirty(True)

        class _FakeDateTime(datetime):
            current = datetime.fromisoformat("2026-06-15T10:20:30+09:00")

            @classmethod
            def now(cls, tz=None):
                return cls.current if tz is None else cls.current.astimezone(tz)

        monkeypatch.setattr(project_store, "datetime", _FakeDateTime)

        assert window.save_project() is True
        expected_first = _FakeDateTime.current.astimezone().strftime("%Y/%m/%d %H:%M")

        assert window.is_dirty is False
        assert window.navigator.proj_name_label.fullText() == "review_proj"
        assert window.navigator.proj_name_label.toolTip() == "review_proj.frpdf"
        assert window.navigator.proj_date_label.text() == f"更新: {expected_first}"
        assert re.fullmatch(r"更新: \d{4}/\d{2}/\d{2} \d{2}:\d{2}", window.navigator.proj_date_label.text())

        with zipfile.ZipFile(frpdf_path, "r") as zf:
            payload = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
        assert payload["updated_at"] == _FakeDateTime.current.astimezone().isoformat(timespec="seconds")

        # clean 状態（is_dirty=False）からの上書き保存でも project_saved 経由で更新日時が反映されること
        _FakeDateTime.current = datetime.fromisoformat("2026-06-15T18:45:00+09:00")
        assert window.is_dirty is False
        assert window.save_project() is True
        expected_second = _FakeDateTime.current.astimezone().strftime("%Y/%m/%d %H:%M")
        assert window.navigator.proj_date_label.text() == f"更新: {expected_second}"

    def test_load_project_uses_project_json_updated_at_over_mtime(self, window, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        orig_frpdf = str(tmp_path / "orig.frpdf")
        copied_frpdf = str(tmp_path / "copied_review.frpdf")

        recorded_iso = "2024-02-03T14:25:59+09:00"
        _create_frpdf_with_custom_updated_at(pdf_path, orig_frpdf, updated_at=recorded_iso)
        shutil.copy2(orig_frpdf, copied_frpdf)

        # mtime を別日時へ変更しても project.json の updated_at が優先表示されること
        fake_mtime = datetime(2020, 1, 2, 3, 4).timestamp()
        os.utime(copied_frpdf, (fake_mtime, fake_mtime))

        assert window.load_project_path(copied_frpdf) is True
        expected_dt = datetime.fromisoformat(recorded_iso).astimezone()
        assert window.navigator.proj_name_label.fullText() == "copied_review"
        assert window.navigator.proj_name_label.toolTip() == "copied_review.frpdf"
        assert window.navigator.proj_date_label.text() == f"更新: {expected_dt.strftime('%Y/%m/%d %H:%M')}"

    @pytest.mark.parametrize(
        "include_key,value",
        [
            (False, None),
            (True, ""),
            (True, "not-a-valid-date"),
            (True, 99999),
        ],
    )
    def test_load_legacy_or_invalid_updated_at_falls_back_to_mtime(
        self, window, tmp_path, include_key, value
    ):
        pdf_path = _create_minimal_pdf(str(tmp_path / "bg.pdf"))
        frpdf_path = str(tmp_path / "legacy_project.frpdf")
        _create_frpdf_with_custom_updated_at(
            pdf_path, frpdf_path, updated_at=value, include_key=include_key
        )

        target_dt = datetime(2023, 11, 12, 8, 15)
        ts = target_dt.timestamp()
        os.utime(frpdf_path, (ts, ts))

        assert window.load_project_path(frpdf_path) is True
        assert window.navigator.proj_name_label.fullText() == "legacy_project"
        assert window.navigator.proj_date_label.text() == f"更新: {target_dt.strftime('%Y/%m/%d %H:%M')}"

    def test_long_filename_is_elided_without_expanding_navigator_width(self, window, qtbot, tmp_path):
        long_stem = "非常に長い建築設備消防点検図面プロジェクトファイル名_" * 2 + "最終版"
        pdf_path = _create_minimal_pdf(str(tmp_path / f"{long_stem}.pdf"))

        window.show()
        qtbot.waitExposed(window)

        assert window.open_pdf_path(pdf_path) is True
        qtbot.wait(50)

        label = window.navigator.proj_name_label
        assert window.navigator.width() == 220
        assert label.fullText() == long_stem
        assert label.toolTip() == f"{long_stem}.pdf"
        assert label.text() != long_stem
        assert ("…" in label.text()) or ("..." in label.text())
        assert label.width() <= window.navigator.width()

    def test_dirty_flag_does_not_append_asterisk_to_navigator_name(self, window, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "dirty_check.pdf"))
        assert window.open_pdf_path(pdf_path) is True

        window.set_dirty(True)
        assert window.windowTitle().endswith(" *")
        assert window.navigator.proj_name_label.fullText() == "dirty_check"
        assert not window.navigator.proj_name_label.text().endswith("*")
        assert not window.navigator.proj_name_label.fullText().endswith("*")
