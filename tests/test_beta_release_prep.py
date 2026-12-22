import json
import logging
import os
import sys
import zipfile

import fitz
import pytest

from firereview import __version__
from firereview.app import install_excepthook, setup_logging
from firereview.models import DrawingModel
from firereview.services.project_store import (
    BACKGROUND_PDF_ENTRY,
    PROJECT_FORMAT_VERSION,
    PROJECT_JSON_ENTRY,
    load_project,
    save_project,
)
from firereview.ui.components.main_menubar import MainMenuBar
from firereview.ui.dialogs.about_dialog import AboutDialog, load_bundled_doc_text


def _create_sample_pdf(path: str) -> None:
    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    page.insert_text((20, 40), "Beta Test PDF")
    doc.save(path)
    doc.close()


class TestBetaReleasePrep:
    def test_version_is_defined(self):
        assert isinstance(__version__, str)
        assert __version__ != ""

    def test_project_store_saves_format_version(self, tmp_path):
        pdf_path = str(tmp_path / "sample.pdf")
        frpdf_path = str(tmp_path / "sample.frpdf")
        _create_sample_pdf(pdf_path)

        model = DrawingModel()
        model.pdf_path = pdf_path
        save_project(model, frpdf_path)

        with zipfile.ZipFile(frpdf_path, "r") as zf:
            data = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))

        assert data["format_version"] == PROJECT_FORMAT_VERSION

    def test_project_store_loads_legacy_without_format_version(self, tmp_path):
        pdf_path = str(tmp_path / "legacy.pdf")
        frpdf_path = str(tmp_path / "legacy.frpdf")
        _create_sample_pdf(pdf_path)

        model = DrawingModel()
        model.pdf_path = pdf_path
        payload = model.to_dict()
        payload.pop("format_version", None)
        with zipfile.ZipFile(frpdf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(payload).encode("utf-8"))
            zf.write(pdf_path, arcname=BACKGROUND_PDF_ENTRY)

        loaded = load_project(frpdf_path, extract_dir=str(tmp_path / "extracted"))
        assert os.path.isfile(loaded.pdf_path)

    @pytest.mark.parametrize("bad_version", [0, -1, "1", True])
    def test_project_store_rejects_invalid_format_version(self, tmp_path, bad_version):
        frpdf_path = str(tmp_path / "invalid_version.frpdf")
        payload = DrawingModel().to_dict()
        payload["format_version"] = bad_version
        with zipfile.ZipFile(frpdf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(payload).encode("utf-8"))

        with pytest.raises(ValueError, match="フォーマットバージョン"):
            load_project(frpdf_path)

    def test_setup_logging_creates_log_file(self, tmp_path):
        log_path = str(tmp_path / "logs" / "firereview.log")
        logger = setup_logging(log_path)
        logger.info("beta logging smoke test")
        for handler in list(logger.handlers):
            handler.flush()
            if getattr(handler, "baseFilename", None) == os.path.abspath(log_path):
                handler.close()
                logger.removeHandler(handler)

        assert os.path.isfile(log_path)
        with open(log_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "beta logging smoke test" in content

    def test_install_excepthook_logs_exception(self, tmp_path, monkeypatch):
        log_path = str(tmp_path / "crash.log")
        logger = logging.getLogger("firereview_test_excepthook")
        logger.setLevel(logging.INFO)
        handler = logging.FileHandler(log_path, encoding="utf-8")
        logger.addHandler(handler)
        monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
        monkeypatch.setattr(sys, "__excepthook__", lambda *args: None)

        install_excepthook(logger=logger, log_path=log_path)
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            exc_type, exc_val, exc_tb = sys.exc_info()
            sys.excepthook(exc_type, exc_val, exc_tb)

        handler.flush()
        handler.close()
        logger.removeHandler(handler)

        with open(log_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "Unhandled exception occurred" in content
        assert "RuntimeError: boom" in content

    def test_bundled_license_docs_are_readable(self):
        license_text = load_bundled_doc_text("LICENSE")
        notices_text = load_bundled_doc_text("THIRD_PARTY_NOTICES.md")
        assert "GNU AFFERO GENERAL PUBLIC LICENSE" in license_text
        assert "PyMuPDF" in notices_text
        assert "PySide6" in notices_text
        assert "QtAwesome" in notices_text

    def test_menubar_has_help_and_about_action(self, qtbot):
        menubar = MainMenuBar()
        qtbot.addWidget(menubar)
        assert menubar.help_menu.title() == "ヘルプ"
        assert menubar.about_action.text() == "バージョン情報..."

    def test_about_dialog_initializes(self, qtbot):
        dialog = AboutDialog()
        qtbot.addWidget(dialog)
        assert dialog.windowTitle() == "FireReviewPDF について"
