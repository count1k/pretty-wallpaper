"""Main window."""
import signal
import sys
import threading
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk

from . import APP_ID, desktop, favorites, files
from .config import WALLPAPER_DIR, Config
from .grid import MAX_SIZE, MIN_SIZE, SIZE_STEP, ImageGrid
from .i18n import _, ngettext
from .imaging import Options
from .renderer import WallpaperRenderer
from .saving import save_copy
from .sidebar import Sidebar

HISTORY_LIMIT = 50


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Pretty Wallpaper", icon_name=APP_ID)
        self.config = Config()
        self.set_default_size(*self.config["window"])
        self.favorites = favorites.Favorites()
        self._folder = None
        self._requested = None      # image that is being turned into a wallpaper
        self._renderer = WallpaperRenderer(WALLPAPER_DIR, self._on_wallpaper_ready,
                                           self._on_wallpaper_error)
        self._going_back = False    # the requested image comes from the history
        self._saved = None          # generated file that has been saved permanently
        self._build()

        self._watch = desktop.watch_wallpaper(self._update_current)
        self._update_current()
        if self._shows_own_wallpaper():
            self._show_current_name()
        folder = self.config["folder"]
        if not folder:
            folder = (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
                      or GLib.get_home_dir())
        self.open_folder(folder)
        self.sidebar.reveal(folder)

    # --- Widgets -------------------------------------------------------------

    def _build(self):
        self.sidebar = Sidebar()
        self.sidebar.connect("folder-selected", lambda _view, folder: self.open_folder(folder))
        self.grid = ImageGrid(self.favorites)
        self.grid.connect("heart-clicked", lambda _view, path: self._toggle_favorite(path))
        self.grid.connect("image-chosen", lambda _view, path: self.choose(path))
        self.grid.connect("zoom", lambda _view, steps: self._zoom(steps))

        self._message = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, margin=24)
        self._message.get_style_context().add_class("dim-label")
        self._stack = Gtk.Stack()
        self._stack.add_named(self._scrolled(self.grid), "grid")
        self._stack.add_named(self._message, "message")

        paned = Gtk.Paned(position=230)
        paned.pack1(self._scrolled(self.sidebar), False, False)
        paned.pack2(self._stack, True, False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(self._build_toolbar(), False, False, 0)
        box.pack_start(self._build_error_bar(), False, False, 0)
        box.pack_start(paned, True, True, 0)
        box.pack_start(self._build_status_bar(), False, False, 0)
        self.add(box)
        box.show_all()
        self._update_color_button()

        self.connect("key-press-event", self._on_key_press)
        self.connect("delete-event", self._on_delete)

    @staticmethod
    def _scrolled(child):
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(child)
        return scrolled

    def _build_toolbar(self):
        bar = Gtk.Box(spacing=8, margin=8)

        button = Gtk.MenuButton(label=_("Image options"), popover=self._build_options())
        button.set_tooltip_text(_("Appearance of the wallpaper"))
        bar.pack_start(button, False, False, 0)

        self.size = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, MIN_SIZE, MAX_SIZE, SIZE_STEP)
        self.size.set_draw_value(False)
        self.size.set_size_request(180, -1)
        self.size.set_tooltip_text(_("Thumbnail size (Ctrl + mouse wheel)"))
        self.size.connect("value-changed", self._on_size_changed)
        self.size.set_value(self.config["thumbnail_size"])
        self.grid.set_size(int(self.size.get_value()))
        bar.pack_end(self.size, False, False, 0)
        bar.pack_end(Gtk.Image(icon_name="image-x-generic-symbolic"), False, False, 0)
        return bar

    def _build_options(self):
        grid = Gtk.Grid(row_spacing=10, column_spacing=24, margin=12)
        self.switches = {}
        red, green, blue = (value / 255 for value in self.config["color"])
        self.color = Gtk.ColorButton(rgba=Gdk.RGBA(red, green, blue, 1), halign=Gtk.Align.END,
                                     title=_("Background color"))
        self.color.connect("color-set", self._on_option_changed)

        def add_row(text, widget, tooltip=None):
            row = len(grid.get_children()) // 2
            label = Gtk.Label(label=text, use_underline=True, mnemonic_widget=widget, xalign=0,
                              hexpand=True, tooltip_text=tooltip)
            widget.set_tooltip_text(tooltip)
            grid.attach(label, 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
            return label

        for name, text, tooltip in (
                ("blur", _("_Blurred background"), None),
                ("shadow", _("_Shadow"), None),
                ("avoid_panel", _("Keep _panel clear"),
                 _("Shrink images that would be covered by the panel, unless it hides automatically")),
                ("enlarge", _("_Enlarge small images"),
                 _("Enlarge up to twice the size, sharpen edges and smooth noise")),
                ("grayscale", _("Black and _white"), None)):
            switch = Gtk.Switch(active=self.config[name], halign=Gtk.Align.END)
            switch.connect("notify::active", self._on_option_changed)
            self.switches[name] = switch
            add_row(text, switch, tooltip)
            if name == "blur":
                self._color_label = add_row(_("Background _color"), self.color)

        popover = Gtk.Popover()
        popover.add(grid)
        # An open popover would swallow the first click in the color dialog.
        self.color.connect("clicked", lambda _button: popover.popdown())
        grid.show_all()
        return popover

    def _build_error_bar(self):
        self._error = Gtk.InfoBar(message_type=Gtk.MessageType.ERROR, show_close_button=True,
                                  no_show_all=True)
        self._error_label = Gtk.Label(wrap=True, xalign=0, visible=True)
        self._error.get_content_area().add(self._error_label)
        self._error.connect("response", lambda bar, _response: bar.hide())
        return self._error

    def _build_status_bar(self):
        bar = Gtk.Box(spacing=8, margin_start=8, margin_end=8, margin_top=4, margin_bottom=4)
        self._folder_label = Gtk.Label(ellipsize=1, xalign=0)  # Pango.EllipsizeMode.START
        self._status_label = Gtk.Label(ellipsize=2)            # Pango.EllipsizeMode.MIDDLE
        self._spinner = Gtk.Spinner()
        self.save_button = Gtk.Button(label=_("Save permanently"), sensitive=False)
        self.save_button.set_tooltip_text(
            _("Save the current wallpaper in your pictures folder (Ctrl + S)"))
        self.save_button.connect("clicked", lambda _button: self.save_permanently())
        bar.pack_end(self.save_button, False, False, 0)
        self.back_button = Gtk.Button(
            label=_("Back"), sensitive=False, always_show_image=True,
            image=Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        self.back_button.set_tooltip_text(_("Back to the previous wallpaper (Alt + Left)"))
        self.back_button.connect("clicked", lambda _button: self.go_back())
        bar.pack_end(self.back_button, False, False, 0)
        bar.pack_start(self._folder_label, True, True, 0)
        bar.pack_end(self._status_label, False, False, 0)
        bar.pack_end(self._spinner, False, False, 0)
        return bar

    # --- Folder --------------------------------------------------------------

    def open_folder(self, folder):
        self._folder = folder
        is_favorites = folder == favorites.FOLDER
        paths = list(self.favorites) if is_favorites else []
        name = _("Favorites") if is_favorites else GLib.filename_display_name(folder)
        self._folder_label.set_text(name)
        self.grid.set_images([])
        self._show_message(_("Loading…"))

        def work():
            try:
                result = files.find_images(paths) if is_favorites else files.list_images(folder)
            except OSError as error:
                result = error
            GLib.idle_add(done, result)

        def done(result):
            if folder != self._folder:
                return GLib.SOURCE_REMOVE  # another folder was opened in the meantime
            if isinstance(result, OSError):
                self._show_message(_("This folder cannot be opened.") + f"\n{result.strerror}")
            elif not result and is_favorites:
                self._show_message(
                    _("None of your favorites can be found at the moment.") if paths else
                    _("No favorites yet. Click the heart on an image to add it."))
            elif not result:
                self._show_message(_("There are no images in this folder."))
            else:
                count = ngettext("{} image", "{} images", len(result)).format(len(result))
                missing = len(paths) - len(result) if is_favorites else 0
                if missing:
                    count += "  ·  " + _("{} not available").format(missing)
                self._folder_label.set_text(f"{name}  ·  {count}")
                self.grid.set_images(result)
                self._stack.set_visible_child_name("grid")
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    def _toggle_favorite(self, path):
        # In the favorites folder, the image stays visible until the folder is opened again:
        # a click by mistake can be undone.
        try:
            self.favorites.toggle(path)
        except OSError as error:
            self._show_error(_("The favorites could not be saved."), str(error))
        self.grid.queue_draw()

    def _show_message(self, text):
        self._message.set_text(text)
        self._stack.set_visible_child_name("message")

    # --- Wallpaper -----------------------------------------------------------

    def _options(self):
        rgba = self.color.get_rgba()
        switches = {name: switch.get_active() for name, switch in self.switches.items()}
        del switches["avoid_panel"]  # depends on the desktop, see choose()
        color = tuple(round(value * 255) for value in (rgba.red, rgba.green, rgba.blue))
        return Options(**switches, color=color)

    def choose(self, path):
        self._going_back = False
        self._request(path)

    def _request(self, path):
        self._requested = path
        self._error.hide()
        self._status_label.set_text(_("Creating wallpaper…"))
        self._spinner.start()
        self._update_current()
        margins = desktop.panel_margins() if self.switches["avoid_panel"].get_active() else (0, 0, 0, 0)
        self._renderer.request(path, self._options(), margins)

    def _shows_own_wallpaper(self):
        """False if the wallpaper has been changed by another program since."""
        output = self.config["output"]
        return bool(output) and desktop.current_wallpaper_uri() == Path(output).as_uri()

    def _update_current(self):
        """Update everything that depends on whether the wallpaper comes from this app."""
        own = self._shows_own_wallpaper()
        self.grid.set_current(self.config["source"] if own else None)
        self.save_button.set_sensitive(
            own and not self._requested and self._saved != self.config["output"])
        self.back_button.set_sensitive(bool(self.config["history"] or self._requested))
        if not own and not self._requested:
            self._status_label.set_text("")

    def _show_current_name(self):
        self._status_label.set_text(
            _("Wallpaper: {}").format(GLib.filename_display_basename(self.config["source"])))

    def _remember_current(self, new_source):
        """Add the wallpaper that is about to be replaced to the history."""
        history, source = self.config["history"], self.config["source"]
        own = self._shows_own_wallpaper()
        if own and source == new_source:
            return  # just other options
        if source:
            history.append({"source": source})
        if not own:
            state = desktop.snapshot()
            # A leftover of this app would be deleted now and cannot be restored.
            if state["uri"] and not state["uri"].startswith(WALLPAPER_DIR.as_uri() + "/"):
                history.append(state)
        del history[:-HISTORY_LIMIT]

    def go_back(self):
        """Return to the previous image. The current options apply, they are not part of the history."""
        if not self.back_button.get_sensitive():
            return
        self._error.hide()
        shown = self.config["source"] if self._shows_own_wallpaper() else None
        if self._requested and not self._going_back and self._requested != shown:
            self._stop_request()  # the new wallpaper is not visible yet: just keep the current one
            return
        if not self.config["history"]:
            return
        entry = self.config["history"].pop()
        self.config.save()
        if "source" in entry:
            self._going_back = True
            self._request(entry["source"])
            return
        self._stop_request()
        file = Gio.File.new_for_uri(entry["uri"])
        if file.get_path() and not file.query_exists():
            self._show_error(_("The previous wallpaper no longer exists."), file.get_path())
            return
        self.config["source"] = self.config["output"] = ""
        self.config.save()
        desktop.restore(entry)
        self._renderer.keep_only()
        self._update_current()

    def _stop_request(self):
        self._renderer.cancel()
        self._requested = None
        self._going_back = False
        self._spinner.stop()
        self._update_current()
        if self._shows_own_wallpaper():
            self._show_current_name()

    def save_permanently(self):
        if not self.save_button.get_sensitive():
            return
        self._error.hide()
        output, stem = self.config["output"], Path(self.config["source"]).stem
        try:
            file = open(output, "rb")  # stays readable, even if the next wallpaper replaces it
        except OSError as error:
            self._show_error(_("The wallpaper could not be saved."), str(error))
            return
        self._saved = output
        self._update_current()

        def work():
            try:
                with file:
                    result = save_copy(file, stem)
            except OSError as error:
                result = error
            GLib.idle_add(done, result)

        def done(result):
            if isinstance(result, OSError):
                if self._saved == output:
                    self._saved = None
                self._update_current()
                self._show_error(_("The wallpaper could not be saved."), str(result))
            elif not self._requested:
                folder, home = str(result.parent), GLib.get_home_dir()
                if folder.startswith(home + "/"):
                    folder = "~" + folder[len(home):]
                self._status_label.set_text(
                    _("Saved in {}").format(GLib.filename_display_name(folder)))
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work).start()  # not a daemon: finish even if the window is closed

    def _on_option_changed(self, *_args):
        self._update_color_button()
        for name, switch in self.switches.items():
            self.config[name] = switch.get_active()
        self.config["color"] = list(self._options().color)
        self.config.save()
        # Never replace a wallpaper that does not come from this app.
        if self._requested:
            self._request(self._requested)
        elif self._shows_own_wallpaper():
            self.choose(self.config["source"])

    def _update_color_button(self):
        for widget in (self.color, self._color_label):
            widget.set_sensitive(not self.switches["blur"].get_active())

    def _on_wallpaper_ready(self, source, output):
        self._requested = None
        self._spinner.stop()
        if not self._going_back:
            self._remember_current(source)
        self._going_back = False
        desktop.set_wallpaper(output)
        self._renderer.keep_only(output)
        self.config["source"], self.config["output"] = source, str(output)
        self.config.save()
        self._update_current()
        self._show_current_name()

    def _on_wallpaper_error(self, source, message):
        self._stop_request()
        name = GLib.filename_display_basename(source)
        self._show_error(_("Could not create the wallpaper from “{}”.").format(name), message)

    def _show_error(self, title, message):
        self._error_label.set_text(f"{title}\n{message}")
        self._error.show()

    # --- Other events --------------------------------------------------------

    def _on_size_changed(self, scale):
        size = round(scale.get_value() / SIZE_STEP) * SIZE_STEP
        if size != self.config["thumbnail_size"]:
            self.config["thumbnail_size"] = size
            self.grid.set_size(size)

    def _zoom(self, steps):
        self.size.set_value(self.config["thumbnail_size"] + steps * SIZE_STEP)

    def _on_key_press(self, _window, event):
        if event.keyval == Gdk.KEY_F5:
            self.open_folder(self._folder)
            return Gdk.EVENT_STOP
        if event.keyval == Gdk.KEY_Left and event.state & Gdk.ModifierType.MOD1_MASK:
            self.go_back()
            return Gdk.EVENT_STOP
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            if event.keyval in (Gdk.KEY_s, Gdk.KEY_S):
                self.save_permanently()
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_d, Gdk.KEY_D) and self.grid.selected_image():
                self._toggle_favorite(self.grid.selected_image())
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self._zoom(1)
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self._zoom(-1)
                return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _on_delete(self, *_args):
        self.config["folder"] = self._folder
        if not self.is_maximized():
            self.config["window"] = list(self.get_size())
        self.config.save()
        return Gdk.EVENT_PROPAGATE


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_activate(self):
        window = self.get_active_window()
        if not window:
            if not desktop.is_supported():
                dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR,
                                           buttons=Gtk.ButtonsType.CLOSE,
                                           text=_("Pretty Wallpaper needs the Cinnamon desktop."))
                dialog.run()
                dialog.destroy()
                return
            window = Window(self)
        window.present()


def main():
    GLib.set_prgname(APP_ID)  # lets the panel match the window to its menu entry
    GLib.set_application_name("Pretty Wallpaper")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    return App().run(sys.argv)
