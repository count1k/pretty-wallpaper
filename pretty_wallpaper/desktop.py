"""Everything that depends on the desktop (Cinnamon, X11)."""
import re
import subprocess

from gi.repository import Gdk, Gio

SCHEMA = "org.cinnamon.desktop.background"


def is_supported():
    # Gio.Settings would abort the whole process if the schema were missing.
    source = Gio.SettingsSchemaSource.get_default()
    return source is not None and source.lookup(SCHEMA, True) is not None


def primary_screen_size():
    out = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, check=True).stdout
    geometry = r"(\d+)x(\d+)\+\d+\+\d+"
    match = (re.search(rf"^\S+ connected primary {geometry}", out, re.M)
             or re.search(rf"^\S+ connected {geometry}", out, re.M))
    if not match:
        raise RuntimeError("xrandr: no active screen found")
    return int(match[1]), int(match[2])


def _primary_monitor():
    display = Gdk.Display.get_default()
    return display.get_primary_monitor() or display.get_monitor(0)


def primary_monitor_size():
    """Size in the units of GTK, for layout. Main thread only."""
    monitor = _primary_monitor()
    geometry = monitor and monitor.get_geometry()
    return (geometry.width, geometry.height) if geometry and geometry.width else (16, 9)


def panel_margins(centered=False):
    """Space taken by panels on the main screen: left, top, right, bottom, as fractions of its size.

    `centered` adds the same space on the opposite side, for an image in the center of the screen.
    Cinnamon reserves no space for panels that hide automatically. Main thread only.
    """
    monitor = _primary_monitor()
    if not monitor:
        return 0, 0, 0, 0
    screen, free = monitor.get_geometry(), monitor.get_workarea()
    if not screen.width or not screen.height:
        return 0, 0, 0, 0
    margins = ((free.x - screen.x) / screen.width,
               (free.y - screen.y) / screen.height,
               (screen.x + screen.width - free.x - free.width) / screen.width,
               (screen.y + screen.height - free.y - free.height) / screen.height)
    # Nonsense values, e.g. while screens are being reconfigured, must not break the image.
    if not all(0 <= margin < 0.4 for margin in margins):
        return 0, 0, 0, 0
    if centered:
        horizontal, vertical = max(margins[0::2]), max(margins[1::2])
        return horizontal, vertical, horizontal, vertical
    return margins


def current_wallpaper_uri():
    return Gio.Settings.new(SCHEMA).get_string("picture-uri")


def watch_wallpaper(callback):
    """Call `callback()` whenever any program changes the wallpaper. Keep the returned object."""
    settings = Gio.Settings.new(SCHEMA)
    settings.connect("changed::picture-uri", lambda *_args: callback())
    settings.get_string("picture-uri")  # changes are only reported after the first reading
    return settings


def set_wallpaper(path):
    # A running slideshow would replace the new wallpaper.
    restore({"uri": path.as_uri(), "options": "zoom", "slideshow": False})


def snapshot():
    """Return the current wallpaper settings, for restore()."""
    settings = Gio.Settings.new(SCHEMA)
    return {"uri": settings.get_string("picture-uri"),
            "options": settings.get_string("picture-options"),
            "slideshow": Gio.Settings.new(f"{SCHEMA}.slideshow").get_boolean("slideshow-enabled")}


def default_wallpaper():
    """Return the wallpaper of a new Linux Mint installation, for restore()."""
    settings = Gio.Settings.new(SCHEMA)
    return {"uri": settings.get_default_value("picture-uri").get_string(),
            "options": settings.get_default_value("picture-options").get_string(),
            "slideshow": False}


def restore(state):
    slideshow = Gio.Settings.new(f"{SCHEMA}.slideshow")
    if not state["slideshow"]:
        slideshow.set_boolean("slideshow-enabled", False)
    settings = Gio.Settings.new(SCHEMA)
    settings.set_string("picture-options", state["options"])
    settings.set_string("picture-uri", state["uri"])
    if state["slideshow"]:
        slideshow.set_boolean("slideshow-enabled", True)
    Gio.Settings.sync()
