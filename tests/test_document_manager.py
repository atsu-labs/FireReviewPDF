import os

import fitz
import pytest
from PySide6.QtCore import QPointF

from firereview.models import Annotation, DrawingModel
from firereview.services.document_manager import DocumentManager
from firereview.services.pdf_handler import PDFHandler


def _create_minimal_pdf(path: str) -> str:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 40), "DocumentManager Test")
    doc.save(path)
    doc.close()
    return path


class TestDocumentManager:
    def test_initial_state(self):
        dm = DocumentManager()
        assert dm.is_dirty is False
        assert dm.current_project_path == ""
        assert dm.temp_dir is None
        assert isinstance(dm.model, DrawingModel)
        assert dm.get_suggested_save_path() == ""
        assert dm.get_active_document_name() == ""

    def test_dirty_changed_signal(self, qtbot):
        dm = DocumentManager()
        with qtbot.waitSignal(dm.dirty_changed, timeout=1000) as blocker:
            dm.set_dirty(True)
        assert blocker.args == [True]
        assert dm.is_dirty is True

        with qtbot.assertNotEmitted(dm.dirty_changed):
            dm.set_dirty(True)

        with qtbot.waitSignal(dm.dirty_changed, timeout=1000) as blocker:
            dm.set_dirty(False)
        assert blocker.args == [False]
        assert dm.is_dirty is False

    def test_get_suggested_save_path(self):
        dm = DocumentManager()
        dm.current_project_path = os.path.join("path", "to", "project.frpdf")
        dm.model.pdf_path = os.path.join("path", "to", "drawing.pdf")
        assert dm.get_suggested_save_path() == os.path.join("path", "to", "project.frpdf")

        # プロジェクトパス未指定時はPDFパスの拡張子を .frpdf にしたもの
        dm.current_project_path = ""
        assert dm.get_suggested_save_path() == os.path.join("path", "to", "drawing.frpdf")

    def test_get_active_document_name(self):
        dm = DocumentManager()
        dm.model.pdf_path = "/path/to/floorplan.pdf"
        assert dm.get_active_document_name() == "floorplan.pdf"

        dm.current_project_path = "/path/to/review.frpdf"
        assert dm.get_active_document_name() == "review.frpdf"

    def test_save_load_export_and_cleanup_temp_dir(self, tmp_path):
        pdf_path = _create_minimal_pdf(str(tmp_path / "plan.pdf"))
        dm = DocumentManager(PDFHandler())
        assert dm.open_pdf(pdf_path) is True
        dm.model.scale_factor = 2.5
        line = Annotation("line")
        line.points = [QPointF(20, 20), QPointF(120, 120)]
        dm.model.annotations.append(line)
        dm.set_dirty(True)

        save_path = str(tmp_path / "test_project.frpdf")
        dm.save_project(save_path)

        assert os.path.exists(save_path)
        assert dm.is_dirty is False
        assert dm.current_project_path == save_path
        dm.cleanup_temp_dir()

        # 元PDFを削除しても .frpdf から復元・PDF書き出しできること
        os.remove(pdf_path)

        dm2 = DocumentManager(PDFHandler())
        loaded = dm2.load_project(save_path)
        assert loaded.scale_factor == 2.5
        assert loaded.source_pdf_name == "plan.pdf"
        assert len(loaded.annotations) == 1
        assert os.path.exists(loaded.pdf_path)
        assert dm2.pdf_handler.open_file(loaded.pdf_path) is True

        dm2.apply_loaded_project(loaded, save_path)
        temp_dir = dm2.temp_dir
        assert temp_dir is not None
        assert os.path.isdir(temp_dir)
        assert dm2.current_project_path == save_path
        assert dm2.is_dirty is False
        assert dm2.model.scale_factor == 2.5
        assert dm2.pdf_handler.get_page_count() == 1

        exported_pdf = str(tmp_path / "exported_from_frpdf.pdf")
        assert dm2.is_same_as_current_pdf(exported_pdf) is False
        dm2.export_pdf(exported_pdf)
        assert os.path.exists(exported_pdf)

        dm2.cleanup_temp_dir()
        assert dm2.temp_dir is None
        assert not os.path.exists(temp_dir)
        assert dm2.pdf_handler.doc is None

    def test_temp_dir_cleaned_on_switch_swap_open_and_discard(self, tmp_path):
        pdf1 = _create_minimal_pdf(str(tmp_path / "p1.pdf"))
        pdf2 = _create_minimal_pdf(str(tmp_path / "p2.pdf"))
        pdf3 = _create_minimal_pdf(str(tmp_path / "p3.pdf"))

        dm_builder = DocumentManager(PDFHandler())
        dm_builder.open_pdf(pdf1)
        frpdf1 = str(tmp_path / "proj1.frpdf")
        dm_builder.save_project(frpdf1)

        dm_builder.open_pdf(pdf2)
        frpdf2 = str(tmp_path / "proj2.frpdf")
        dm_builder.save_project(frpdf2)
        dm_builder.cleanup_temp_dir()

        dm = DocumentManager(PDFHandler())
        loaded1 = dm.load_project(frpdf1)
        assert dm.pdf_handler.open_file(loaded1.pdf_path) is True
        dm.apply_loaded_project(loaded1, frpdf1)
        dir1 = dm.temp_dir
        assert dir1 and os.path.isdir(dir1)

        # 未適用で読み込みを破棄した場合、現在の作業プロジェクトと dir1 は維持される
        _ = dm.load_project(frpdf2)
        pending_dir = dm._pending_temp_dir
        assert pending_dir and os.path.isdir(pending_dir)
        dm.discard_pending_temp_dir()
        assert not os.path.exists(pending_dir)
        assert os.path.isdir(dir1)

        # 別プロジェクトへ切り替えると古い dir1 が削除される
        loaded2 = dm.load_project(frpdf2)
        assert dm.pdf_handler.open_file(loaded2.pdf_path) is True
        dm.apply_loaded_project(loaded2, frpdf2)
        dir2 = dm.temp_dir
        assert dir2 and dir2 != dir1
        assert os.path.isdir(dir2)
        assert not os.path.exists(dir1)

        # 背景PDF差し替えで一時ディレクトリが削除される
        assert dm.swap_pdf(pdf3) is True
        assert dm.temp_dir is None
        assert not os.path.exists(dir2)

        # 再度プロジェクトを開いた後、新規PDFを開くと一時ディレクトリが削除される
        loaded1_again = dm.load_project(frpdf1)
        assert dm.pdf_handler.open_file(loaded1_again.pdf_path) is True
        dm.apply_loaded_project(loaded1_again, frpdf1)
        dir3 = dm.temp_dir
        assert dir3 and os.path.isdir(dir3)

        assert dm.open_pdf(pdf3) is True
        assert dm.temp_dir is None
        assert not os.path.exists(dir3)
        dm.cleanup_temp_dir()
