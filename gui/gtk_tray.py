"""Native GTK 4 System Tray (Linux DBus StatusNotifierItem + Windows Win32 Shell_NotifyIconW) & Notifications."""
import atexit
import os
import sys
import threading
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

def _resolve_icons_dir():
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cand = os.path.join(base, "gui", "icons")
        if os.path.isdir(cand):
            return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def _resolve_ico_path(icons_dir):
    candidates = [
        os.path.join(icons_dir, "boinc-mon.ico"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "windows", "boinc-mon.ico"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


ICONS_DIR = _resolve_icons_dir()
ICON_SVG_PATH = os.path.join(ICONS_DIR, "hicolor", "scalable", "apps", "boinc-mon.svg")
ICON_ICO_PATH = _resolve_ico_path(ICONS_DIR)
_ICON_NAME = "boinc-mon"
_ACTIVE_WIN32_TRAY = None

_SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewToolTip"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
    <signal name="NewIcon"/>
  </interface>
</node>
"""

_MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""

_CACHED_PIXMAP = None


def _build_bolt_pixmap(size=32):
    """Render a crisp lightning-bolt badge as ARGB32 big-endian bytes for StatusNotifierItem IconPixmap."""
    global _CACHED_PIXMAP
    if _CACHED_PIXMAP is not None:
        return _CACHED_PIXMAP
    try:
        import cairo
        import math

        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surf)
        s = size / 64.0

        # Rounded dark cobalt background with cyan border
        x, y, w, h, r = 4 * s, 4 * s, 56 * s, 56 * s, 14 * s
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgba(0.0, 0.14, 0.27, 1.0)
        cr.fill_preserve()
        cr.set_source_rgba(0.0, 0.84, 1.0, 1.0)
        cr.set_line_width(2.5 * s)
        cr.stroke()

        # Electric cyan lightning bolt
        pts = [
            (36.5, 11.0),
            (17.5, 35.5),
            (31.0, 35.5),
            (27.5, 53.0),
            (46.5, 28.5),
            (33.0, 28.5),
        ]
        cr.move_to(pts[0][0] * s, pts[0][1] * s)
        for px, py in pts[1:]:
            cr.line_to(px * s, py * s)
        cr.close_path()
        cr.set_source_rgba(0.0, 0.86, 1.0, 1.0)
        cr.fill_preserve()
        cr.set_source_rgba(0.88, 0.98, 1.0, 0.95)
        cr.set_line_width(1.2 * s)
        cr.stroke()

        surf.flush()
        raw = bytes(surf.get_data())
        if sys.byteorder == "little":
            argb = bytearray(len(raw))
            argb[0::4] = raw[3::4]
            argb[1::4] = raw[2::4]
            argb[2::4] = raw[1::4]
            argb[3::4] = raw[0::4]
            pix_bytes = bytes(argb)
        else:
            pix_bytes = raw
        _CACHED_PIXMAP = [(size, size, pix_bytes)]
    except Exception:
        _CACHED_PIXMAP = []
    return _CACHED_PIXMAP


def send_desktop_notification(app, title, body, notif_id="boinc-mon"):
    """Send a native desktop notification (Win32 tray toast on Windows, DBus/Gio on POSIX)."""
    title_s = str(title or "BOINC Monitor")
    body_s = str(body or "")
    if sys.platform == "win32":
        # Never call GLib's Gio.Notification on Windows: GWin32NotificationBackend spawns an
        # unclickable ghost tray icon that can linger after exit. Use our own tray icon instead.
        tray = _ACTIVE_WIN32_TRAY
        if tray is not None and tray.is_active:
            return tray.show_balloon(title_s, body_s)
        return False

    notif_icon = ICON_SVG_PATH if os.path.isfile(ICON_SVG_PATH) else _ICON_NAME
    try:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        conn.call_sync(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            "Notify",
            GLib.Variant(
                "(susssasa{sv}i)",
                ("BOINC Monitor", 0, notif_icon, title_s, body_s, [], {}, 6000),
            ),
            None,
            Gio.DBusCallFlags.NONE,
            1500,
            None,
        )
        return True
    except Exception:
        pass

    if app is not None:
        try:
            notif = Gio.Notification.new(title_s)
            notif.set_body(body_s)
            app.send_notification(notif_id, notif)
            return True
        except Exception:
            pass
    return False


class _Win32TrayBackend:
    """Pure-stdlib Win32 ctypes system tray icon (Shell_NotifyIconW + native popup menu)."""

    _WM_NULL = 0x0000
    _WM_DESTROY = 0x0002
    _WM_CLOSE = 0x0010
    _WM_APP = 0x8000
    _WM_TRAYICON = 0x8001
    _WM_LBUTTONUP = 0x0202
    _WM_LBUTTONDBLCLK = 0x0203
    _WM_RBUTTONUP = 0x0205
    _WM_CONTEXTMENU = 0x007B

    _NIM_ADD = 0x00000000
    _NIM_MODIFY = 0x00000001
    _NIM_DELETE = 0x00000002

    _NIF_MESSAGE = 0x00000001
    _NIF_ICON = 0x00000002
    _NIF_TIP = 0x00000004
    _NIF_INFO = 0x00000010
    _NIIF_INFO = 0x00000001

    _MF_STRING = 0x00000000
    _MF_SEPARATOR = 0x00000800
    _TPM_LEFTALIGN = 0x0000
    _TPM_BOTTOMALIGN = 0x0020
    _TPM_RIGHTBUTTON = 0x0002
    _TPM_RETURNCMD = 0x0100

    _IMAGE_ICON = 1
    _LR_LOADFROMFILE = 0x00000010
    _SM_CXSMICON = 49
    _SM_CYSMICON = 50
    _IDI_APPLICATION = 32512

    def __init__(self, on_toggle_window, on_snooze_cpu, on_snooze_gpu, on_quit):
        self._on_toggle_window = on_toggle_window
        self._on_snooze_cpu = on_snooze_cpu
        self._on_snooze_gpu = on_snooze_gpu
        self._on_quit = on_quit

        self._lock = threading.Lock()
        self._thread = None
        self._ready = None
        self._hwnd = None
        self._hicon = None
        self._owns_icon = False
        self._wndproc = None
        self._cls_name = None
        self._hinst = None
        self._wm_taskbar_created = 0
        self._icon_added = False
        self._started = False

        self._tooltip_body = "BOINC Monitor"
        self._cpu_snoozed = False
        self._gpu_snoozed = False
        self._api = None

    @property
    def is_active(self):
        return bool(self._started and self._icon_added and self._hwnd)

    def _init_win32_api(self):
        if self._api is not None:
            return self._api
        import ctypes
        from ctypes import wintypes

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uTimeoutOrVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID),
                ("hBalloonIcon", wintypes.HICON),
            ]

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD),
                ("pt", POINT),
            ]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wintypes.ATOM
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.UnregisterClassW.restype = wintypes.BOOL
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None
        user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
        user32.LoadIconW.restype = wintypes.HICON
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        user32.CreatePopupMenu.argtypes = []
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.AppendMenuW.restype = wintypes.BOOL
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
        ]
        user32.TrackPopupMenu.restype = wintypes.UINT
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyMenu.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL

        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        shell32.ExtractIconExW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int,
            ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT,
        ]
        shell32.ExtractIconExW.restype = wintypes.UINT

        self._api = {
            "ctypes": ctypes,
            "wintypes": wintypes,
            "WNDPROC": WNDPROC,
            "WNDCLASSEXW": WNDCLASSEXW,
            "NOTIFYICONDATAW": NOTIFYICONDATAW,
            "POINT": POINT,
            "MSG": MSG,
            "user32": user32,
            "shell32": shell32,
            "kernel32": kernel32,
        }
        return self._api

    def _load_tray_icon(self, api):
        ctypes = api["ctypes"]
        wintypes = api["wintypes"]
        user32 = api["user32"]
        shell32 = api["shell32"]

        cx = user32.GetSystemMetrics(self._SM_CXSMICON) or 16
        cy = user32.GetSystemMetrics(self._SM_CYSMICON) or 16
        if os.path.isfile(ICON_ICO_PATH):
            hicon = user32.LoadImageW(None, ICON_ICO_PATH, self._IMAGE_ICON, cx, cy, self._LR_LOADFROMFILE)
            if hicon:
                return hicon, True

        small_icon = wintypes.HICON()
        if shell32.ExtractIconExW(sys.executable, 0, None, ctypes.byref(small_icon), 1) and small_icon.value:
            return small_icon.value, True

        fallback = user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(self._IDI_APPLICATION), wintypes.LPCWSTR))
        return fallback, False

    def _make_nid(self, api, hwnd, flags=0):
        ctypes = api["ctypes"]
        nid = api["NOTIFYICONDATAW"]()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = flags
        return nid

    def _add_icon(self, api, hwnd):
        ctypes = api["ctypes"]
        nid = self._make_nid(api, hwnd, self._NIF_MESSAGE | self._NIF_ICON | self._NIF_TIP)
        nid.uCallbackMessage = self._WM_TRAYICON
        nid.hIcon = self._hicon or 0
        nid.szTip = (self._tooltip_body or "BOINC Monitor")[:127]
        ok = bool(api["shell32"].Shell_NotifyIconW(self._NIM_ADD, ctypes.byref(nid)))
        self._icon_added = ok
        return ok

    def _delete_icon(self, api, hwnd):
        if not hwnd:
            return
        ctypes = api["ctypes"]
        nid = self._make_nid(api, hwnd, 0)
        try:
            api["shell32"].Shell_NotifyIconW(self._NIM_DELETE, ctypes.byref(nid))
        except Exception:
            pass
        self._icon_added = False

    def _show_context_menu(self, api, hwnd):
        ctypes = api["ctypes"]
        user32 = api["user32"]
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            cpu_lbl = "Cancel CPU Snooze" if self._cpu_snoozed else "Snooze CPU (1h)"
            gpu_lbl = "Cancel GPU Snooze" if self._gpu_snoozed else "Snooze GPU (1h)"
            user32.AppendMenuW(hmenu, self._MF_STRING, 1, "Show / Hide BOINC Monitor")
            user32.AppendMenuW(hmenu, self._MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, self._MF_STRING, 3, cpu_lbl)
            user32.AppendMenuW(hmenu, self._MF_STRING, 4, gpu_lbl)
            user32.AppendMenuW(hmenu, self._MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, self._MF_STRING, 6, "Quit BOINC Monitor")

            pt = api["POINT"]()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            flags = self._TPM_LEFTALIGN | self._TPM_BOTTOMALIGN | self._TPM_RIGHTBUTTON | self._TPM_RETURNCMD
            cmd = user32.TrackPopupMenu(hmenu, flags, pt.x, pt.y, 0, hwnd, None)
            user32.PostMessageW(hwnd, self._WM_NULL, 0, 0)
            if cmd == 1:
                GLib.idle_add(self._on_toggle_window)
            elif cmd == 3:
                GLib.idle_add(self._on_snooze_cpu)
            elif cmd == 4:
                GLib.idle_add(self._on_snooze_gpu)
            elif cmd == 6:
                GLib.idle_add(self._on_quit)
        finally:
            user32.DestroyMenu(hmenu)

    def _run_loop(self):
        global _ACTIVE_WIN32_TRAY
        api = self._init_win32_api()
        ctypes = api["ctypes"]
        user32 = api["user32"]
        kernel32 = api["kernel32"]

        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"BoincMonTrayWnd_{id(self)}"
        self._hinst = hinst
        self._cls_name = cls_name
        self._wm_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        def wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == self._WM_TRAYICON:
                    ev = lparam & 0xFFFF
                    if ev in (self._WM_LBUTTONUP, self._WM_LBUTTONDBLCLK):
                        GLib.idle_add(self._on_toggle_window)
                        return 0
                    if ev in (self._WM_RBUTTONUP, self._WM_CONTEXTMENU):
                        self._show_context_menu(api, hwnd)
                        return 0
                elif self._wm_taskbar_created and msg == self._wm_taskbar_created:
                    self._add_icon(api, hwnd)
                    return 0
                elif msg == self._WM_CLOSE:
                    user32.DestroyWindow(hwnd)
                    return 0
                elif msg == self._WM_DESTROY:
                    self._delete_icon(api, hwnd)
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                pass
            return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        self._wndproc = api["WNDPROC"](wndproc)
        wc = api["WNDCLASSEXW"]()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name

        hwnd = None
        try:
            if not user32.RegisterClassExW(ctypes.byref(wc)):
                return
            hwnd = user32.CreateWindowExW(
                0, cls_name, "BOINC Monitor Tray", 0,
                0, 0, 0, 0, None, None, hinst, None,
            )
            if not hwnd:
                return
            self._hwnd = hwnd
            self._hicon, self._owns_icon = self._load_tray_icon(api)
            if self._add_icon(api, hwnd):
                _ACTIVE_WIN32_TRAY = self
        finally:
            if self._ready is not None:
                self._ready.set()

        msg_struct = api["MSG"]()
        while user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg_struct))
            user32.DispatchMessageW(ctypes.byref(msg_struct))

        with self._lock:
            self._delete_icon(api, hwnd)
            self._hwnd = None
            if _ACTIVE_WIN32_TRAY is self:
                _ACTIVE_WIN32_TRAY = None
            if self._hicon and self._owns_icon:
                try:
                    user32.DestroyIcon(self._hicon)
                except Exception:
                    pass
            self._hicon = None
            self._owns_icon = False
            try:
                user32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass
            self._started = False

    def start(self):
        if sys.platform != "win32":
            return False
        with self._lock:
            if self._started:
                return self.is_active
            self._started = True
            self._ready = threading.Event()
            self._thread = threading.Thread(target=self._run_loop, name="boinc-mon-win32-tray", daemon=True)
            self._thread.start()
        self._ready.wait(timeout=2.0)
        if not self.is_active:
            self.stop()
            return False
        return True

    def stop(self):
        global _ACTIVE_WIN32_TRAY
        with self._lock:
            hwnd = self._hwnd
            api = self._api
            thread = self._thread
            self._started = False
            if api is not None and hwnd:
                self._delete_icon(api, hwnd)
                try:
                    api["user32"].PostMessageW(hwnd, self._WM_CLOSE, 0, 0)
                except Exception:
                    pass
            if _ACTIVE_WIN32_TRAY is self:
                _ACTIVE_WIN32_TRAY = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        with self._lock:
            self._thread = None
            self._hwnd = None
            self._icon_added = False

    def update_state(self, tooltip_body, cpu_snoozed=False, gpu_snoozed=False):
        with self._lock:
            self._cpu_snoozed = bool(cpu_snoozed)
            self._gpu_snoozed = bool(gpu_snoozed)
            new_tip = (tooltip_body or "BOINC Monitor")[:127]
            if new_tip == self._tooltip_body or not self._icon_added or not self._hwnd or self._api is None:
                self._tooltip_body = new_tip
                return
            self._tooltip_body = new_tip
            api = self._api
            nid = self._make_nid(api, self._hwnd, self._NIF_TIP)
            nid.szTip = new_tip
            try:
                api["shell32"].Shell_NotifyIconW(self._NIM_MODIFY, api["ctypes"].byref(nid))
            except Exception:
                pass

    def show_balloon(self, title, body):
        with self._lock:
            if not self._icon_added or not self._hwnd or self._api is None:
                return False
            api = self._api
            nid = self._make_nid(api, self._hwnd, self._NIF_INFO)
            nid.szInfoTitle = str(title or "BOINC Monitor")[:63]
            nid.szInfo = str(body or "")[:255]
            nid.dwInfoFlags = self._NIIF_INFO
            try:
                return bool(api["shell32"].Shell_NotifyIconW(self._NIM_MODIFY, api["ctypes"].byref(nid)))
            except Exception:
                return False


def _cleanup_win32_tray_on_exit():
    tray = _ACTIVE_WIN32_TRAY
    if tray is not None:
        tray.stop()


atexit.register(_cleanup_win32_tray_on_exit)


class TrayManager:
    """Cross-platform system tray icon (Linux StatusNotifierItem / Windows Shell_NotifyIconW)."""

    def __init__(self, on_toggle_window, on_snooze_cpu, on_snooze_gpu, on_quit):
        self._on_toggle_window = on_toggle_window
        self._on_snooze_cpu = on_snooze_cpu
        self._on_snooze_gpu = on_snooze_gpu
        self._on_quit = on_quit

        self._win_backend = (
            _Win32TrayBackend(on_toggle_window, on_snooze_cpu, on_snooze_gpu, on_quit)
            if sys.platform == "win32"
            else None
        )

        self._conn = None
        self._sni_reg_id = 0
        self._menu_reg_id = 0
        self._watch_id = 0
        self._registered = False
        self._started = False

        self._revision = 1
        self._tooltip_body = "BOINC Monitor"
        self._cpu_snoozed = False
        self._gpu_snoozed = False

    @property
    def is_active(self):
        if self._win_backend is not None:
            return self._win_backend.is_active
        return bool(self._started and self._registered)

    def start(self):
        if self._win_backend is not None:
            return self._win_backend.start()
        if self._started:
            return self.is_active
        try:
            self._conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sni_info = Gio.DBusNodeInfo.new_for_xml(_SNI_XML)
            menu_info = Gio.DBusNodeInfo.new_for_xml(_MENU_XML)

            self._sni_reg_id = self._conn.register_object(
                "/StatusNotifierItem",
                sni_info.interfaces[0],
                self._on_sni_call,
                self._on_sni_get_prop,
                None,
            )
            self._menu_reg_id = self._conn.register_object(
                "/MenuBar",
                menu_info.interfaces[0],
                self._on_menu_call,
                self._on_menu_get_prop,
                None,
            )
            self._started = True
            self._watch_id = Gio.bus_watch_name_on_connection(
                self._conn,
                "org.kde.StatusNotifierWatcher",
                Gio.BusNameWatcherFlags.NONE,
                self._on_watcher_appeared,
                self._on_watcher_vanished,
            )
            self._register_with_watcher()
            return self.is_active
        except Exception:
            self.stop()
            return False

    def stop(self):
        if self._win_backend is not None:
            self._win_backend.stop()
            return
        if self._watch_id:
            try:
                Gio.bus_unwatch_name(self._watch_id)
            except Exception:
                pass
            self._watch_id = 0
        if self._conn is not None:
            if self._sni_reg_id:
                try:
                    self._conn.unregister_object(self._sni_reg_id)
                except Exception:
                    pass
                self._sni_reg_id = 0
            if self._menu_reg_id:
                try:
                    self._conn.unregister_object(self._menu_reg_id)
                except Exception:
                    pass
                self._menu_reg_id = 0
        self._registered = False
        self._started = False

    def _register_with_watcher(self):
        if self._conn is None or not self._started:
            return False

        def _on_registered(conn, res):
            try:
                conn.call_finish(res)
                self._registered = True
            except Exception:
                self._registered = False

        try:
            self._conn.call(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (self._conn.get_unique_name(),)),
                None,
                Gio.DBusCallFlags.NONE,
                1500,
                None,
                _on_registered,
            )
            return True
        except Exception:
            self._registered = False
            return False

    def _on_watcher_appeared(self, _conn, _name, _owner):
        self._register_with_watcher()

    def _on_watcher_vanished(self, _conn, _name):
        self._registered = False

    def update_state(self, tooltip_body, cpu_snoozed=False, gpu_snoozed=False):
        if self._win_backend is not None:
            self._win_backend.update_state(tooltip_body, cpu_snoozed=cpu_snoozed, gpu_snoozed=gpu_snoozed)
            return
        if not self._started or self._conn is None:
            return
        tip_changed = tooltip_body != self._tooltip_body
        menu_changed = (bool(cpu_snoozed) != self._cpu_snoozed) or (bool(gpu_snoozed) != self._gpu_snoozed)
        self._tooltip_body = tooltip_body or "BOINC Monitor"
        self._cpu_snoozed = bool(cpu_snoozed)
        self._gpu_snoozed = bool(gpu_snoozed)

        if tip_changed and self._registered:
            try:
                self._conn.emit_signal(
                    None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewToolTip", None
                )
            except Exception:
                pass

        if menu_changed and self._registered:
            self._revision += 1
            try:
                self._conn.emit_signal(
                    None,
                    "/MenuBar",
                    "com.canonical.dbusmenu",
                    "LayoutUpdated",
                    GLib.Variant("(ui)", (self._revision, 0)),
                )
            except Exception:
                pass

    def _menu_items(self):
        cpu_lbl = "Cancel CPU Snooze" if self._cpu_snoozed else "Snooze CPU (1h)"
        gpu_lbl = "Cancel GPU Snooze" if self._gpu_snoozed else "Snooze GPU (1h)"
        return {
            1: {"label": GLib.Variant("s", "Show / Hide BOINC Monitor"), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)},
            2: {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)},
            3: {"label": GLib.Variant("s", cpu_lbl), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)},
            4: {"label": GLib.Variant("s", gpu_lbl), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)},
            5: {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)},
            6: {"label": GLib.Variant("s", "Quit BOINC Monitor"), "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)},
        }

    def _on_sni_get_prop(self, _conn, _sender, _path, _iface, prop_name):
        pix = _build_bolt_pixmap(32)
        props = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "boinc-mon"),
            "Title": GLib.Variant("s", "BOINC Monitor"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", _ICON_NAME),
            "IconThemePath": GLib.Variant("s", ICONS_DIR),
            "IconPixmap": GLib.Variant("a(iiay)", pix),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", "/MenuBar"),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (_ICON_NAME, pix, "BOINC Monitor", self._tooltip_body)),
        }
        return props.get(prop_name)

    def _on_sni_call(self, _conn, _sender, _path, _iface, method, _params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._on_toggle_window)
        invocation.return_value(None)

    def _on_menu_get_prop(self, _conn, _sender, _path, _iface, prop_name):
        props = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }
        return props.get(prop_name)

    def _on_menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        items = self._menu_items()
        if method == "GetLayout":
            parent_id, _depth, _prop_names = params.unpack()
            if parent_id == 0:
                children = [
                    GLib.Variant("(ia{sv}av)", (item_id, props, []))
                    for item_id, props in items.items()
                ]
                root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
            else:
                root = (parent_id, items.get(parent_id, {}), [])
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, root)))
        elif method == "GetGroupProperties":
            ids, _prop_names = params.unpack()
            res = [(i, items[i]) for i in ids if i in items]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (res,)))
        elif method == "GetProperty":
            item_id, prop_name = params.unpack()
            val = items.get(item_id, {}).get(prop_name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (val,)))
        elif method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                self._dispatch_menu_click(item_id)
            invocation.return_value(None)
        elif method == "EventGroup":
            events = params.unpack()[0]
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked":
                    self._dispatch_menu_click(item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _dispatch_menu_click(self, item_id):
        if item_id == 1:
            GLib.idle_add(self._on_toggle_window)
        elif item_id == 3:
            GLib.idle_add(self._on_snooze_cpu)
        elif item_id == 4:
            GLib.idle_add(self._on_snooze_gpu)
        elif item_id == 6:
            GLib.idle_add(self._on_quit)
