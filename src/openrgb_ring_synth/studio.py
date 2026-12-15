"""Single-window desktop shell. Closing this window leaves the engine running."""
import json
from pathlib import Path
import sys
import subprocess
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2, Gio
PUBLIC = Path(__file__).parent / "web/static"

BASE = "http://127.0.0.1:8765/"


def export_to_disk(download, name, window):
    chooser = Gtk.FileChooserNative.new("Export scene", window, Gtk.FileChooserAction.SAVE,
                                        "Export", "Cancel")
    chooser.set_current_name(Path(name).name)
    chooser.set_do_overwrite_confirmation(True)
    if chooser.run() == Gtk.ResponseType.ACCEPT:
        download.set_allow_overwrite(True)
        download.set_destination(Path(chooser.get_filename()).as_uri())
    else:
        download.cancel()
    chooser.destroy()
    return True


def stop_all(app):
    dialog = Gtk.MessageDialog(transient_for=app.get_active_window(), modal=True,
        message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
        text="Stop Ring Synth?")
    dialog.format_secondary_text("Unsaved scene edits will be lost. Closing the window alone keeps the engine running.")
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    answer = dialog.run()
    dialog.destroy()
    if answer == Gtk.ResponseType.OK:
        stop = Path(__file__).resolve().parents[2] / "scripts/stop.sh"
        subprocess.Popen([str(stop)], start_new_session=True)
        app.quit()


def activate(app):
    if app.get_windows():
        app.get_windows()[0].present()
        return
    window = Gtk.ApplicationWindow(application=app, title="OpenRGB Ring Synth")
    window.set_icon_name("openrgb-ring-synth")
    try:
        prefs = json.loads((Path.home()/".config/openrgb-ring-synth/ui.json").read_text())
        width, height = int(prefs["window_width"]), int(prefs["window_height"])
    except (OSError, ValueError, KeyError, TypeError):
        width, height = 1280, 800
    window.set_default_size(width, height)
    action = Gio.SimpleAction.new("stop", None)
    action.connect("activate", lambda *_: stop_all(app))
    app.add_action(action)
    app.set_accels_for_action("app.stop", ["<Control><Shift>q"])
    view = WebKit2.WebView()
    view.get_settings().set_user_agent_with_application_details("RingSynthStudio", "1.0")
    view.get_context().connect("download-started",
        lambda _, d: d.connect("decide-destination", export_to_disk, window))
    window.add(view)
    window.show_all()
    view.load_uri(BASE)


def main():
    if "--check" in sys.argv:
        assert (PUBLIC/"index.html").is_file()
        assert hasattr(WebKit2.WebView, "load_html")
        assert hasattr(Gtk.FileChooserNative, "new")
        print("Ring Synth desktop dependencies available")
        return 0
    app = Gtk.Application(application_id="io.github.cwwjacobs.RingSynth")
    app.connect("activate", activate)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
