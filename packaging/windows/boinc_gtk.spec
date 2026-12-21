# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for standalone Windows x64 GTK 4 BOINC Monitor (MSYS2 UCRT64)."""

import glob
import os
import re
import sys

ROOT_DIR = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
MINGW_PREFIX = os.path.abspath(os.environ.get("MINGW_PREFIX") or sys.prefix)

datas = [
    (os.path.join(ROOT_DIR, "gui", "icons"), os.path.join("gui", "icons")),
]
binaries = []

# 1. GObject Introspection typelibs required by GTK 4 / GLib / Pango / Cairo
typelib_dir = os.path.join(MINGW_PREFIX, "lib", "girepository-1.0")
typelibs = [
    "Atk-1.0.typelib",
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
    "Vulkan-1.0.typelib",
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

# 3. Symbolic Adwaita + hicolor icon themes
adwaita_dir = os.path.join(MINGW_PREFIX, "share", "icons", "Adwaita")
if os.path.isdir(adwaita_dir):
    idx_theme = os.path.join(adwaita_dir, "index.theme")
    if os.path.isfile(idx_theme):
        datas.append((idx_theme, os.path.join("share", "icons", "Adwaita")))
    sym_dir = os.path.join(adwaita_dir, "symbolic")
    if os.path.isdir(sym_dir):
        datas.append((sym_dir, os.path.join("share", "icons", "Adwaita", "symbolic")))

hicolor_theme = os.path.join(MINGW_PREFIX, "share", "icons", "hicolor", "index.theme")
if os.path.isfile(hicolor_theme):
    datas.append((hicolor_theme, os.path.join("share", "icons", "hicolor")))

# 4. Fontconfig configuration
fonts_dir = os.path.join(MINGW_PREFIX, "etc", "fonts")
if os.path.isdir(fonts_dir):
    datas.append((fonts_dir, os.path.join("etc", "fonts")))

# 5. GdkPixbuf loaders (SVG, PNG, ICO) + portable relative loaders.cache
pixbuf_base = os.path.join(MINGW_PREFIX, "lib", "gdk-pixbuf-2.0", "2.10.0")
loaders_dir = os.path.join(pixbuf_base, "loaders")
if os.path.isdir(loaders_dir):
    for dll in glob.glob(os.path.join(loaders_dir, "*.dll")):
        binaries.append((dll, os.path.join("lib", "gdk-pixbuf-2.0", "2.10.0", "loaders")))

src_cache = os.path.join(pixbuf_base, "loaders.cache")
if os.path.isfile(src_cache):
    portable_cache = os.path.join(SPECPATH, "loaders.cache")
    with open(src_cache, "r", encoding="utf-8", errors="ignore") as f:
        raw_cache = f.read()
    # Rewrite absolute MSYS2 loader paths to portable relative paths
    fixed_cache = re.sub(
        r'"[^"]*?(lib[/\\]gdk-pixbuf-2\.0[/\\]2\.10\.0[/\\]loaders[/\\][^"]+)"',
        lambda m: '"' + m.group(1).replace("\\", "/") + '"',
        raw_cache,
    )
    with open(portable_cache, "w", encoding="utf-8", newline="\n") as f:
        f.write(fixed_cache)
    datas.append((portable_cache, os.path.join("lib", "gdk-pixbuf-2.0", "2.10.0")))

# 6. Core GTK 4 / RSVG / Cairo / GLib shared DLLs that may be loaded dynamically
bin_dir = os.path.join(MINGW_PREFIX, "bin")
extra_dll_globs = [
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
seen_bins = set()
for pat in extra_dll_globs:
    for dll in glob.glob(os.path.join(bin_dir, pat)):
        bn = os.path.basename(dll).lower()
        if bn not in seen_bins:
            seen_bins.add(bn)
            binaries.append((dll, "."))

hiddenimports = [
    "gi",
    "gi.repository.Gtk",
    "gi.repository.Gdk",
    "gi.repository.Gio",
    "gi.repository.GLib",
    "gi.repository.GObject",
    "gi.repository.Pango",
    "gi.repository.GdkPixbuf",
    "cairo",
]

a = Analysis(
    [os.path.join(ROOT_DIR, "boinc_gtk.py")],
    pathex=[ROOT_DIR],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "test", "cli", "boinc_watch"],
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

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="boinc-mon",
)
