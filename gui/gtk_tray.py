"""Native GTK 4 / Gio DBus System Tray (StatusNotifierItem + DBusMenu) & Desktop Notifications."""
import os
import sys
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


ICONS_DIR = _resolve_icons_dir()
ICON_SVG_PATH = os.path.join(ICONS_DIR, "hicolor", "scalable", "apps", "boinc-mon.svg")
_ICON_NAME = "boinc-mon"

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
    """Send a native desktop notification via freedesktop DBus (with Gio.Notification fallback)."""
    title_s = str(title or "BOINC Monitor")
    body_s = str(body or "")
    if sys.platform != "win32":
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


class TrayManager:
    """Optional StatusNotifierItem system tray icon with graceful fallback when no tray host exists."""

    def __init__(self, on_toggle_window, on_snooze_cpu, on_snooze_gpu, on_quit):
        self._on_toggle_window = on_toggle_window
        self._on_snooze_cpu = on_snooze_cpu
        self._on_snooze_gpu = on_snooze_gpu
        self._on_quit = on_quit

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
        return bool(self._started and self._registered)

    def start(self):
        if sys.platform == "win32":
            return False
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
        try:
            self._conn.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (self._conn.get_unique_name(),)),
                None,
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            self._registered = True
            return True
        except Exception:
            self._registered = False
            return False

    def _on_watcher_appeared(self, _conn, _name, _owner):
        self._register_with_watcher()

    def _on_watcher_vanished(self, _conn, _name):
        self._registered = False

    def update_state(self, tooltip_body, cpu_snoozed=False, gpu_snoozed=False):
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
