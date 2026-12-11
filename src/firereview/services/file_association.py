from dataclasses import dataclass
from enum import Enum
import ctypes
import ntpath
import os
import sys
from typing import Callable, Optional

from .project_store import PROJECT_FILE_EXTENSION

try:
    import winreg as _winreg
except ImportError:
    _winreg = None

PROG_ID = "FireReviewPDF.Project"
PROG_DESCRIPTION = "FireReviewPDF プロジェクト"
SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_IDLIST = 0x0000

EXT_KEY_PATH = rf"Software\Classes\{PROJECT_FILE_EXTENSION}"
PROG_KEY_PATH = rf"Software\Classes\{PROG_ID}"
DEFAULT_ICON_KEY_PATH = rf"{PROG_KEY_PATH}\DefaultIcon"
SHELL_OPEN_COMMAND_KEY_PATH = rf"{PROG_KEY_PATH}\shell\open\command"

_UNSET = object()


class AssociationState(Enum):
    UNSUPPORTED = "unsupported"
    NOT_REGISTERED = "not_registered"
    REGISTERED = "registered"
    DIFFERENT_PATH = "different_path"


@dataclass(frozen=True)
class AssociationStatus:
    state: AssociationState
    registered_command: str
    registered_exe_path: str
    current_exe_path: str
    is_frozen: bool
    can_register: bool
    can_unregister: bool
    message: str


def parse_command_executable(command: str) -> str:
    """シェルコマンド文字列から実行ファイルパス部分を抽出する"""
    if not command:
        return ""
    stripped = command.strip()
    if not stripped:
        return ""
    if stripped.startswith('"'):
        end_idx = stripped.find('"', 1)
        if end_idx != -1:
            return stripped[1:end_idx]
        return stripped[1:]
    return stripped.split()[0]


def _normalize_win_path(path: str) -> str:
    if not path:
        return ""
    return ntpath.normpath(path).lower()


def notify_shell_association_changed() -> bool:
    """Windows シェルへ拡張子関連付けの変更を即時通知する"""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.windll.shell32
        shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
        return True
    except Exception:
        return False


class FileAssociationService:
    """Windows レジストリ（HKCU\\Software\\Classes）を用いた .frpdf 関連付け管理サービス"""

    def __init__(
        self,
        *,
        winreg_module: object = _UNSET,
        platform_name: Optional[str] = None,
        executable_path: Optional[str] = None,
        is_frozen: Optional[bool] = None,
        notify_callback: Optional[Callable[[], object]] = None,
    ) -> None:
        self._platform = sys.platform if platform_name is None else platform_name
        self._winreg = _winreg if winreg_module is _UNSET else winreg_module
        self._executable_path = sys.executable if executable_path is None else executable_path
        self._is_frozen = bool(getattr(sys, "frozen", False)) if is_frozen is None else bool(is_frozen)
        self._notify_callback = (
            notify_shell_association_changed if notify_callback is None else notify_callback
        )

    def is_supported(self) -> bool:
        """現在の実行環境でレジストリ関連付けが利用可能かを返す"""
        return self._platform == "win32" and self._winreg is not None

    def _key_exists(self, subkey_path: str) -> bool:
        try:
            with self._winreg.OpenKey(
                self._winreg.HKEY_CURRENT_USER, subkey_path, 0, self._winreg.KEY_READ
            ):
                return True
        except FileNotFoundError:
            return False

    def _read_default_value(self, subkey_path: str) -> Optional[str]:
        try:
            with self._winreg.OpenKey(
                self._winreg.HKEY_CURRENT_USER, subkey_path, 0, self._winreg.KEY_READ
            ) as key:
                value, _ = self._winreg.QueryValueEx(key, "")
                if value is None:
                    return ""
                return str(value)
        except FileNotFoundError:
            return None

    def _write_default_value(self, subkey_path: str, value: str) -> None:
        with self._winreg.CreateKeyEx(
            self._winreg.HKEY_CURRENT_USER, subkey_path, 0, self._winreg.KEY_WRITE
        ) as key:
            self._winreg.SetValueEx(key, "", 0, self._winreg.REG_SZ, value)

    def _delete_key_tree(self, subkey_path: str) -> None:
        try:
            with self._winreg.OpenKey(
                self._winreg.HKEY_CURRENT_USER, subkey_path, 0, self._winreg.KEY_READ
            ) as key:
                child_names = []
                idx = 0
                while True:
                    try:
                        child_names.append(self._winreg.EnumKey(key, idx))
                        idx += 1
                    except OSError:
                        break
        except FileNotFoundError:
            return

        for child_name in child_names:
            self._delete_key_tree(rf"{subkey_path}\{child_name}")

        try:
            self._winreg.DeleteKey(self._winreg.HKEY_CURRENT_USER, subkey_path)
        except FileNotFoundError:
            pass

    def get_status(self) -> AssociationStatus:
        """現在の .frpdf ファイル関連付け状態を取得する"""
        if not self.is_supported():
            return AssociationStatus(
                state=AssociationState.UNSUPPORTED,
                registered_command="",
                registered_exe_path="",
                current_exe_path=self._executable_path,
                is_frozen=self._is_frozen,
                can_register=False,
                can_unregister=False,
                message="現在の OS では Windows 関連付け機能を利用できません（Windows 専用機能）。",
            )

        ext_prog_id = (self._read_default_value(EXT_KEY_PATH) or "").strip()
        our_cmd_raw = self._read_default_value(SHELL_OPEN_COMMAND_KEY_PATH)
        our_cmd = (our_cmd_raw or "").strip()
        our_key_exists = (our_cmd_raw is not None) or self._key_exists(PROG_KEY_PATH)

        if ext_prog_id == PROG_ID and our_cmd:
            reg_exe = parse_command_executable(our_cmd)
            same_exe = (
                self._is_frozen
                and bool(reg_exe)
                and bool(self._executable_path)
                and _normalize_win_path(reg_exe) == _normalize_win_path(self._executable_path)
            )
            if same_exe:
                state = AssociationState.REGISTERED
                message = "現在の実行ファイルに .frpdf が関連付けられています。"
            elif not self._is_frozen:
                state = AssociationState.DIFFERENT_PATH
                message = (
                    "既存の EXE に関連付けられています。"
                    "Python スクリプト直接実行からは登録・更新できません（ビルド済み EXE から実行してください）。"
                )
            else:
                state = AssociationState.DIFFERENT_PATH
                message = (
                    "別パスの実行ファイルに関連付けられています。"
                    "「.frpdf を関連付ける（登録／更新）」で現在の EXE に更新できます。"
                )

            return AssociationStatus(
                state=state,
                registered_command=our_cmd,
                registered_exe_path=reg_exe,
                current_exe_path=self._executable_path,
                is_frozen=self._is_frozen,
                can_register=self._is_frozen,
                can_unregister=True,
                message=message,
            )

        if ext_prog_id:
            if ext_prog_id == PROG_ID:
                reg_cmd = ext_prog_id
                reg_exe = ""
                message = (
                    "不完全な関連付けが検出されました。"
                    "再度登録するか、解除してください。"
                )
                can_unregister = True
            else:
                other_cmd = (
                    self._read_default_value(rf"Software\Classes\{ext_prog_id}\shell\open\command")
                    or ""
                )
                reg_cmd = other_cmd or ext_prog_id
                reg_exe = parse_command_executable(other_cmd) if other_cmd else ""
                message = f"別のプログラム（{ext_prog_id}）に関連付けられています。"
                can_unregister = our_key_exists

            if not self._is_frozen:
                message += " 登録・更新はビルド済み EXE（FireReviewPDF.exe）から実行してください。"

            return AssociationStatus(
                state=AssociationState.DIFFERENT_PATH,
                registered_command=reg_cmd,
                registered_exe_path=reg_exe,
                current_exe_path=self._executable_path,
                is_frozen=self._is_frozen,
                can_register=self._is_frozen,
                can_unregister=can_unregister,
                message=message,
            )

        if self._is_frozen:
            message = ".frpdf は現在関連付けられていません。"
        else:
            message = (
                ".frpdf は未登録です。"
                "登録・更新はビルド済み EXE（FireReviewPDF.exe）から実行してください。"
            )

        return AssociationStatus(
            state=AssociationState.NOT_REGISTERED,
            registered_command="",
            registered_exe_path="",
            current_exe_path=self._executable_path,
            is_frozen=self._is_frozen,
            can_register=self._is_frozen,
            can_unregister=our_key_exists,
            message=message,
        )

    def register(self) -> AssociationStatus:
        """現在の EXE で .frpdf ファイルを HKCU\\Software\\Classes に関連付ける"""
        if not self.is_supported():
            raise RuntimeError("Windows 環境以外ではファイル関連付けを登録できません。")
        if not self._is_frozen:
            raise RuntimeError("ビルド済み EXE 実行時のみファイル関連付けを登録できます。")
        if not self._executable_path:
            raise RuntimeError("実行ファイルのパスを取得できませんでした。")

        exe = self._executable_path
        if os.path.isabs(exe) or ntpath.isabs(exe):
            exe_path = ntpath.normpath(exe)
        else:
            exe_path = ntpath.normpath(os.path.abspath(exe))

        self._write_default_value(EXT_KEY_PATH, PROG_ID)
        self._write_default_value(PROG_KEY_PATH, PROG_DESCRIPTION)
        self._write_default_value(DEFAULT_ICON_KEY_PATH, f'"{exe_path}",0')
        self._write_default_value(SHELL_OPEN_COMMAND_KEY_PATH, f'"{exe_path}" "%1"')

        self._notify_callback()
        return self.get_status()

    def unregister(self) -> AssociationStatus:
        """FireReviewPDF の .frpdf 関連付けを HKCU\\Software\\Classes から解除する"""
        if not self.is_supported():
            raise RuntimeError("Windows 環境以外ではファイル関連付けを解除できません。")

        if self._read_default_value(EXT_KEY_PATH) == PROG_ID:
            self._delete_key_tree(EXT_KEY_PATH)
        self._delete_key_tree(PROG_KEY_PATH)

        self._notify_callback()
        return self.get_status()
