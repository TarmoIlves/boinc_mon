from core.themes import APP_HEX_PALETTE, PRESET_THEMES, get_project_hex, hex_to_rgb, resolve_theme

def clear_box(box):
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def load_css_provider(provider, css_text):
    """Load CSS text into a Gtk.CssProvider across GTK 4.6 through 4.24+."""
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(css_text)
        return
    try:
        provider.load_from_data(css_text, -1)
    except TypeError:
        provider.load_from_data(css_text.encode("utf-8"))

MIN_UI_FONT_SCALE = 80
MAX_UI_FONT_SCALE = 200
DEFAULT_UI_FONT_SCALE = 100

MIN_LOG_FONT_SIZE = 8
MAX_LOG_FONT_SIZE = 24
DEFAULT_LOG_FONT_SIZE = 12


def clamp_font_settings(ui_font_scale=DEFAULT_UI_FONT_SCALE, log_font_size=DEFAULT_LOG_FONT_SIZE):
    """Clamp UI font scale (%) and Event Log font size (pt) to safe GTK 4 CSS ranges."""
    try:
        scale = int(round(float(ui_font_scale)))
    except (TypeError, ValueError):
        scale = DEFAULT_UI_FONT_SCALE
    scale = max(MIN_UI_FONT_SCALE, min(MAX_UI_FONT_SCALE, scale))

    try:
        log_pt = int(round(float(log_font_size)))
    except (TypeError, ValueError):
        log_pt = DEFAULT_LOG_FONT_SIZE
    log_pt = max(MIN_LOG_FONT_SIZE, min(MAX_LOG_FONT_SIZE, log_pt))
    return scale, log_pt


def resolve_ui_font_scale(parent_or_scale):
    """Extract clamped ui_font_scale (%) from an int, config dict, or GTK parent window."""
    if isinstance(parent_or_scale, (int, float)):
        return clamp_font_settings(parent_or_scale)[0]
    if isinstance(parent_or_scale, dict):
        return clamp_font_settings(parent_or_scale.get("ui_font_scale", DEFAULT_UI_FONT_SCALE))[0]
    cur = parent_or_scale
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        cfg = getattr(cur, "cfg", None)
        if isinstance(cfg, dict) and "ui_font_scale" in cfg:
            return clamp_font_settings(cfg.get("ui_font_scale", DEFAULT_UI_FONT_SCALE))[0]
        get_tf = getattr(cur, "get_transient_for", None)
        cur = get_tf() if callable(get_tf) else None
    return DEFAULT_UI_FONT_SCALE


def scale_dialog_size(parent_or_scale, width, height=-1, max_width=1680, max_height=1020):
    """Scale dialog default (width, height) proportionally when ui_font_scale > 100%."""
    scale = resolve_ui_font_scale(parent_or_scale)
    factor = max(1.0, scale / 100.0)
    sw = min(max_width, int(round(width * factor))) if width > 0 else width
    sh = min(max_height, int(round(height * factor))) if height > 0 else height
    return sw, sh


def style_dialog_window(dialog, parent=None):
    """Apply elevated popup styling and dim the parent main window while the dialog is open."""
    if dialog is None:
        return
    if hasattr(dialog, "add_css_class"):
        dialog.add_css_class("dialog-popup")

    owner = parent
    seen = set()
    while owner is not None and id(owner) not in seen:
        seen.add(id(owner))
        if hasattr(owner, "push_modal_scrim") and hasattr(owner, "pop_modal_scrim"):
            break
        get_tf = getattr(owner, "get_transient_for", None)
        owner = get_tf() if callable(get_tf) else None
    else:
        owner = None

    if owner is None or not hasattr(owner, "push_modal_scrim"):
        return

    state = {"active": True}
    owner.push_modal_scrim()

    def _release(*_):
        if state["active"]:
            state["active"] = False
            owner.pop_modal_scrim()
        return False

    if hasattr(dialog, "connect"):
        try:
            dialog.connect("close-request", _release)
        except Exception:
            pass
        try:
            dialog.connect("destroy", _release)
        except Exception:
            pass


def build_css(
    bg_hex="#001b33",
    accent_hex="#00d7ff",
    ui_font_scale=DEFAULT_UI_FONT_SCALE,
    log_font_size=DEFAULT_LOG_FONT_SIZE,
    text_hex=None,
    terminal_style=False,
):
    scale, log_pt = clamp_font_settings(ui_font_scale, log_font_size)
    fg = text_hex or "#f0f4f8"
    term_css = ""
    if terminal_style:
        term_css = f"""
    window, dialog, label, button, entry, textview, popover {{
        font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
    }}
    .card-box, .host-card, button, entry, passwordentry, searchentry, spinbutton, progressbar trough, progressbar progress {{
        border-radius: 2px;
    }}
    .card-box, .host-card {{
        background-color: shade({bg_hex}, 1.08);
        border: 1px solid alpha({accent_hex}, 0.52);
    }}
    button {{
        background-color: shade({bg_hex}, 1.06);
        border: 1px solid alpha({accent_hex}, 0.45);
    }}
    headerbar {{
        border-bottom: 1px solid alpha({accent_hex}, 0.55);
    }}
    .muted {{
        color: alpha({fg}, 0.62);
    }}
    """
    return f"""
    window, dialog {{
        font-size: {scale}%;
    }}
    window, dialog, .background {{
        background-color: {bg_hex};
        color: {fg};
    }}
    window.dialog-popup, window.dialog-popup .background {{
        background-color: shade({bg_hex}, 1.24);
        color: {fg};
    }}
    window.dialog-popup {{
        border: 1px solid alpha({accent_hex}, 0.55);
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.65);
    }}
    window.dialog-popup headerbar {{
        background-color: shade({bg_hex}, 1.08);
        border-bottom: 1px solid alpha({accent_hex}, 0.35);
    }}
    window.dialog-popup .card-box {{
        background-color: shade({bg_hex}, 1.38);
        border: 1px solid alpha({accent_hex}, 0.34);
    }}
    window.dialog-popup notebook > stack {{
        background-color: shade({bg_hex}, 1.24);
    }}
    .modal-scrim {{
        background-color: rgba(0, 0, 0, 0.45);
    }}
    headerbar {{
        background-color: shade({bg_hex}, 0.85);
        background-image: none;
        color: #ffffff;
        border-bottom: 1px solid alpha({accent_hex}, 0.25);
        box-shadow: none;
    }}
    button {{
        background-color: shade({bg_hex}, 1.18);
        background-image: none;
        color: {fg};
        border: 1px solid alpha({accent_hex}, 0.3);
        box-shadow: none;
    }}
    button:hover {{
        background-color: shade({bg_hex}, 1.38);
        border-color: {accent_hex};
    }}
    button:checked, button.toggle:checked {{
        background-color: alpha({accent_hex}, 0.26);
        color: {accent_hex};
        border-color: {accent_hex};
        font-weight: bold;
    }}
    button:checked:hover, button.toggle:checked:hover {{
        background-color: alpha({accent_hex}, 0.36);
        border-color: {accent_hex};
    }}
    button.suggested-action {{
        background-color: alpha({accent_hex}, 0.25);
        color: {accent_hex};
        border-color: {accent_hex};
        font-weight: bold;
    }}
    button.suggested-action:hover {{
        background-color: alpha({accent_hex}, 0.38);
    }}
    /* Dropdown menus & popovers (single clean frame, no double box) */
    popover {{
        background-color: transparent;
        background-image: none;
        border: none;
        box-shadow: none;
        padding: 0;
    }}
    popover > contents {{
        background-color: shade({bg_hex}, 0.92);
        background-image: none;
        color: #f0f4f8;
        border: 1px solid alpha({accent_hex}, 0.45);
        border-radius: 6px;
        padding: 4px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.5);
    }}
    popover scrolledwindow, popover viewport, popover listview {{
        background-color: transparent;
        background-image: none;
        border: none;
    }}
    popover listview row {{
        background-color: transparent;
        color: #f0f4f8;
        border-radius: 4px;
        padding: 4px 8px;
    }}
    popover listview row:hover, popover listview row:selected {{
        background-color: alpha({accent_hex}, 0.22);
        color: {accent_hex};
    }}
    /* Settings Notebook tabs & inputs */
    notebook > header {{
        background-color: shade({bg_hex}, 0.88);
        border-bottom: 1px solid alpha({accent_hex}, 0.25);
    }}
    notebook > header tab {{
        background-color: transparent;
        color: #8fa6bf;
        padding: 6px 14px;
    }}
    notebook > header tab:checked {{
        color: {accent_hex};
        border-bottom: 2px solid {accent_hex};
        font-weight: bold;
    }}
    notebook > stack {{
        background-color: {bg_hex};
    }}
    entry, passwordentry, searchentry, spinbutton, spinbutton text {{
        background-color: shade({bg_hex}, 0.82);
        color: #f0f4f8;
        border: 1px solid alpha({accent_hex}, 0.32);
        caret-color: {accent_hex};
    }}
    entry:focus, passwordentry:focus-within, searchentry:focus-within, spinbutton:focus-within {{
        border-color: {accent_hex};
    }}
    stackswitcher button {{
        background-color: shade({bg_hex}, 1.1);
        background-image: none;
        color: #cbd5e1;
        border: 1px solid alpha({accent_hex}, 0.25);
    }}
    stackswitcher button:checked {{
        background-color: alpha({accent_hex}, 0.22);
        color: {accent_hex};
        font-weight: bold;
    }}
    .card-box {{
        background-color: shade({bg_hex}, 1.18);
        border: 1px solid alpha({accent_hex}, 0.28);
        border-radius: 8px;
        padding: 10px 14px;
    }}
    .host-card {{
        background-color: shade({bg_hex}, 1.32);
        border: 1px solid alpha({accent_hex}, 0.30);
        border-radius: 8px;
        padding: 8px 10px;
    }}
    .host-card:hover {{
        border-color: alpha({accent_hex}, 0.52);
    }}
    .host-mode-pill {{
        background-color: alpha({accent_hex}, 0.16);
        border: 1px solid alpha({accent_hex}, 0.38);
        border-radius: 4px;
        padding: 2px 7px;
        color: {accent_hex};
        font-size: 0.88em;
        font-weight: bold;
    }}
    .table-header-row {{
        padding: 2px 6px 4px 6px;
    }}
    .table-row {{
        padding: 3px 6px;
        border-radius: 5px;
    }}
    .table-row-alt {{
        background-color: rgba(255, 255, 255, 0.038);
    }}
    .table-row:hover {{
        background-color: alpha({accent_hex}, 0.09);
    }}
    .theme-toast {{
        background-color: alpha({accent_hex}, 0.20);
        border: 1px solid alpha({accent_hex}, 0.50);
        border-radius: 6px;
        padding: 2px 8px;
        color: {accent_hex};
        font-weight: bold;
    }}
    .update-banner {{
        background-color: alpha({accent_hex}, 0.16);
        border: 1px solid alpha({accent_hex}, 0.55);
        border-radius: 8px;
        padding: 6px 12px;
    }}
    .section-title {{
        color: {accent_hex};
        font-weight: bold;
        font-size: 1.05em;
    }}
    .muted {{
        color: #8fa6bf;
    }}
    .accent {{
        color: {accent_hex};
        font-weight: bold;
    }}
    .status-ok {{
        color: #4ade80;
        font-weight: bold;
    }}
    .status-warn {{
        color: #facc15;
        font-weight: bold;
    }}
    .status-err {{
        color: #f87171;
        font-weight: bold;
    }}
    .mini-btn {{
        padding: 2px 7px;
        min-height: 22px;
        background-color: shade({bg_hex}, 1.25);
        background-image: none;
        border: 1px solid alpha({accent_hex}, 0.3);
    }}
    button.col-hdr-btn {{
        padding: 0 2px;
        min-height: 0;
        background-color: transparent;
        background-image: none;
        border: none;
        color: #8fa6bf;
    }}
    button.col-hdr-btn:hover {{
        background-color: transparent;
        color: {accent_hex};
    }}
    button.col-hdr-btn.col-hdr-active {{
        color: {accent_hex};
        font-weight: bold;
    }}
    .menu-section-title {{
        color: {accent_hex};
        font-weight: bold;
        font-size: 0.88em;
        letter-spacing: 0.5px;
        padding: 4px 10px 2px 10px;
    }}
    button.menu-item-btn {{
        background-color: transparent;
        background-image: none;
        border: none;
        border-radius: 4px;
        padding: 4px 10px;
        min-height: 24px;
        color: #f0f4f8;
    }}
    button.menu-item-btn:hover {{
        background-color: alpha({accent_hex}, 0.22);
        color: {accent_hex};
    }}
    button.menu-item-btn.status-err {{
        color: #f87171;
    }}
    button.menu-item-btn.status-err:hover {{
        background-color: alpha(#f87171, 0.18);
        color: #fca5a5;
    }}
    paned > separator {{
        min-height: 8px;
        background-color: transparent;
        background-image: none;
    }}
    paned > separator:hover {{
        background-color: alpha({accent_hex}, 0.35);
    }}
    progressbar trough {{
        min-height: 10px;
        border-radius: 5px;
        background-color: shade({bg_hex}, 0.7);
    }}
    progressbar progress {{
        min-height: 10px;
        border-radius: 5px;
        background-color: {accent_hex};
    }}
    progressbar.prog-low progress {{
        background-color: #f87171;
    }}
    progressbar.prog-mid progress {{
        background-color: #facc15;
    }}
    progressbar.prog-high progress {{
        background-color: #4ade80;
    }}
    textview.log-view, textview.log-view text {{
        background-color: shade({bg_hex}, 0.88);
        color: {fg};
        font-family: "Consolas", "Cascadia Mono", monospace;
        font-size: {log_pt}pt;
    }}
    {term_css}
    """

