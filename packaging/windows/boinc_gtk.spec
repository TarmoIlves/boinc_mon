# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for standalone Windows x64 GTK 4 BOINC Monitor (MSYS2 UCRT64)."""

import glob
import importlib.util
import os
import re
import subprocess
import sys

ROOT_DIR = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
MINGW_PREFIX = os.path.abspath(os.environ.get("MINGW_PREFIX") or sys.prefix)
BIN_DIR = os.path.join(MINGW_PREFIX, "bin")

datas = [
    (os.path.join(ROOT_DIR, "gui", "icons"), os.path.join("gui", "icons")),
    (os.path.join(SPECPATH, "boinc-mon.ico"), os.path.join("gui", "icons")),
]
binaries = []

# 1. GObject Introspection typelibs required by GTK 4 / GLib / Pango / Cairo
typelib_dir = os.path.join(MINGW_PREFIX, "lib", "girepository-1.0")
typelibs = [
    "cairo-1.0.typelib",
    "freetype2-2.0.typelib",
    "Gdk-4.0.typelib",
    "GdkPixbuf-2.0.typelib",
    "GdkWin32-4.0.typelib",
    "Gio-2.0.typelib",
    "GLib-2.0.typelib",
    "GModule-2.0.typelib",
    "GObject-2.0.typelib",
    "Graphene-1.0.typelib",
    "Gsk-4.0.typelib",
    "Gtk-4.0.typelib",
    "HarfBuzz-0.0.typelib",
    "Pango-1.0.typelib",
    "PangoCairo-1.0.typelib",
    "PangoFT2-1.0.typelib",
    "PangoWin32-1.0.typelib",
    "win32-1.0.typelib",
]
for tl in typelibs:
    p = os.path.join(typelib_dir, tl)
    if os.path.isfile(p):
        datas.append((p, os.path.join("lib", "girepository-1.0")))

# 2. Compiled GSettings schemas
schemas_file = os.path.join(MINGW_PREFIX, "share", "glib-2.0", "schemas", "gschemas.compiled")
if os.path.isfile(schemas_file):
    datas.append((schemas_file, os.path.join("share", "glib-2.0", "schemas")))

# 3. Minimal symbolic Adwaita + hicolor icon themes (avoids bundling ~1,000 unused SVGs)
_KEEP_SYMBOLIC_ICONS = {
    "window-close-symbolic.svg",
    "window-minimize-symbolic.svg",
    "window-maximize-symbolic.svg",
    "window-restore-symbolic.svg",
    "pan-down-symbolic.svg",
    "pan-up-symbolic.svg",
    "pan-start-symbolic.svg",
    "pan-end-symbolic.svg",
    "go-previous-symbolic.svg",
    "go-next-symbolic.svg",
    "go-up-symbolic.svg",
    "go-down-symbolic.svg",
    "edit-find-symbolic.svg",
    "edit-clear-symbolic.svg",
    "edit-clear-all-symbolic.svg",
    "edit-copy-symbolic.svg",
    "document-save-symbolic.svg",
    "list-add-symbolic.svg",
    "list-remove-symbolic.svg",
    "value-increase-symbolic.svg",
    "value-decrease-symbolic.svg",
    "object-select-symbolic.svg",
    "checkbox-checked-symbolic.svg",
    "checkbox-mixed-symbolic.svg",
    "radio-checked-symbolic.svg",
    "open-menu-symbolic.svg",
    "view-more-symbolic.svg",
    "view-refresh-symbolic.svg",
    "view-reveal-symbolic.svg",
    "view-conceal-symbolic.svg",
    "color-select-symbolic.svg",
    "dialog-information-symbolic.svg",
    "dialog-warning-symbolic.svg",
    "dialog-error-symbolic.svg",
    "dialog-question-symbolic.svg",
    "emblem-ok-symbolic.svg",
    "emblem-important-symbolic.svg",
    "emblem-system-symbolic.svg",
    "image-missing.svg",
}

adwaita_dir = os.path.join(MINGW_PREFIX, "share", "icons", "Adwaita")
if os.path.isdir(adwaita_dir):
    idx_theme = os.path.join(adwaita_dir, "index.theme")
    if os.path.isfile(idx_theme):
        datas.append((idx_theme, os.path.join("share", "icons", "Adwaita")))
    sym_dir = os.path.join(adwaita_dir, "symbolic")
    if os.path.isdir(sym_dir):
        for root_d, _dirs, files in os.walk(sym_dir):
            rel_d = os.path.relpath(root_d, sym_dir)
            in_ui = rel_d.split(os.sep)[0].lower() == "ui"
            dst_d = os.path.join("share", "icons", "Adwaita", "symbolic", rel_d) if rel_d != "." else os.path.join("share", "icons", "Adwaita", "symbolic")
            for fname in files:
                if in_ui or fname.lower() in _KEEP_SYMBOLIC_ICONS:
                    datas.append((os.path.join(root_d, fname), dst_d))

hicolor_theme = os.path.join(MINGW_PREFIX, "share", "icons", "hicolor", "index.theme")
if os.path.isfile(hicolor_theme):
    datas.append((hicolor_theme, os.path.join("share", "icons", "hicolor")))

# 4. Fontconfig configuration
fonts_dir = os.path.join(MINGW_PREFIX, "etc", "fonts")
if os.path.isdir(fonts_dir):
    datas.append((fonts_dir, os.path.join("etc", "fonts")))

# 4b. CA certificate bundle for HTTPS (GitHub update check & BOINC project directory)
import ssl as _ssl
_ca_candidates = []
_def_ca = _ssl.get_default_verify_paths().cafile
if _def_ca:
    _ca_candidates.append(_def_ca)
_ca_candidates.extend([
    os.path.join(MINGW_PREFIX, "etc", "ssl", "certs", "ca-bundle.crt"),
    os.path.join(MINGW_PREFIX, "etc", "ssl", "cert.pem"),
    os.path.join(MINGW_PREFIX, "ssl", "certs", "ca-bundle.crt"),
    os.path.join(MINGW_PREFIX, "ssl", "cert.pem"),
])
for _ca_path in _ca_candidates:
    if _ca_path and os.path.isfile(_ca_path):
        datas.append((_ca_path, os.path.join("etc", "ssl", "certs")))
        break

# 5. GdkPixbuf loaders (SVG, PNG, ICO only — avoids pulling unused TIFF/JPEG/HEIF/AVIF/JXL codecs)
_KEEP_LOADER_TAGS = ("svg", "png", "ico")
pixbuf_base = os.path.join(MINGW_PREFIX, "lib", "gdk-pixbuf-2.0", "2.10.0")
loaders_dir = os.path.join(pixbuf_base, "loaders")
loader_dlls = []
bundled_loader_names = set()
if os.path.isdir(loaders_dir):
    for dll in glob.glob(os.path.join(loaders_dir, "*.dll")):
        bname = os.path.basename(dll).lower()
        if any(tag in bname for tag in _KEEP_LOADER_TAGS):
            loader_dlls.append(dll)
            bundled_loader_names.add(bname)
            binaries.append((dll, os.path.join("lib", "gdk-pixbuf-2.0", "2.10.0", "loaders")))

src_cache = os.path.join(pixbuf_base, "loaders.cache")
if os.path.isfile(src_cache):
    portable_cache = os.path.join(SPECPATH, "loaders.cache")
    with open(src_cache, "r", encoding="utf-8", errors="ignore") as f:
        raw_cache = f.read()
    fixed_cache = re.sub(
        r'"[^"]*?(lib[/\\]gdk-pixbuf-2\.0[/\\]2\.10\.0[/\\]loaders[/\\][^"]+)"',
        lambda m: '"' + m.group(1).replace("\\", "/") + '"',
        raw_cache,
    )
    kept_blocks = []
    for block in re.split(r"\r?\n\r?\n", fixed_cache.strip()):
        lines_b = [ln for ln in block.splitlines() if ln.strip()]
        if not lines_b:
            continue
        if all(ln.lstrip().startswith("#") for ln in lines_b):
            kept_blocks.append(block)
            continue
        first_non_comment = next((ln for ln in lines_b if not ln.lstrip().startswith("#")), "")
        m_dll = re.search(r"/([^/\"\\]+\.dll)\"", first_non_comment, re.IGNORECASE)
        if m_dll and m_dll.group(1).lower() in bundled_loader_names:
            kept_blocks.append(block)
    with open(portable_cache, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(kept_blocks) + "\n")
    datas.append((portable_cache, os.path.join("lib", "gdk-pixbuf-2.0", "2.10.0")))

# 6. GLib Windows spawn helpers (gdbus.exe omitted — Windows uses Win32 Shell_NotifyIconW)
for helper_pat in ("gspawn-win64-helper*.exe",):
    for exe_p in glob.glob(os.path.join(BIN_DIR, helper_pat)):
        binaries.append((exe_p, "."))

# 7. Recursively collect ALL transitive MSYS2 DLL dependencies via objdump
_DLL_NAME_RE = re.compile(r"DLL Name:\s+(\S+\.dll)", re.IGNORECASE)


def _objdump_deps(pe_path):
    try:
        out = subprocess.check_output(
            ["objdump", "-p", pe_path],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return _DLL_NAME_RE.findall(out)
    except Exception:
        return []


# Index available MSYS2 DLLs (case-insensitive)
available_bin_dlls = {}
if os.path.isdir(BIN_DIR):
    for entry in os.listdir(BIN_DIR):
        if entry.lower().endswith(".dll"):
            available_bin_dlls[entry.lower()] = os.path.join(BIN_DIR, entry)

seed_globs = [
    "libgtk-4-*.dll",
    "libgdk_pixbuf-*.dll",
    "librsvg-*.dll",
    "libgraphene-*.dll",
    "libepoxy-*.dll",
    "libpango*.dll",
    "libcairo*.dll",
    "libharfbuzz*.dll",
    "libglib-*.dll",
    "libgio-*.dll",
    "libgobject-*.dll",
    "libgmodule-*.dll",
    "libgirepository-*.dll",
    "libxml2-*.dll",
    "libfontconfig-*.dll",
    "libfreetype-*.dll",
    "libfribidi-*.dll",
    "libpng16-*.dll",
    "libintl-*.dll",
    "libiconv-*.dll",
    "libffi-*.dll",
    "libpcre2-*.dll",
    "zlib1.dll",
]

queue = list(loader_dlls)
for ext_mod in ("gi._gi", "gi._gi_cairo", "cairo._cairo"):
    try:
        spec = importlib.util.find_spec(ext_mod)
    except (ImportError, ValueError):
        spec = None
    if spec and spec.origin and os.path.isfile(spec.origin):
        queue.append(spec.origin)

collected_dlls = {}
for pat in seed_globs:
    for dll in glob.glob(os.path.join(BIN_DIR, pat)):
        low = os.path.basename(dll).lower()
        if low not in collected_dlls:
            collected_dlls[low] = dll
            queue.append(dll)

visited = set()
while queue:
    cur = queue.pop()
    if cur in visited:
        continue
    visited.add(cur)
    for dep in _objdump_deps(cur):
        low = dep.lower()
        if low in available_bin_dlls and low not in collected_dlls:
            dep_path = available_bin_dlls[low]
            collected_dlls[low] = dep_path
            queue.append(dep_path)

for dll_path in sorted(collected_dlls.values()):
    binaries.append((dll_path, "."))

_candidate_hiddenimports = [
    "gi",
    "gi._gi",
    "gi._gi_cairo",
    "gi.overrides",
    "gi.overrides.GLib",
    "gi.overrides.GObject",
    "gi.overrides.Gio",
    "gi.overrides.Gdk",
    "gi.overrides.Gtk",
    "gi.overrides.Pango",
    "gi.overrides.GdkPixbuf",
    "gi.overrides.keysyms",
    "gi.repository.Gtk",
    "gi.repository.Gdk",
    "gi.repository.Gio",
    "gi.repository.GLib",
    "gi.repository.GObject",
    "gi.repository.Pango",
    "gi.repository.PangoCairo",
    "gi.repository.GdkPixbuf",
    "gi.repository.cairo",
    "cairo",
    "cairo._cairo",
]
hiddenimports = []
for _mod in _candidate_hiddenimports:
    if _mod.startswith("gi.repository."):
        hiddenimports.append(_mod)
    else:
        try:
            if importlib.util.find_spec(_mod) is not None:
                hiddenimports.append(_mod)
        except (ImportError, ValueError):
            pass

a = Analysis(
    [os.path.join(ROOT_DIR, "boinc_gtk.py")],
    pathex=[ROOT_DIR],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "unittest", "test", "cli", "boinc_watch",
        "pydoc", "doctest", "pdb", "lib2to3", "distutils", "setuptools",
        "pkg_resources", "pip", "ensurepip", "idlelib", "turtle", "turtledemo",
        "venv", "sqlite3", "xmlrpc", "ftplib", "imaplib", "poplib", "smtplib",
        "telnetlib", "nntplib", "curses", "multiprocessing",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="boinc-mon",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(SPECPATH, "boinc-mon.ico"),
)

# Standalone Windows Terminal TUI entrypoint (`boinc-watch.exe`) sharing _internal/
a_tui = Analysis(
    [os.path.join(ROOT_DIR, "boinc_watch.py")],
    pathex=[ROOT_DIR],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "gi", "cairo", "gui", "boinc_gtk",
        "tkinter", "unittest", "test",
        "pydoc", "doctest", "pdb", "lib2to3", "distutils", "setuptools",
        "pkg_resources", "pip", "ensurepip", "idlelib", "turtle", "turtledemo",
        "venv", "sqlite3", "xmlrpc", "ftplib", "imaplib", "poplib", "smtplib",
        "telnetlib", "nntplib", "curses", "multiprocessing",
    ],
    noarchive=False,
)

pyz_tui = PYZ(a_tui.pure)

exe_tui = EXE(
    pyz_tui,
    a_tui.scripts,
    [],
    exclude_binaries=True,
    name="boinc-watch",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon=os.path.join(SPECPATH, "boinc-mon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    exe_tui,
    a_tui.binaries,
    a_tui.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="boinc-mon",
)
