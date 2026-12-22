import json
import os
import zipfile

import fitz
import pytest
from PySide6.QtCore import QCoreApplication, QPointF
from PySide6.QtWidgets import QFileDialog, QMessageBox

from firereview import app as app_module
from firereview.main_window import MainWindow
from firereview.models import Annotation, DrawingModel
from firereview.services.file_association import (
    DEFAULT_ICON_KEY_PATH,
    EXT_KEY_PATH,
    PROG_DESCRIPTION,
    PROG_ID,
    PROG_KEY_PATH,
    SHELL_OPEN_COMMAND_KEY_PATH,
    AssociationState,
    FileAssociationService,
    parse_command_executable,
)
from firereview.services.project_store import PROJECT_JSON_ENTRY, save_project
from firereview.ui.preferences_dialog import PreferencesDialog


def _create_sample_pdf(path: str, label: str = "Startup PDF") -> str:
    doc = fitz.open()
    page = doc.new_page(width=500, height=350)
    page.insert_text((40, 40), label)
    doc.save(path)
    doc.close()
    return path


class _FakeRegKey:
    def __init__(self, winreg_obj, path: str, writable: bool) -> None:
        self._winreg = winreg_obj
        self.path = path
        self.writable = writable
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False


class FakeWinreg:
    """Windows winreg モジュールのインメモリモック"""

    HKEY_CURRENT_USER = object()
    KEY_READ = 0x20019
    KEY_WRITE = 0x20006
    REG_SZ = 1

    def __init__(self) -> None:
        self.keys: dict[str, dict[str, str]] = {}

    def _assert_hkcu(self, root) -> None:
        if root is not self.HKEY_CURRENT_USER:
            raise OSError("Unsupported root key")

    def OpenKey(self, root, sub_key: str, reserved: int = 0, access: int = KEY_READ):
        self._assert_hkcu(root)
        if sub_key not in self.keys:
            raise FileNotFoundError(f"Key not found: {sub_key}")
        return _FakeRegKey(self, sub_key, writable=bool(access & self.KEY_WRITE))

    def CreateKeyEx(self, root, sub_key: str, reserved: int = 0, access: int = KEY_WRITE):
        self._assert_hkcu(root)
        parts = [p for p in sub_key.split("\\") if p]
        acc = ""
        for part in parts:
            acc = f"{acc}\\{part}" if acc else part
            self.keys.setdefault(acc, {})
        return _FakeRegKey(self, sub_key, writable=True)

    def CreateKey(self, root, sub_key: str):
        return self.CreateKeyEx(root, sub_key)

    def QueryValueEx(self, key: _FakeRegKey, name: str):
        values = self.keys.get(key.path)
        if values is None or name not in values:
            raise FileNotFoundError(f"Value not found: {key.path}\\{name}")
        return values[name], self.REG_SZ

    def SetValueEx(self, key: _FakeRegKey, name: str, reserved: int, reg_type: int, value: str):
        if key.path not in self.keys:
            raise FileNotFoundError(key.path)
        self.keys[key.path][name] = value

    def EnumKey(self, key: _FakeRegKey, index: int) -> str:
        prefix = key.path + "\\"
        children = sorted(
            {
                k[len(prefix) :].split("\\", 1)[0]
                for k in self.keys
                if k.startswith(prefix)
            }
        )
        if index < 0 or index >= len(children):
            raise OSError("No more subkeys")
        return children[index]

    def DeleteKey(self, root, sub_key: str) -> None:
        self._assert_hkcu(root)
        if sub_key not in self.keys:
            raise FileNotFoundError(sub_key)
        prefix = sub_key + "\\"
        if any(k.startswith(prefix) for k in self.keys):
            raise PermissionError(f"Cannot delete key with subkeys: {sub_key}")
        del self.keys[sub_key]


@pytest.fixture
def fake_winreg():
    return FakeWinreg()


@pytest.fixture
def window(qtbot, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.Ok)
    win = MainWindow()
    qtbot.addWidget(win)
    yield win
    win.set_dirty(False)
    win.document_manager.cleanup_temp_dir()


class TestParseCommandExecutable:
    def test_parses_quoted_unquoted_and_empty_commands(self):
        assert (
            parse_command_executable(r'"C:\Program Files\FireReviewPDF\FireReviewPDF.exe" "%1"')
            == r"C:\Program Files\FireReviewPDF\FireReviewPDF.exe"
        )
        assert (
            parse_command_executable(r'C:\Tools\FireReviewPDF.exe "%1"')
            == r"C:\Tools\FireReviewPDF.exe"
        )
        assert parse_command_executable("") == ""
        assert parse_command_executable("   ") == ""


class TestFileAssociationService:
    def test_register_writes_hkcu_keys_notifies_and_handles_case_insensitivity(self, fake_winreg):
        notify_calls = []
        exe_path = r"C:\Apps\FireReviewPDF\FireReviewPDF.exe"
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=exe_path,
            is_frozen=True,
            notify_callback=lambda: notify_calls.append(True),
        )

        initial = svc.get_status()
        assert initial.state == AssociationState.NOT_REGISTERED
        assert initial.can_register is True
        assert initial.can_unregister is False
        assert initial.registered_command == ""

        registered = svc.register()
        assert len(notify_calls) == 1
        assert fake_winreg.keys[EXT_KEY_PATH][""] == PROG_ID
        assert fake_winreg.keys[PROG_KEY_PATH][""] == PROG_DESCRIPTION
        assert fake_winreg.keys[DEFAULT_ICON_KEY_PATH][""] == f'"{exe_path}",1'
        assert fake_winreg.keys[SHELL_OPEN_COMMAND_KEY_PATH][""] == f'"{exe_path}" "%1"'

        assert registered.state == AssociationState.REGISTERED
        assert registered.registered_exe_path == exe_path
        assert registered.can_register is True
        assert registered.can_unregister is True

        # 大文字・小文字およびスラッシュ差異があっても同一 EXE として REGISTERED 判定されること
        svc_diff_case = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path="c:/apps/firereviewpdf/firereviewpdf.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )
        assert svc_diff_case.get_status().state == AssociationState.REGISTERED

    def test_different_path_detection_and_overwrite_update(self, fake_winreg):
        old_exe = r"D:\OldVersion\FireReviewPDF.exe"
        new_exe = r"C:\Program Files\FireReviewPDF\FireReviewPDF.exe"

        old_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=old_exe,
            is_frozen=True,
            notify_callback=lambda: None,
        )
        old_svc.register()

        new_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=new_exe,
            is_frozen=True,
            notify_callback=lambda: None,
        )
        status = new_svc.get_status()
        assert status.state == AssociationState.DIFFERENT_PATH
        assert status.registered_exe_path == old_exe
        assert status.can_register is True
        assert status.can_unregister is True

        updated = new_svc.register()
        assert updated.state == AssociationState.REGISTERED
        assert updated.registered_exe_path == new_exe
        assert fake_winreg.keys[SHELL_OPEN_COMMAND_KEY_PATH][""] == f'"{new_exe}" "%1"'

    def test_unregister_removes_keys_bottom_up_and_is_idempotent(self, fake_winreg):
        notify_calls = []
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Apps\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: notify_calls.append(True),
        )
        svc.register()
        assert EXT_KEY_PATH in fake_winreg.keys
        assert PROG_KEY_PATH in fake_winreg.keys

        after = svc.unregister()
        assert len(notify_calls) == 2
        assert after.state == AssociationState.NOT_REGISTERED
        assert after.can_unregister is False
        assert EXT_KEY_PATH not in fake_winreg.keys
        assert not any(
            k == PROG_KEY_PATH or k.startswith(PROG_KEY_PATH + "\\")
            for k in fake_winreg.keys
        )
        assert r"Software\Classes" in fake_winreg.keys

        # 二重解除しても例外を送出せず安全に完了すること
        after_second = svc.unregister()
        assert after_second.state == AssociationState.NOT_REGISTERED
        assert len(notify_calls) == 3

    def test_unregister_preserves_other_application_association(self, fake_winreg):
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Apps\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )
        svc.register()

        # 他アプリが .frpdf の所有者へ上書きした状態を再現
        with fake_winreg.CreateKeyEx(fake_winreg.HKEY_CURRENT_USER, EXT_KEY_PATH) as k:
            fake_winreg.SetValueEx(k, "", 0, fake_winreg.REG_SZ, "OtherApp.Document")
        with fake_winreg.CreateKeyEx(
            fake_winreg.HKEY_CURRENT_USER, r"Software\Classes\OtherApp.Document\shell\open\command"
        ) as k:
            fake_winreg.SetValueEx(k, "", 0, fake_winreg.REG_SZ, r'"C:\Other\app.exe" "%1"')

        status = svc.get_status()
        assert status.state == AssociationState.DIFFERENT_PATH
        assert status.registered_command == r'"C:\Other\app.exe" "%1"'
        assert status.can_unregister is True  # 自アプリ側の ProgID ツリーが残存しているため

        after = svc.unregister()
        assert PROG_KEY_PATH not in fake_winreg.keys
        assert fake_winreg.keys[EXT_KEY_PATH][""] == "OtherApp.Document"
        assert after.state == AssociationState.DIFFERENT_PATH
        assert after.can_unregister is False

    def test_non_frozen_windows_blocks_register_but_allows_status_and_unregister(self, fake_winreg):
        frozen_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Apps\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )
        frozen_svc.register()

        dev_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Python\python.exe",
            is_frozen=False,
            notify_callback=lambda: None,
        )
        status = dev_svc.get_status()
        assert status.state == AssociationState.DIFFERENT_PATH
        assert status.can_register is False
        assert status.can_unregister is True

        with pytest.raises(RuntimeError, match="EXE"):
            dev_svc.register()

        after = dev_svc.unregister()
        assert after.state == AssociationState.NOT_REGISTERED
        assert after.can_register is False
        assert after.can_unregister is False

    def test_non_windows_or_missing_winreg_reports_unsupported(self, fake_winreg):
        linux_svc = FileAssociationService(
            winreg_module=None,
            platform_name="linux",
            executable_path="/usr/bin/python3",
            is_frozen=False,
        )
        status = linux_svc.get_status()
        assert status.state == AssociationState.UNSUPPORTED
        assert status.can_register is False
        assert status.can_unregister is False
        assert linux_svc.is_supported() is False

        with pytest.raises(RuntimeError):
            linux_svc.register()
        with pytest.raises(RuntimeError):
            linux_svc.unregister()

    def test_register_normalizes_path_and_treats_whitespace_command_as_incomplete(
        self, fake_winreg
    ):
        raw_exe = r"C:/Apps/sub/../FireReviewPDF/FireReviewPDF.exe"
        normalized_exe = r"C:\Apps\FireReviewPDF\FireReviewPDF.exe"
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=raw_exe,
            is_frozen=True,
            notify_callback=lambda: None,
        )
        registered = svc.register()
        assert registered.state == AssociationState.REGISTERED
        assert fake_winreg.keys[DEFAULT_ICON_KEY_PATH][""] == f'"{normalized_exe}",1'
        assert fake_winreg.keys[SHELL_OPEN_COMMAND_KEY_PATH][""] == f'"{normalized_exe}" "%1"'

        # shell\open\command が空白のみの場合は不完全な関連付けとして検出すること
        with fake_winreg.CreateKeyEx(
            fake_winreg.HKEY_CURRENT_USER, SHELL_OPEN_COMMAND_KEY_PATH
        ) as k:
            fake_winreg.SetValueEx(k, "", 0, fake_winreg.REG_SZ, "   ")

        incomplete = svc.get_status()
        assert incomplete.state == AssociationState.DIFFERENT_PATH
        assert "不完全" in incomplete.message
        assert incomplete.can_unregister is True


class TestStartupCliArguments:
    def test_extract_startup_file_path(self, tmp_path):
        assert app_module.extract_startup_file_path([]) is None
        assert app_module.extract_startup_file_path(["FireReviewPDF.exe"]) is None
        assert app_module.extract_startup_file_path(["app", "--style=Fusion", "-minimized"]) is None

        target_frpdf = str(tmp_path / "sample.frpdf")
        assert (
            app_module.extract_startup_file_path(
                ["FireReviewPDF.exe", "-minimized", target_frpdf, "second.pdf"]
            )
            == target_frpdf
        )

        # '-' で始まっても実在ファイルであればそのままファイルパスとして扱う
        dash_file = tmp_path / "-lead.pdf"
        _create_sample_pdf(str(dash_file))
        assert (
            app_module.extract_startup_file_path(["FireReviewPDF.exe", str(dash_file)])
            == str(dash_file)
        )

    def test_open_startup_file_frpdf_and_missing_bg_recovery(self, window, tmp_path, monkeypatch):
        pdf_path = _create_sample_pdf(str(tmp_path / "bg.pdf"), "From Frpdf")
        model = DrawingModel()
        model.pdf_path = pdf_path
        ann = Annotation("marker")
        ann.points = [QPointF(20, 30)]
        model.annotations.append(ann)

        pkg_path = str(tmp_path / "startup.frpdf")
        save_project(model, pkg_path)
        os.remove(pdf_path)

        from firereview import __version__

        assert window.open_startup_file(pkg_path) is True
        assert window.current_project_path == pkg_path
        assert len(window.model.annotations) == 1
        assert window.pdf_handler.get_page_count() == 1
        assert window.windowTitle() == f"FireReviewPDF v{__version__} - startup.frpdf"

        # 背景PDF欠損の .frpdf を起動引数で開いた場合も復旧フローへ入れること
        broken_pkg = str(tmp_path / "missing_bg.frpdf")
        with zipfile.ZipFile(broken_pkg, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROJECT_JSON_ENTRY, json.dumps(model.to_dict()))
        alt_pdf = _create_sample_pdf(str(tmp_path / "alt.pdf"), "Alt")
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (alt_pdf, "PDF Files (*.pdf)"),
        )
        assert window.open_startup_file(broken_pkg) is True
        assert window.current_project_path == broken_pkg
        assert window.is_dirty is True

    def test_open_startup_file_pdf(self, window, tmp_path):
        from firereview import __version__

        pdf_path = _create_sample_pdf(str(tmp_path / "drawing.pdf"), "Direct PDF")
        assert window.open_startup_file(pdf_path) is True
        assert window.model.pdf_path == os.path.abspath(pdf_path)
        assert window.current_project_path == ""
        assert window.pdf_handler.get_page_count() == 1
        assert window.windowTitle() == f"FireReviewPDF v{__version__} - drawing.pdf"

    def test_open_startup_file_missing_or_unsupported_warns_and_keeps_empty(
        self, window, tmp_path, monkeypatch
    ):
        from firereview import __version__

        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *args, **kwargs: (warnings.append(args[1] if len(args) > 1 else ""), QMessageBox.Ok)[1],
        )

        missing_path = str(tmp_path / "missing.frpdf")
        assert window.open_startup_file(missing_path) is False
        assert warnings[-1] == "ファイルが見つかりません"
        assert window.current_project_path == ""
        assert window.model.pdf_path == ""

        txt_path = tmp_path / "notes.txt"
        txt_path.write_text("hello", encoding="utf-8")
        assert window.open_startup_file(str(txt_path)) is False
        assert warnings[-1] == "未対応のファイル形式"
        assert window.windowTitle() == f"FireReviewPDF v{__version__}"

    def test_app_main_schedules_startup_file_open(self, qapp, tmp_path, monkeypatch):
        pdf_path = _create_sample_pdf(str(tmp_path / "cli.pdf"))
        model = DrawingModel()
        model.pdf_path = pdf_path
        ann = Annotation("marker")
        ann.points = [QPointF(10, 10)]
        model.annotations.append(ann)
        pkg_path = str(tmp_path / "cli_open.frpdf")
        save_project(model, pkg_path)

        created_windows = []
        orig_mainwindow = app_module.MainWindow

        class TrackedMainWindow(orig_mainwindow):
            def __init__(self):
                super().__init__()
                created_windows.append(self)

        def fake_exec():
            QCoreApplication.processEvents()
            return 0

        monkeypatch.setattr(app_module, "MainWindow", TrackedMainWindow)
        monkeypatch.setattr(qapp, "exec", fake_exec)

        exit_code = app_module.main(["FireReviewPDF.exe", pkg_path])
        assert exit_code == 0
        assert len(created_windows) == 1
        win = created_windows[0]
        try:
            assert win.current_project_path == pkg_path
            assert len(win.model.annotations) == 1
            assert win.pdf_handler.get_page_count() == 1
        finally:
            win.document_manager.cleanup_temp_dir()
            win.close()


class TestPreferencesAssociationTab:
    def test_association_tab_register_and_unregister_without_dirtying_document(
        self, qtbot, window, fake_winreg, tmp_path, monkeypatch
    ):
        pdf_path = _create_sample_pdf(str(tmp_path / "clean.pdf"))
        assert window.document_manager.open_pdf(pdf_path) is True
        assert window.is_dirty is False

        notify_calls = []
        exe_path = r"C:\Program Files\FireReviewPDF\FireReviewPDF.exe"
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=exe_path,
            is_frozen=True,
            notify_callback=lambda: notify_calls.append(True),
        )

        dlg = PreferencesDialog(window, window.model, 0, 1, association_service=svc)
        qtbot.addWidget(dlg)
        updated_signals = []
        dlg.settings_updated.connect(lambda: updated_signals.append(True))

        assert dlg.tabs.count() == 3
        assert dlg.tabs.tabText(2) == "関連付け"
        assert "未登録" in dlg.lbl_assoc_status.text()
        assert dlg.lbl_assoc_command.text() == "なし"
        assert dlg.btn_register_assoc.isEnabled() is True
        assert dlg.btn_unregister_assoc.isEnabled() is False

        # 登録実行 -> UI更新・SHChangeNotify呼び出し・作業中モデルの汚損なし
        dlg.btn_register_assoc.click()
        assert "登録済み" in dlg.lbl_assoc_status.text()
        assert exe_path in dlg.lbl_assoc_command.text()
        assert dlg.btn_unregister_assoc.isEnabled() is True
        assert len(notify_calls) == 1
        assert updated_signals == []
        assert window.is_dirty is False

        # 解除実行
        dlg.btn_unregister_assoc.click()
        assert "未登録" in dlg.lbl_assoc_status.text()
        assert dlg.lbl_assoc_command.text() == "なし"
        assert dlg.btn_unregister_assoc.isEnabled() is False
        assert len(notify_calls) == 2

    def test_association_tab_non_frozen_and_unsupported_states(
        self, qtbot, window, fake_winreg
    ):
        dev_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Python\python.exe",
            is_frozen=False,
        )
        dlg_dev = PreferencesDialog(window, window.model, 0, 1, association_service=dev_svc)
        qtbot.addWidget(dlg_dev)
        assert dlg_dev.btn_register_assoc.isEnabled() is False
        assert "EXE" in dlg_dev.lbl_assoc_notice.text()

        linux_svc = FileAssociationService(
            winreg_module=None,
            platform_name="linux",
            executable_path="/usr/bin/python3",
            is_frozen=False,
        )
        dlg_linux = PreferencesDialog(window, window.model, 0, 1, association_service=linux_svc)
        qtbot.addWidget(dlg_linux)
        assert "非対応" in dlg_linux.lbl_assoc_status.text()
        assert dlg_linux.btn_register_assoc.isEnabled() is False
        assert dlg_linux.btn_unregister_assoc.isEnabled() is False

    def test_association_tab_different_path_and_error_dialogs(
        self, qtbot, window, fake_winreg, monkeypatch
    ):
        old_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"D:\Old\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )
        old_svc.register()

        cur_svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\New\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )
        dlg = PreferencesDialog(window, window.model, 0, 1, association_service=cur_svc)
        qtbot.addWidget(dlg)

        assert "別パス" in dlg.lbl_assoc_status.text()
        assert r"D:\Old\FireReviewPDF.exe" in dlg.lbl_assoc_command.text()
        assert dlg.btn_register_assoc.isEnabled() is True
        assert dlg.btn_unregister_assoc.isEnabled() is True

        criticals = []
        monkeypatch.setattr(
            QMessageBox,
            "critical",
            lambda *args, **kwargs: (criticals.append(args[2] if len(args) > 2 else ""), QMessageBox.Ok)[1],
        )
        monkeypatch.setattr(cur_svc, "register", lambda: (_ for _ in ()).throw(PermissionError("Access denied")))
        monkeypatch.setattr(cur_svc, "unregister", lambda: (_ for _ in ()).throw(PermissionError("Access denied")))

        dlg.btn_register_assoc.click()
        dlg.btn_unregister_assoc.click()
        assert len(criticals) == 2
        assert "Access denied" in criticals[0]
        assert "Access denied" in criticals[1]

    def test_association_tab_is_resizable_and_reuses_returned_status(
        self, qtbot, window, fake_winreg, monkeypatch
    ):
        svc = FileAssociationService(
            winreg_module=fake_winreg,
            platform_name="win32",
            executable_path=r"C:\Apps\FireReviewPDF.exe",
            is_frozen=True,
            notify_callback=lambda: None,
        )

        get_status_calls = 0
        orig_get_status = svc.get_status

        def tracked_get_status():
            nonlocal get_status_calls
            get_status_calls += 1
            return orig_get_status()

        monkeypatch.setattr(svc, "get_status", tracked_get_status)

        dlg = PreferencesDialog(window, window.model, 0, 1, association_service=svc)
        qtbot.addWidget(dlg)

        assert dlg.minimumWidth() >= 500
        assert dlg.minimumHeight() >= 500
        assert dlg.minimumSize() != dlg.maximumSize()
        assert get_status_calls == 1

        # register() / unregister() 内部の get_status() 呼び出しを除き、
        # PreferencesDialog 側から余分な get_status() が呼ばれないこと
        dlg.btn_register_assoc.click()
        assert get_status_calls == 2
        assert "登録済み" in dlg.lbl_assoc_status.text()

        dlg.btn_unregister_assoc.click()
        assert get_status_calls == 3
        assert "未登録" in dlg.lbl_assoc_status.text()
