"""Bring back the previous wallpaper at the next login.

A small shell script is started by the session, before the desktop appears. It does not need
this app, which may be uninstalled or on a network drive by then, and removes itself.
"""
import shlex
from pathlib import Path

from gi.repository import GLib

from . import NAME, desktop

# In memory, readable only by the user, and deleted by the system at logout or shutdown.
TEMPORARY_DIR = Path(GLib.get_user_runtime_dir()) / NAME
SCRIPT = Path(GLib.get_user_data_dir()) / NAME / "restore.sh"
AUTOSTART = Path(GLib.get_user_config_dir()) / "autostart" / f"{NAME}-restore.desktop"


def escape(path):
    """Write a path as a value of a desktop entry."""
    return str(path).replace("\\", "\\\\")


def quote(path):
    """Write a path as an argument of "Exec" in a desktop entry."""
    path = str(path)
    for character in '\\"`$':
        path = path.replace(character, "\\" + character)
    return '"' + escape(path).replace("%", "%%") + '"'


def schedule(state):
    """`state`: see desktop.snapshot(). Raises OSError."""
    def setting(schema, key, value):
        return " ".join(map(shlex.quote, ("gsettings", "set", schema, key, value.print_(False))))

    text = "\n".join((
        "#!/bin/sh",
        "# Written by Pretty Wallpaper: ends a temporary wallpaper. Removes itself.",
        f"case \"$(gsettings get {desktop.SCHEMA} picture-uri)\" in",
        # Another wallpaper that has been set in the meantime is kept.
        f"*{shlex.quote(TEMPORARY_DIR.as_uri() + '/')}*)",
        setting(desktop.SCHEMA, "picture-options", GLib.Variant("s", state["options"])),
        setting(desktop.SCHEMA, "picture-uri", GLib.Variant("s", state["uri"])),
        setting(f"{desktop.SCHEMA}.slideshow", "slideshow-enabled", GLib.Variant("b", state["slideshow"])),
        ";;",
        "esac",
        f"rm -f {shlex.quote(str(AUTOSTART))} {shlex.quote(str(SCRIPT))}",
        ""))
    SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    SCRIPT.write_text(text, "utf-8")

    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.write_text("\n".join((
        "[Desktop Entry]",
        "Type=Application",
        "Name=Pretty Wallpaper: restore wallpaper",
        "Name[de]=Pretty Wallpaper: Hintergrundbild wiederherstellen",
        f"Exec=/bin/sh {quote(SCRIPT)}",
        "OnlyShowIn=X-Cinnamon;",
        "X-GNOME-Autostart-Phase=Initialization",  # before the desktop appears
        "")), "utf-8")


def cancel():
    AUTOSTART.unlink(missing_ok=True)
    SCRIPT.unlink(missing_ok=True)
