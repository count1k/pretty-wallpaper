"""Slideshow: when the next image is due, and the start at the next login."""
import time
from pathlib import Path

from gi.repository import GLib, Gtk, Pango

from . import NAME
from .config import INTERVALS
from .i18n import _, ngettext
from .temporary import escape, quote

AUTOSTART = Path(GLib.get_user_config_dir()) / "autostart" / f"{NAME}-slideshow.desktop"
LAUNCHER = Path(__file__).resolve().parent.parent / NAME
OPTION = "--slideshow"      # start without a window
CHECK = 10_000              # ms
RETRY = 60                  # s, e.g. if a network drive is not available


class Slideshow:
    """The state is part of the settings: "slideshow" is the folder, or empty."""

    def __init__(self, config, on_due):
        self._config = config
        self._on_due = on_due
        self._timer = 0

    @property
    def folder(self):
        return self._config["slideshow"]

    def start(self, folder):
        self._config["slideshow"] = folder
        self._config["slideshow_changed"] = 0   # due immediately
        self.resume()
        self._on_due()

    def resume(self):
        if self.folder and not self._timer:
            self._timer = GLib.timeout_add(CHECK, self._check)

    def stop(self):
        self._config["slideshow"] = ""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def restart_interval(self):
        self._config["slideshow_changed"] = int(time.time())

    def retry_later(self):
        self._config["slideshow_changed"] = int(time.time()) - self._interval() + RETRY

    def _interval(self):
        return self._config["slideshow_interval"] * 60

    def is_due(self):
        # The time of day also counts while the computer is suspended or switched off.
        passed = time.time() - self._config["slideshow_changed"]
        if passed < -RETRY:     # the clock has been changed
            self.restart_interval()
        return passed >= self._interval()

    def _check(self):
        if self.is_due():
            self._on_due()
        return GLib.SOURCE_CONTINUE

    def update_autostart(self):
        """Continue at the next login, but not with temporary wallpapers. Raises OSError."""
        if not self.folder or self._config["temporary"]:
            AUTOSTART.unlink(missing_ok=True)
            return
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART.write_text("\n".join((
            "[Desktop Entry]",
            "Type=Application",
            "Name=Pretty Wallpaper: slideshow",
            "Name[de]=Pretty Wallpaper: Diashow",
            f"Exec={quote(LAUNCHER)} {OPTION}",
            f"TryExec={escape(LAUNCHER)}",      # no error if the app has been uninstalled
            "OnlyShowIn=X-Cinnamon;",
            "X-GNOME-Autostart-Delay=10",       # the panel and network drives need some time
            "")), "utf-8")


def _interval_name(minutes):
    if minutes < 60:
        return ngettext("{} minute", "{} minutes", minutes).format(minutes)
    if minutes < 24 * 60:
        return ngettext("{} hour", "{} hours", minutes // 60).format(minutes // 60)
    return ngettext("{} day", "{} days", minutes // (24 * 60)).format(minutes // (24 * 60))


class SlideshowButton(Gtk.MenuButton):
    """Opens a small form with the interval and a button to start or stop."""

    def __init__(self, config, on_toggle, on_interval):
        super().__init__(tooltip_text=_("Change the wallpaper automatically"))
        content = Gtk.Box(spacing=4)
        content.pack_start(Gtk.Image.new_from_icon_name("media-playback-start-symbolic",
                                                        Gtk.IconSize.BUTTON), False, False, 0)
        content.pack_start(Gtk.Label(label=_("Slideshow")), False, False, 0)
        self.add(content)

        self._source = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, width_chars=36,
                                 max_width_chars=36)
        self.interval = Gtk.ComboBoxText()
        for minutes in INTERVALS:
            self.interval.append(str(minutes), _interval_name(minutes))
        self.interval.set_active_id(str(config["slideshow_interval"]))
        self.interval.connect("changed", lambda combo: on_interval(int(combo.get_active_id())))
        row = Gtk.Box(spacing=12)
        row.pack_start(Gtk.Label(label=_("Interval"), xalign=0), True, True, 0)
        row.pack_end(self.interval, False, False, 0)
        self._hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=36)
        self._hint.get_style_context().add_class("dim-label")
        self.toggle = Gtk.Button()
        self.toggle.connect("clicked", self._on_toggle, on_toggle)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        for widget in (self._source, row, self._hint, self.toggle):
            box.pack_start(widget, False, False, 0)
        box.show_all()
        popover = Gtk.Popover()
        popover.add(box)
        self.set_popover(popover)

    def _on_toggle(self, _button, callback):
        self.get_popover().popdown()
        callback()

    def update(self, running, name, path, can_start, is_temporary):
        """`name`, `path`: folder of the running slideshow, or the one that would be used."""
        self._source.set_text(_("Random images from “{}”").format(name))
        self._source.set_tooltip_text(path)
        self._hint.set_text(
            _("Continues after you close the window, until you log out.") if is_temporary else
            _("Continues after you close the window, and after the next login."))
        self.toggle.set_label(_("Stop") if running else _("Start"))
        self.toggle.set_sensitive(running or can_start)
        for widget, active in ((self, running), (self.toggle, not running)):
            context = widget.get_style_context()
            (context.add_class if active else context.remove_class)("suggested-action")
