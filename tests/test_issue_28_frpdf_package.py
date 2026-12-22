import json
import os
import zipfile

import fitz
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QFileDialog, QMessageBox

from firereview.main_window import MainWindow
from firereview.models import Annotation, DrawingModel
from firereview.services.project_store import (
    BACKGROUND_PDF_ENTRY,
    PROJECT_FILE_EXTENSION,
    PROJECT_FILE_FILTER,
    PROJECT_JSON_ENTRY,
)


def _create_sample_pdf(path: str, label: str = "Floor Plan") -> str:
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    page.insert_text((40, 40), label)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture(autouse=True)
def prevent_modal_dialogs(monkeypatch):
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


class TestFrpdfPackageWorkflow:
    def test_save_and_load_frpdf_without_original_pdf_and_export(
        self, qtbot, tmp_path, monkeypatch
    ):
        """元PDFを削除した後も .frpdf 単体で読み込み・編集・PDF書き出しできること"""
        pdf_path = _create_sample_pdf(str(tmp_path / "original_floor.pdf"), "Original Plan")
        frpdf_path = str(tmp_path / "review_package")  # 拡張子省略で自動補完も検証

        win1 = MainWindow()
        qtbot.addWidget(win1)
        assert win1.document_manager.open_pdf(pdf_path) is True
        win1.update_page_view()

        ann = win1._add_to_model("polyline", [QPointF(20, 20), QPointF(120, 20)])
        assert len(win1.model.annotations) == 1

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (frpdf_path, PROJECT_FILE_FILTER),
        )
        assert win1.save_project_as() is True
        expected_frpdf = frpdf_path + PROJECT_FILE_EXTENSION
        assert win1.current_project_path == expected_frpdf
        assert os.path.exists(expected_frpdf)
        win1.set_dirty(False)
        win1.document_manager.cleanup_temp_dir()

        # 元PDFを完全削除
        os.remove(pdf_path)

        win2 = MainWindow()
        qtbot.addWidget(win2)
        captured_filters = []

        def fake_open_project(*args, **kwargs):
            captured_filters.append(args[3] if len(args) > 3 else "")
            return (expected_frpdf, PROJECT_FILE_FILTER)

        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_open_project)
        win2.load_project()

        assert captured_filters == [PROJECT_FILE_FILTER]
        assert win2.current_project_path == expected_frpdf
        assert win2.is_dirty is False
        assert win2.pdf_handler.get_page_count() == 1
        assert win2.document_manager.temp_dir is not None
        assert os.path.isdir(win2.document_manager.temp_dir)
        assert win2.model.pdf_path == os.path.join(
            win2.document_manager.temp_dir, BACKGROUND_PDF_ENTRY
        )
        assert win2.model.source_pdf_name == "original_floor.pdf"
        assert len(win2.model.annotations) == 1
        assert win2.model.annotations[0].id == ann.id

        # 展開PDFからの再保存で元ファイル名が維持され、PDFパスは相対・空のままになること
        win2.set_dirty(True)
        assert win2.save_project() is True
        assert win2.is_dirty is False
        with zipfile.ZipFile(expected_frpdf, "r") as zf:
            payload = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
            assert payload["pdf_path"] == ""
            assert payload["pdf_filename"] == "original_floor.pdf"

        # 一時ファイル経由でも新規PDF書き出しが成功すること
        export_path = str(tmp_path / "exported_output.pdf")
        assert win2.document_manager.is_same_as_current_pdf(export_path) is False
        win2.document_manager.export_pdf(export_path)
        assert os.path.exists(export_path)
        out_doc = fitz.open(export_path)
        assert len(out_doc) == 1
        out_doc.close()

        win2.document_manager.cleanup_temp_dir()

    def test_recovery_when_background_pdf_missing_marks_dirty_and_saves(
        self, window, tmp_path, monkeypatch
    ):
        """ZIP内に background.pdf が欠損している場合、代替PDFで復旧し is_dirty=True となること"""
        model = DrawingModel()
        model.scale_factor = 1.8
        ann = Annotation("marker")
        ann.points = [QPointF(50, 50)]
        model.annotations.append(ann)

        broken_pkg = str(tmp_path / "missing_bg.frpdf")
        with zipfile.ZipFile(broken_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(model.to_dict()))

        alt_pdf = _create_sample_pdf(str(tmp_path / "replacement.pdf"), "Replacement")
        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *args, **kwargs: (warnings.append(args[2] if len(args) > 2 else ""), QMessageBox.Ok)[1],
        )

        dialogs = iter(
            [
                (broken_pkg, PROJECT_FILE_FILTER),
                (alt_pdf, "PDF Files (*.pdf)"),
            ]
        )
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: next(dialogs))

        window.load_project()

        assert any("背景PDFが見つかりません" in w for w in warnings)
        assert window.current_project_path == broken_pkg
        assert window.model.pdf_path == alt_pdf
        assert window.model.source_pdf_name == "replacement.pdf"
        assert window.document_manager.temp_dir is None
        assert len(window.model.annotations) == 1
        assert window.is_dirty is True

        # 復旧後に上書き保存すると修正済みの .frpdf が作成されること
        assert window.save_project() is True
        assert window.is_dirty is False
        with zipfile.ZipFile(broken_pkg, "r") as zf:
            assert BACKGROUND_PDF_ENTRY in zf.namelist()
            payload = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
            assert payload["pdf_filename"] == "replacement.pdf"

    def test_recovery_when_background_pdf_corrupted_marks_dirty_and_cleans_temp(
        self, window, tmp_path, monkeypatch
    ):
        """ZIP内の background.pdf が破損している場合、警告後に代替PDFで復旧し、一時領域を破棄すること"""
        model = DrawingModel()
        ann = Annotation("marker")
        ann.points = [QPointF(30, 40)]
        model.annotations.append(ann)

        corrupt_pkg = str(tmp_path / "corrupt_bg.frpdf")
        with zipfile.ZipFile(corrupt_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(model.to_dict()))
            zf.writestr(BACKGROUND_PDF_ENTRY, b"not a valid pdf byte stream")

        alt_pdf = _create_sample_pdf(str(tmp_path / "recovered.pdf"), "Recovered")
        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *args, **kwargs: (warnings.append(args[2] if len(args) > 2 else ""), QMessageBox.Ok)[1],
        )

        dialogs = iter(
            [
                (corrupt_pkg, PROJECT_FILE_FILTER),
                (alt_pdf, "PDF Files (*.pdf)"),
            ]
        )
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: next(dialogs))

        window.load_project()

        assert any("開けませんでした" in w for w in warnings)
        assert window.model.pdf_path == alt_pdf
        assert window.document_manager.temp_dir is None
        assert window.document_manager._pending_temp_dir is None
        assert window.is_dirty is True
        assert len(window.model.annotations) == 1

    def test_cancel_recovery_preserves_existing_project_and_cleans_pending_temp(
        self, window, tmp_path, monkeypatch
    ):
        """復旧ダイアログをキャンセルした場合、既存プロジェクト・既存一時ディレクトリを維持し、失敗側の一時ディレクトリを破棄すること"""
        valid_pdf = _create_sample_pdf(str(tmp_path / "active.pdf"), "Active")
        assert window.document_manager.open_pdf(valid_pdf) is True
        window._add_to_model("marker", [QPointF(15, 15)])
        valid_pkg = str(tmp_path / "active.frpdf")
        assert window.document_manager.save_project(valid_pkg) is None

        # .frpdf として一旦読み込むことで active temp_dir を確立する
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (valid_pkg, PROJECT_FILE_FILTER),
        )
        window.load_project()
        active_temp_dir = window.document_manager.temp_dir
        assert active_temp_dir and os.path.isdir(active_temp_dir)

        corrupt_pkg = str(tmp_path / "corrupt_next.frpdf")
        with zipfile.ZipFile(corrupt_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(DrawingModel().to_dict()))
            zf.writestr(BACKGROUND_PDF_ENTRY, b"corrupt data")

        dialogs = iter(
            [
                (corrupt_pkg, PROJECT_FILE_FILTER),
                ("", ""),  # 代替PDF選択をキャンセル
            ]
        )
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: next(dialogs))
        window.load_project()

        assert window.current_project_path == valid_pkg
        assert window.document_manager.temp_dir == active_temp_dir
        assert os.path.isdir(active_temp_dir)
        assert window.document_manager._pending_temp_dir is None
        assert len(window.model.annotations) == 1
        assert window.pdf_handler.get_page_count() == 1

    def test_load_legacy_json_is_rejected(self, window, tmp_path, monkeypatch):
        """旧 .json 単体ファイルを指定した場合はエラーダイアログで拒否されること"""
        legacy_json = tmp_path / "legacy.json"
        legacy_json.write_text(json.dumps({"scale_factor": 1.0}), encoding="utf-8")

        criticals = []
        monkeypatch.setattr(
            QMessageBox,
            "critical",
            lambda *args, **kwargs: (criticals.append(args[2] if len(args) > 2 else ""), QMessageBox.Ok)[1],
        )
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(legacy_json), PROJECT_FILE_FILTER),
        )

        window.load_project()
        assert len(criticals) == 1
        assert ".frpdf 形式ではありません" in criticals[0]
        assert window.current_project_path == ""

    def test_close_event_saves_before_cleaning_temp_dir(self, window, tmp_path, monkeypatch):
        """未保存変更ありで閉じる際に「保存」を選んだ場合、一時領域のbackground.pdfで保存した後にクリーンアップされること"""
        pdf_path = _create_sample_pdf(str(tmp_path / "doc.pdf"), "Close Save Test")
        assert window.document_manager.open_pdf(pdf_path) is True
        pkg_path = str(tmp_path / "close_save.frpdf")
        window.document_manager.save_project(pkg_path)

        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (pkg_path, PROJECT_FILE_FILTER),
        )
        window.load_project()
        temp_dir = window.document_manager.temp_dir
        assert temp_dir and os.path.isdir(temp_dir)

        window._add_to_model("marker", [QPointF(25, 25)])
        assert window.is_dirty is True

        # 最初は終了キャンセル -> 一時ディレクトリは保持される
        monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Cancel)
        cancel_ev = QCloseEvent()
        window.closeEvent(cancel_ev)
        assert cancel_ev.isAccepted() is False
        assert os.path.isdir(temp_dir)

        # 保存して終了 -> 保存成功後に一時ディレクトリが削除される
        monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Save)
        accept_ev = QCloseEvent()
        window.closeEvent(accept_ev)
        assert accept_ev.isAccepted() is True
        assert not os.path.exists(temp_dir)
        assert window.document_manager.temp_dir is None

        # 保存された .frpdf に終了前追加のアノテーションと背景PDFが含まれていること
        with zipfile.ZipFile(pkg_path, "r") as zf:
            payload = json.loads(zf.read(PROJECT_JSON_ENTRY).decode("utf-8"))
            assert len(payload["annotations"]) == 1
            assert BACKGROUND_PDF_ENTRY in zf.namelist()

    def test_window_title_updates_on_project_switch_recovery_and_save_as(
        self, window, tmp_path, monkeypatch
    ):
        """クリーン切替・Discard後復旧・クリーン状態からの別名保存でもタイトルが更新されること"""
        pdf_a = _create_sample_pdf(str(tmp_path / "a.pdf"), "A")
        pdf_b = _create_sample_pdf(str(tmp_path / "b.pdf"), "B")
        pdf_alt = _create_sample_pdf(str(tmp_path / "alt.pdf"), "ALT")

        assert window.document_manager.open_pdf(pdf_a) is True
        pkg_a = str(tmp_path / "A.frpdf")
        window.document_manager.save_project(pkg_a)

        assert window.document_manager.open_pdf(pdf_b) is True
        pkg_b = str(tmp_path / "B.frpdf")
        window.document_manager.save_project(pkg_b)

        pkg_c = str(tmp_path / "C.frpdf")
        with zipfile.ZipFile(pkg_c, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(DrawingModel().to_dict()))
            zf.writestr(BACKGROUND_PDF_ENTRY, b"corrupted")

        from firereview import __version__

        base_title = f"FireReviewPDF v{__version__}"

        # 1) クリーンな A.frpdf を読み込み -> クリーンな B.frpdf へ切替
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *args, **kwargs: (pkg_a, PROJECT_FILE_FILTER)
        )
        window.load_project()
        assert window.windowTitle() == f"{base_title} - A.frpdf"

        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *args, **kwargs: (pkg_b, PROJECT_FILE_FILTER)
        )
        window.load_project()
        assert window.windowTitle() == f"{base_title} - B.frpdf"

        # 2) is_dirty=True の状態から Discard を選んで破損 C.frpdf を代替PDFで復旧
        window.set_dirty(True)
        assert window.windowTitle() == f"{base_title} - B.frpdf *"
        monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
        dialogs = iter(
            [
                (pkg_c, PROJECT_FILE_FILTER),
                (pdf_alt, "PDF Files (*.pdf)"),
            ]
        )
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: next(dialogs))
        window.load_project()
        assert window.is_dirty is True
        assert window.windowTitle() == f"{base_title} - C.frpdf *"

        # 3) クリーン状態にしてから save_project_as() で別名保存
        assert window.save_project() is True
        assert window.windowTitle() == f"{base_title} - C.frpdf"
        renamed_pkg = str(tmp_path / "renamed.frpdf")
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (renamed_pkg, PROJECT_FILE_FILTER),
        )
        assert window.save_project_as() is True
        assert window.windowTitle() == f"{base_title} - renamed.frpdf"

    def test_save_project_as_auto_extension_confirms_overwrite_when_existing(
        self, window, tmp_path, monkeypatch
    ):
        """拡張子自動補完後に既存ファイルと衝突した場合、上書き確認で No なら中断し Yes なら上書きすること"""
        pdf_path = _create_sample_pdf(str(tmp_path / "plan.pdf"), "Plan")
        assert window.document_manager.open_pdf(pdf_path) is True

        existing_path = tmp_path / "plan.v1.frpdf"
        existing_path.write_bytes(b"ORIGINAL_SENTINEL")
        no_ext_choice = str(tmp_path / "plan.v1")

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (no_ext_choice, PROJECT_FILE_FILTER),
        )

        # No を選んだ場合は既存ファイルを保護して False
        questions = []
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: (questions.append(args[2] if len(args) > 2 else ""), QMessageBox.No)[1],
        )
        assert window.save_project_as() is False
        assert len(questions) == 1
        assert existing_path.read_bytes() == b"ORIGINAL_SENTINEL"

        # Yes を選んだ場合は上書きして True
        monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes)
        assert window.save_project_as() is True
        assert window.current_project_path == str(existing_path)
        assert zipfile.is_zipfile(existing_path)

    def test_pdf_handler_open_file_closes_new_doc_on_post_open_exception(self, tmp_path, monkeypatch):
        """PDFHandler.open_file() で fitz.open() 後の例外発生時に new_doc が確実にクローズされること"""
        from firereview.services.pdf_handler import PDFHandler

        existing_pdf = _create_sample_pdf(str(tmp_path / "existing.pdf"), "Existing")
        handler = PDFHandler()
        assert handler.open_file(existing_pdf) is True
        original_doc = handler.doc

        class BrokenDoc:
            def __init__(self):
                self.closed = False

            def __len__(self):
                raise RuntimeError("corrupted page tree")

            def close(self):
                self.closed = True

        broken_doc = BrokenDoc()
        monkeypatch.setattr("firereview.services.pdf_handler.fitz.open", lambda path: broken_doc)

        assert handler.open_file(str(tmp_path / "broken.pdf")) is False
        assert broken_doc.closed is True
        assert handler.doc is original_doc
        handler.close()
