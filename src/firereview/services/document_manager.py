import atexit
import os
import shutil
import tempfile
from datetime import datetime
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

from firereview.models import DrawingModel
from firereview.services.pdf_exporter import export_pdf_document
from firereview.services.pdf_handler import PDFHandler
from firereview.services.project_store import (
    PROJECT_FILE_EXTENSION,
    load_project as load_project_file,
    save_project as save_project_file,
)

_MANAGED_TEMP_DIRS: set[str] = set()


def _cleanup_managed_temp_dirs() -> None:
    for temp_dir in list(_MANAGED_TEMP_DIRS):
        _MANAGED_TEMP_DIRS.discard(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)


atexit.register(_cleanup_managed_temp_dirs)


class DocumentManager(QObject):
    """プロジェクトファイル・PDFドキュメントのライフサイクルおよび変更状態（ダーティフラグ）を管理するサービスクラス"""

    dirty_changed = Signal(bool)
    document_changed = Signal()
    project_saved = Signal()

    def __init__(self, pdf_handler: Optional[PDFHandler] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.pdf_handler = pdf_handler or PDFHandler()
        self.model = DrawingModel()
        self.current_project_path: str = ""
        self.is_dirty: bool = False
        self._temp_dir: Optional[str] = None
        self._pending_temp_dir: Optional[str] = None

    @property
    def temp_dir(self) -> Optional[str]:
        return self._temp_dir

    @staticmethod
    def _remove_temp_dir(path: Optional[str]) -> None:
        if not path:
            return
        _MANAGED_TEMP_DIRS.discard(path)
        shutil.rmtree(path, ignore_errors=True)

    @staticmethod
    def _is_path_inside_dir(file_path: str, directory: Optional[str]) -> bool:
        if not file_path or not directory:
            return False
        norm_file = os.path.normcase(os.path.realpath(os.path.abspath(file_path)))
        norm_dir = os.path.normcase(os.path.realpath(os.path.abspath(directory)))
        try:
            return os.path.commonpath([norm_file, norm_dir]) == norm_dir
        except ValueError:
            return False

    def _cleanup_active_temp_dir(self) -> None:
        temp_dir = self._temp_dir
        self._temp_dir = None
        self._remove_temp_dir(temp_dir)

    def discard_pending_temp_dir(self) -> None:
        pending_dir = self._pending_temp_dir
        self._pending_temp_dir = None
        self._remove_temp_dir(pending_dir)

    def cleanup_temp_dir(self, close_pdf: bool = True) -> None:
        """展開先一時ディレクトリとロック中PDFハンドルを解放・削除する"""
        if close_pdf and self.pdf_handler:
            self.pdf_handler.close()
        self.discard_pending_temp_dir()
        self._cleanup_active_temp_dir()

    def set_dirty(self, dirty: bool = True):
        """ダーティ状態を設定し、変更があった場合は dirty_changed シグナルを発行する"""
        if self.is_dirty != dirty:
            self.is_dirty = dirty
            self.dirty_changed.emit(self.is_dirty)

    def get_suggested_save_path(self) -> str:
        """保存ダイアログに提案する初期ファイルパスを返す"""
        if self.current_project_path:
            return self.current_project_path
        if self.model.pdf_path:
            base, _ = os.path.splitext(self.model.pdf_path)
            return base + PROJECT_FILE_EXTENSION
        return ""

    def get_active_document_name(self) -> str:
        """タイトルバー等に表示するアクティブなプロジェクトまたはPDFファイル名を返す"""
        if self.current_project_path:
            return os.path.basename(self.current_project_path)
        if self.model.pdf_path:
            return os.path.basename(self.model.pdf_path)
        return ""

    def get_navigator_project_name(self) -> tuple[str, str]:
        """ナビゲーター上部に表示するプロジェクト名（拡張子なし）とツールチップ用フルファイル名を返す"""
        if self.current_project_path:
            base = os.path.basename(self.current_project_path)
            return (os.path.splitext(base)[0], base)
        if self.model.pdf_path:
            base = os.path.basename(self.model.pdf_path)
            return (os.path.splitext(base)[0], base)
        return ("ファイル未読込", "")

    def get_navigator_updated_at_text(self) -> str:
        """ナビゲーター上部に表示する最終更新日時ラベル文字列を返す"""
        if not self.current_project_path and not self.model.pdf_path:
            return "更新: -"
        if not self.current_project_path:
            return "更新: 未保存"

        raw_updated_at = getattr(self.model, "updated_at", "")
        if isinstance(raw_updated_at, str) and raw_updated_at.strip():
            try:
                dt = datetime.fromisoformat(raw_updated_at.strip())
                if dt.tzinfo is not None:
                    dt = dt.astimezone()
                return f"更新: {dt.strftime('%Y/%m/%d %H:%M')}"
            except ValueError:
                pass

        try:
            mtime = os.path.getmtime(self.current_project_path)
            dt = datetime.fromtimestamp(mtime)
        except (OSError, ValueError, OverflowError):
            return "更新: -"
        return f"更新: {dt.strftime('%Y/%m/%d %H:%M')}"

    def open_pdf(self, file_path: str) -> bool:
        """新規PDF図面を開き、描画モデルを初期化する"""
        if self.pdf_handler.open_file(file_path):
            self._cleanup_active_temp_dir()
            self.model = DrawingModel()
            self.model.pdf_path = file_path
            self.model.source_pdf_name = os.path.basename(file_path)
            self.current_project_path = ""
            self.set_dirty(False)
            self.document_changed.emit()
            return True
        return False

    def swap_pdf(self, file_path: str) -> bool:
        """既存のアノテーションを維持したまま背景PDFのみを差し替える"""
        if self.pdf_handler.open_file(file_path):
            self._cleanup_active_temp_dir()
            self.model.pdf_path = file_path
            self.model.source_pdf_name = os.path.basename(file_path)
            self.set_dirty(True)
            self.document_changed.emit()
            return True
        return False

    def save_project(self, file_path: str) -> None:
        """現在のモデルと背景PDFを .frpdf パッケージファイルとして保存する"""
        save_project_file(self.model, file_path)
        self.current_project_path = file_path
        self.set_dirty(False)
        self.project_saved.emit()

    def load_project(self, file_path: str) -> DrawingModel:
        """.frpdf パッケージファイルを一時ディレクトリへ展開して読み込み、DrawingModelを復元する"""
        self.discard_pending_temp_dir()
        temp_dir = tempfile.mkdtemp(prefix="firereview_")
        _MANAGED_TEMP_DIRS.add(temp_dir)
        try:
            loaded_model = load_project_file(file_path, extract_dir=temp_dir)
        except Exception:
            self._remove_temp_dir(temp_dir)
            raise

        if loaded_model.pdf_path and os.path.exists(loaded_model.pdf_path):
            self._pending_temp_dir = temp_dir
        else:
            self._remove_temp_dir(temp_dir)
        return loaded_model

    def apply_loaded_project(
        self, loaded_model: DrawingModel, file_path: str, dirty: bool = False
    ) -> None:
        """読み込んだモデルを適用し、プロジェクトパスと一時ディレクトリ管理状態を更新する"""
        old_temp_dir = self._temp_dir
        pending_temp_dir = self._pending_temp_dir
        self._pending_temp_dir = None

        if pending_temp_dir and self._is_path_inside_dir(loaded_model.pdf_path, pending_temp_dir):
            self._temp_dir = pending_temp_dir
        else:
            self._remove_temp_dir(pending_temp_dir)
            self._temp_dir = None

        if old_temp_dir and old_temp_dir != self._temp_dir:
            self._remove_temp_dir(old_temp_dir)

        self.model = loaded_model
        self.current_project_path = file_path
        self.set_dirty(dirty)
        self.document_changed.emit()

    def is_same_as_current_pdf(self, file_path: str) -> bool:
        """指定されたパスが現在開いている元PDFと同一ファイルかを判定する"""
        if not self.model.pdf_path or not file_path:
            return False
        abs_target = os.path.abspath(file_path)
        abs_source = os.path.abspath(self.model.pdf_path)
        if os.path.exists(abs_target) and os.path.exists(abs_source):
            try:
                return os.path.samefile(abs_source, abs_target)
            except OSError:
                pass
        return os.path.normcase(os.path.realpath(abs_source)) == os.path.normcase(os.path.realpath(abs_target))

    def export_pdf(
        self,
        output_path: str,
        page_indices: Optional[List[int]] = None,
        apply_bg_opacity: bool = True,
    ) -> None:
        """現在の注釈を元PDFに合成してエクスポートする"""
        is_same = self.is_same_as_current_pdf(output_path)

        def before_replace():
            if is_same and self.pdf_handler:
                self.pdf_handler.close()

        def after_replace():
            if is_same and self.pdf_handler:
                self.pdf_handler.open_file(output_path)

        export_pdf_document(
            self.model,
            output_path,
            page_indices=page_indices,
            apply_bg_opacity=apply_bg_opacity,
            before_replace=before_replace,
            after_replace=after_replace,
        )
