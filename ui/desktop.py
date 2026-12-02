"""Windows 桌面挂件。只改变本进程窗口，Explorer 维持原来的图标和壁纸。"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes as w
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache

from i18n import tr
from ui.theme import DARK, LIGHT


_GWL_STYLE = -16
_GWL_EXSTYLE = -20
_GWLP_HWNDPARENT = -8
_GW_OWNER = 4
_GA_PARENT = 1
_WS_CHILD = 0x40000000
_WS_POPUP = 0x80000000
_WS_EX_TOPMOST = 0x8
_WS_EX_APPWINDOW = 0x40000
_SWP_NOACTIVATE = 0x10
_SWP_FRAMECHANGED = 0x20
_HWND_TOP = 0
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMWCP_DEFAULT = 0
_DWMWCP_ROUND = 2


def _bind(dll, name, result, *arguments):
    call = getattr(dll, name)
    call.argtypes = arguments
    call.restype = result
    return call


class _User32:
    def __init__(self) -> None:
        dll = ctypes.WinDLL("user32", use_last_error=True)
        self.shell = _bind(dll, "GetShellWindow", w.HWND)
        self.desktop = _bind(dll, "GetDesktopWindow", w.HWND)
        self.find = _bind(dll, "FindWindowExW", w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR)
        self.pid = _bind(dll, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
        self.ancestor = _bind(dll, "GetAncestor", w.HWND, w.HWND, w.UINT)
        self.window = _bind(dll, "GetWindow", w.HWND, w.HWND, w.UINT)
        self.is_window = _bind(dll, "IsWindow", w.BOOL, w.HWND)
        self.get_rect = _bind(dll, "GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
        self.to_client = _bind(dll, "ScreenToClient", w.BOOL, w.HWND, ctypes.POINTER(w.POINT))
        self.reparent = _bind(dll, "SetParent", w.HWND, w.HWND, w.HWND)
        self.set_pos = _bind(dll, "SetWindowPos", w.BOOL, w.HWND, w.HWND,
                             ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT)
        self.get_long = _bind(dll, "GetWindowLongW", w.LONG, w.HWND, ctypes.c_int)
        self.set_long = _bind(dll, "SetWindowLongW", w.LONG, w.HWND, ctypes.c_int, w.LONG)
        ptr_name = "SetWindowLongPtrW" if ctypes.sizeof(w.HWND) == 8 else "SetWindowLongW"
        self.set_ptr = _bind(dll, ptr_name, ctypes.c_ssize_t, w.HWND, ctypes.c_int, ctypes.c_ssize_t)
        self.thread_dpi = (
            _bind(dll, "SetThreadDpiAwarenessContext", w.HANDLE, w.HANDLE)
            if hasattr(dll, "SetThreadDpiAwarenessContext") else None
        )

    @contextmanager
    def physical_coordinates(self):
        # 嵌入不同 DPI 上下文的 Explorer 后，避免屏幕坐标被 Windows 再次缩放。
        previous = self.thread_dpi(-4) if self.thread_dpi else None  # PER_MONITOR_AWARE_V2
        try:
            yield
        finally:
            if previous:
                self.thread_dpi(previous)

    def process_id(self, hwnd: int | None) -> int:
        pid = w.DWORD()
        if hwnd:
            self.pid(hwnd, ctypes.byref(pid))
        return pid.value

    def host(self) -> int:
        shell = self.shell()
        if not shell:
            raise OSError(tr("desktop.no_shell"))
        shell_pid = self.process_id(shell)
        # 不向 Explorer 发送生成额外 WorkerW 的私有消息，只使用已有桌面宿主。
        if self.find(shell, None, "SHELLDLL_DefView", None):
            return shell
        for parent in (None, shell):
            worker = None
            while worker := self.find(parent, worker, "WorkerW", None):
                if self.process_id(worker) == shell_pid and self.find(worker, None, "SHELLDLL_DefView", None):
                    return worker
        raise OSError(tr("desktop.no_host"))

    def rect(self, hwnd: int) -> w.RECT:
        rect = w.RECT()
        if not self.get_rect(hwnd, ctypes.byref(rect)):
            raise OSError(tr("desktop.read_position"))
        return rect

    def style(self, hwnd: int, index: int) -> int:
        ctypes.set_last_error(0)
        value = self.get_long(hwnd, index)
        if not value and ctypes.get_last_error():
            raise OSError(tr("desktop.read_style"))
        return value & 0xFFFFFFFF

    def write_style(self, hwnd: int, index: int, value: int) -> None:
        ctypes.set_last_error(0)
        previous = self.set_long(hwnd, index, w.LONG(value).value)
        if not previous and ctypes.get_last_error():
            raise OSError(tr("desktop.write_style"))

    def set_parent(self, hwnd: int, host: int | None) -> None:
        ctypes.set_last_error(0)
        previous = self.reparent(hwnd, host)
        error = ctypes.get_last_error()
        if not previous and error:
            raise OSError(error, tr("desktop.parent_denied"))
        actual = self.ancestor(hwnd, _GA_PARENT)
        if actual != host and not (host is None and actual == self.desktop()):
            raise OSError(tr("desktop.parent_failed"))

    def position(self, hwnd: int, parent: int | None, rect: w.RECT, order: int) -> None:
        point = w.POINT(rect.left, rect.top)
        if parent and not self.to_client(parent, ctypes.byref(point)):
            raise OSError(tr("desktop.convert_position"))
        if not self.set_pos(hwnd, order, point.x, point.y, rect.right - rect.left,
                            rect.bottom - rect.top, _SWP_FRAMECHANGED | _SWP_NOACTIVATE):
            raise OSError(tr("desktop.update_position"))


@lru_cache(maxsize=1)
def _user32() -> _User32:
    if os.name != "nt":
        raise OSError(tr("desktop.windows_only"))
    return _User32()


@dataclass
class _SavedWindow:
    hwnd: int
    host: int
    owner: int | None
    style: int
    exstyle: int
    rect: w.RECT


class DesktopLayer:
    def __init__(self) -> None:
        self._saved: _SavedWindow | None = None

    @property
    def attached(self) -> bool:
        saved = self._saved
        if saved is None:
            return False
        api = _user32()
        return (api.process_id(saved.hwnd) == os.getpid()
                and api.ancestor(saved.hwnd, _GA_PARENT) == saved.host)

    def attach(self, hwnd: int) -> None:
        api = _user32()
        if self._saved:
            if self._saved.hwnd == hwnd and self.attached:
                return
            self.detach()
        with api.physical_coordinates():
            self._attach(hwnd, api)

    def _attach(self, hwnd: int, api: _User32) -> None:
        if not hwnd or api.process_id(hwnd) != os.getpid():
            raise OSError(tr("desktop.no_window"))
        style = api.style(hwnd, _GWL_STYLE)
        if style & _WS_CHILD:
            raise OSError(tr("desktop.top_level_required"))
        host = api.host()
        saved = _SavedWindow(hwnd, host, api.window(hwnd, _GW_OWNER), style,
                             api.style(hwnd, _GWL_EXSTYLE), api.rect(hwnd))
        self._saved = saved
        try:
            if saved.exstyle & _WS_EX_TOPMOST:
                api.position(hwnd, None, saved.rect, _HWND_NOTOPMOST)
            api.write_style(hwnd, _GWL_STYLE, (style & ~_WS_POPUP) | _WS_CHILD)
            api.write_style(hwnd, _GWL_EXSTYLE, api.style(hwnd, _GWL_EXSTYLE) & ~_WS_EX_APPWINDOW)
            api.set_parent(hwnd, host)
            api.position(hwnd, host, saved.rect, _HWND_TOP)
        except OSError:
            self._restore(saved, saved.rect)
            self._saved = None
            raise

    def move_by(self, dx: int, dy: int) -> None:
        """使用屏幕物理像素平移已嵌入的窗口，支持多显示器与负坐标。"""
        saved = self._saved
        if saved is None or not self.attached:
            return
        api = _user32()
        with api.physical_coordinates():
            rect = api.rect(saved.hwnd)
            rect.left += dx
            rect.right += dx
            rect.top += dy
            rect.bottom += dy
            api.position(saved.hwnd, saved.host, rect, _HWND_TOP)

    def resize_by(self, dw: int, dh: int) -> None:
        """调整嵌入窗口的右下边界，保持左上角的屏幕位置不变。"""
        saved = self._saved
        if saved is None or not self.attached:
            return
        api = _user32()
        with api.physical_coordinates():
            rect = api.rect(saved.hwnd)
            rect.right += dw
            rect.bottom += dh
            api.position(saved.hwnd, saved.host, rect, _HWND_TOP)

    @staticmethod
    def _restore(saved: _SavedWindow, rect: w.RECT) -> None:
        api = _user32()
        hwnd = saved.hwnd
        if api.process_id(hwnd) != os.getpid():
            return
        if api.ancestor(hwnd, _GA_PARENT) == saved.host:
            api.set_parent(hwnd, None)
        # 只还原本模块改变的位，保留嵌入期间用户的隐藏/显示状态。
        style_bits = _WS_POPUP | _WS_CHILD
        api.write_style(hwnd, _GWL_STYLE,
                        (api.style(hwnd, _GWL_STYLE) & ~style_bits) | (saved.style & style_bits))
        api.write_style(hwnd, _GWL_EXSTYLE,
                        (api.style(hwnd, _GWL_EXSTYLE) & ~_WS_EX_APPWINDOW)
                        | (saved.exstyle & _WS_EX_APPWINDOW))
        owner = saved.owner if saved.owner and api.is_window(saved.owner) else None
        if api.window(hwnd, _GW_OWNER) != owner:
            ctypes.set_last_error(0)
            old = api.set_ptr(hwnd, _GWLP_HWNDPARENT, owner or 0)
            if not old and ctypes.get_last_error():
                raise OSError(tr("desktop.restore_owner"))
        order = _HWND_TOPMOST if saved.exstyle & _WS_EX_TOPMOST else _HWND_NOTOPMOST
        api.position(hwnd, None, rect, order)
        if saved.exstyle & _WS_EX_TOPMOST and not api.style(hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST:
            # 隐藏窗口从子窗口恢复时，某些系统会吞掉第一次置顶变更。
            api.position(hwnd, None, rect, _HWND_NOTOPMOST)
            api.position(hwnd, None, rect, _HWND_TOPMOST)

    def detach(self) -> None:
        saved = self._saved
        if saved is not None:
            api = _user32()
            if api.process_id(saved.hwnd) == os.getpid():
                # 使用当前屏幕位置，让用户在桌面上拖动后的新位置得到保留。
                with api.physical_coordinates():
                    self._restore(saved, api.rect(saved.hwnd))
            self._saved = None


class _Margins(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int) for name in ("left", "right", "top", "bottom")]


@lru_cache(maxsize=1)
def _dwm_set_attribute():
    return _bind(ctypes.WinDLL("dwmapi", use_last_error=True), "DwmSetWindowAttribute",
                 w.LONG, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)


def _apply_immersive_mode(attribute, hwnd: int, dark: bool) -> None:
    mode = w.BOOL(dark)
    attribute(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(mode), ctypes.sizeof(mode))


def set_titlebar_theme(hwnd: int, dark: bool) -> None:
    """在支持的 Windows 版本上同步沉浸式标题栏与应用主题。"""
    if os.name != "nt" or not hwnd or _user32().process_id(hwnd) != os.getpid():
        return
    try:
        attribute = _dwm_set_attribute()
        _apply_immersive_mode(attribute, hwnd, dark)
        palette = DARK if dark else LIGHT
        for key, color in ((_DWMWA_CAPTION_COLOR, palette["bg"]), (_DWMWA_TEXT_COLOR, palette["text"])):
            value = w.DWORD(int.from_bytes(bytes.fromhex(color[1:]), "little"))
            attribute(hwnd, key, ctypes.byref(value), ctypes.sizeof(value))
    except (OSError, AttributeError):
        return


def set_frost(hwnd: int, enabled: bool, dark: bool) -> bool:
    """请求 DWM 亚克力材质。旧版系统或不支持此材质的窗口由 Qt 绘制半透明面板。"""
    if os.name != "nt" or not hwnd or _user32().process_id(hwnd) != os.getpid():
        return False
    try:
        dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        attribute = _dwm_set_attribute()
        extend = _bind(dwm, "DwmExtendFrameIntoClientArea", w.LONG, w.HWND, ctypes.POINTER(_Margins))
        _apply_immersive_mode(attribute, hwnd, dark)
        corner = ctypes.c_int(_DWMWCP_ROUND if enabled else _DWMWCP_DEFAULT)
        attribute(hwnd, _DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))
        backdrop = ctypes.c_int(3 if enabled else 1)  # DWMSBT_TRANSIENTWINDOW / DWMSBT_NONE
        status = attribute(hwnd, _DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
        if status < 0 and enabled:
            return False
        margin = -1 if enabled else 0
        return extend(hwnd, ctypes.byref(_Margins(margin, margin, margin, margin))) >= 0 and status >= 0
    except (OSError, AttributeError):
        return False
