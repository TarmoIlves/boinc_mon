#!/usr/bin/env python3
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
from gui.gtk_window import BoincMonitorWindow

class BoincMonitorApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.boinc.terminal.monitor")

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = BoincMonitorWindow(self)
        win.present()

def main():
    app = BoincMonitorApp()
    return app.run(None)

if __name__ == "__main__":
    main()

