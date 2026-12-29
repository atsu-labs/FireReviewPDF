import atexit
import json
import os
import shutil
import tempfile
import zipfile
import zlib
from datetime import datetime
from typing import Optional

from ..models import DrawingModel

PROJECT_FILE_EXTENSION = ".frpdf"
PROJECT_FILE_FILTER = "FireReviewPDF Project (*.frpdf)"
PROJECT_JSON_ENTRY = "project.json"
BACKGROUND_PDF_ENTRY = "background.pdf"
PROJECT_FORMAT_VERSION = 1

_AUTO_TEMP_DIRS: set[str] = set()


def _cleanup_auto_temp_dirs() -> None:
    for temp_dir in list(_AUTO_TEMP_DIRS):
        _AUTO_TEMP_DIRS.discard(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)


atexit.register(_cleanup_auto_temp_dirs)


def save_project(model: DrawingModel, file_path: str) -> None:
    pdf_path = getattr(model, "pdf_path", "") or ""
    if not pdf_path or not os.path.isfile(pdf_path):
        raise OSError("背景PDFが開かれていないか、元PDFファイルが見つからないためプロジェクトを保存できません。")

    payload = model.to_dict()
    source_name = getattr(model, "source_pdf_name", "") or ""
    if not source_name:
        basename = os.path.basename(pdf_path)
        if basename != BACKGROUND_PDF_ENTRY:
            source_name = basename
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    payload["format_version"] = PROJECT_FORMAT_VERSION
    payload["pdf_path"] = ""
    payload["pdf_filename"] = source_name
    payload["updated_at"] = now_iso

    json_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

    abs_target = os.path.abspath(file_path)
    target_dir = os.path.dirname(abs_target) or "."
    tmp_path = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=target_dir,
            prefix=".firereview_project_",
            suffix=".tmp.frpdf",
        )
        os.close(tmp_fd)

        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json_bytes)
            zf.write(pdf_path, arcname=BACKGROUND_PDF_ENTRY)

        os.replace(tmp_path, abs_target)
        tmp_path = None
        model.updated_at = now_iso
    except Exception as e:
        raise OSError(f"プロジェクトファイルの書き込みに失敗しました: {e}") from e
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def load_project(file_path: str, extract_dir: Optional[str] = None) -> DrawingModel:
    try:
        zf = zipfile.ZipFile(file_path, "r")
    except OSError as e:
        raise OSError(f"プロジェクトファイルの読み込みに失敗しました: {e}") from e
    except zipfile.BadZipFile as e:
        raise ValueError(f"プロジェクトファイルの形式が不正です（.frpdf 形式ではありません）: {e}") from e

    with zf:
        names = set(zf.namelist())
        if PROJECT_JSON_ENTRY not in names:
            raise ValueError(f"プロジェクトファイル内に {PROJECT_JSON_ENTRY} が見つかりません。")

        try:
            raw_bytes = zf.read(PROJECT_JSON_ENTRY)
            data = json.loads(raw_bytes.decode("utf-8"))
        except (
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            RuntimeError,
            NotImplementedError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            ValueError,
        ) as e:
            raise ValueError(f"プロジェクトファイルのJSON解析に失敗しました: {e}") from e

        if not isinstance(data, dict):
            raise ValueError("プロジェクトデータの復元に失敗しました: ルート要素がオブジェクトではありません。")

        raw_format_version = data.get("format_version")
        if raw_format_version is not None:
            if isinstance(raw_format_version, bool) or not isinstance(raw_format_version, int) or raw_format_version < 1:
                raise ValueError(f"プロジェクトのフォーマットバージョンが不正です: {raw_format_version!r}")

        try:
            model = DrawingModel.from_dict(data)
        except Exception as e:
            raise ValueError(f"プロジェクトデータの復元に失敗しました: {e}") from e

        # パッケージ内の絶対パスには依存せず、元ファイル名のみ参考情報として保持
        model.pdf_path = ""
        raw_pdf_filename = data.get("pdf_filename", "")
        model.source_pdf_name = raw_pdf_filename if isinstance(raw_pdf_filename, str) else ""

        if BACKGROUND_PDF_ENTRY in names:
            created_auto_dir = False
            if extract_dir is None:
                target_dir = tempfile.mkdtemp(prefix="firereview_")
                _AUTO_TEMP_DIRS.add(target_dir)
                created_auto_dir = True
            else:
                target_dir = extract_dir
                os.makedirs(target_dir, exist_ok=True)

            extracted_pdf_path = os.path.join(target_dir, BACKGROUND_PDF_ENTRY)

            def _cleanup_failed_extraction() -> None:
                if os.path.exists(extracted_pdf_path):
                    try:
                        os.remove(extracted_pdf_path)
                    except OSError:
                        pass
                if created_auto_dir:
                    _AUTO_TEMP_DIRS.discard(target_dir)
                    shutil.rmtree(target_dir, ignore_errors=True)

            try:
                with zf.open(BACKGROUND_PDF_ENTRY, "r") as src, open(extracted_pdf_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                model.pdf_path = extracted_pdf_path
            except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError):
                _cleanup_failed_extraction()
                model.pdf_path = ""
            except OSError:
                _cleanup_failed_extraction()
                raise

    return model
