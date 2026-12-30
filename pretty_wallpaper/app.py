"""Main window."""
import os
import signal
import sys
import threading
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from . import APP_ID, desktop, favorites, files, temporary
from .config import WALLPAPER_DIR, Config
from .grid import MAX_SIZE, MIN_SIZE, SIZE_STEP, ImageGrid
from .help import HelpWindow, about_dialog
from .i18n import _, ngettext
from .imaging import Options
from .panel import Panel
from .renderer import WallpaperRenderer
from .saving import save_copy
from .shuffle import Shuffle
from .sidebar import Sidebar
from .slideshow import OPTION, Slideshow, SlideshowButton


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Pretty Wallpaper", icon_name=APP_ID)
        self.config = Config()
        self.set_default_size(*self.config["window"])
        self.favorites = favorites.Favorites()
        self.favorite_folders = favorites.Favorites(favorites.FOLDERS_FILE)
        self._folder = None
        self._shuffle = Shuffle()
        self._requested = None      # image that is being turned into a wallpaper
        self._renderer = WallpaperRenderer((WALLPAPER_DIR, temporary.TEMPORARY_DIR),
                                           self._on_wallpaper_ready, self._on_wallpaper_error)
        self._help = None
        self.closing = False        # hidden, and waiting for the requested wallpaper
        self._saved = None          # generated file that has been saved permanently
        self.background = False     # hidden, because only the slideshow is running
        self.slideshow = Slideshow(self.config, self._next_slide)
        self._slide = None          # requested image, if the slideshow has chosen it
        self._listing = None        # identifies the current search for the next slide
        self._build()

        self._watch = desktop.watch_wallpaper(self._on_wallpaper_changed)
        self._on_wallpaper_changed()
        error = self.favorites.error or self.favorite_folders.error
        if error:
            self._show_error(_("The favorites could not be read."), str(error))
        folder = self.config["folder"]
        if not folder:
            folder = (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
                      or GLib.get_home_dir())
        self.open_folder(folder)
        self.sidebar.reveal(folder)
        self.slideshow.resume()
        self._update_autostart()  # the app may have been moved, or the settings are gone
        self.connect("destroy", self._on_destroy)

    # --- Widgets -------------------------------------------------------------

    def _build(self):
        # Not before a folder is selected, see Sidebar.show_folder().
        self.sidebar = Sidebar(self.favorite_folders, can_focus=False)
        self.sidebar.connect("folder-selected", lambda _view, folder: self.open_folder(folder))
        self.sidebar.connect("heart-clicked", lambda _view, path: self._toggle_favorite_folder(path))
        self.grid = ImageGrid(self.favorites)
        self.grid.connect("heart-clicked", lambda _view, path: self._toggle_favorite(path))
        self.grid.connect("folder-clicked", lambda _view, path: self.show_in_folder(path))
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

        self.panel = Panel(self.config)
        self.panel.connect("options-changed", self._on_options_changed)
        self.panel.connect("back-clicked", lambda _panel: self.go_back())
        self.panel.connect("restore-clicked", lambda _panel: self.restore_original())
        self.panel.connect("save-clicked", lambda _panel: self.save_permanently())
        columns = Gtk.Box()
        columns.pack_start(paned, True, True, 0)
        columns.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        columns.pack_start(self.panel, False, False, 0)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(self._build_error_bar(), False, False, 0)
        box.pack_start(columns, True, True, 0)
        box.pack_start(Gtk.Separator(), False, False, 0)
        box.pack_start(self._build_status_bar(), False, False, 0)
        self.add(box)
        box.show_all()

        self.connect("key-press-event", self._on_key_press)
        self.connect("delete-event", self._on_delete)

    @staticmethod
    def _scrolled(child):
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(child)
        return scrolled

    def _build_error_bar(self):
        self._error = Gtk.InfoBar(message_type=Gtk.MessageType.ERROR, show_close_button=True,
                                  no_show_all=True)
        self._error_label = Gtk.Label(wrap=True, xalign=0, visible=True)
        self._error.get_content_area().add(self._error_label)
        self._error.connect("response", lambda bar, _response: bar.hide())
        return self._error

    def _build_status_bar(self):
        bar = Gtk.Box(spacing=8, margin_start=8, margin_end=8, margin_top=4, margin_bottom=4)
        self._folder_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.START, xalign=0)
        bar.pack_start(self._folder_label, True, True, 0)

        self.size = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, MIN_SIZE, MAX_SIZE, SIZE_STEP)
        self.size.set_draw_value(False)
        self.size.set_size_request(180, -1)
        self.size.set_tooltip_text(_("Thumbnail size (Ctrl + mouse wheel)"))
        self.size.connect("value-changed", self._on_size_changed)
        self.size.set_value(self.config["thumbnail_size"])
        self.grid.set_size(int(self.size.get_value()))
        menu = Gtk.Menu()
        for text, action in ((_("Help"), self.show_help), (_("About"), self.show_about)):
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _item, action=action: action())
            menu.append(item)
        menu.show_all()
        button = Gtk.MenuButton(popup=menu, direction=Gtk.ArrowType.UP, relief=Gtk.ReliefStyle.NONE,
                                image=Gtk.Image(icon_name="open-menu-symbolic"),
                                tooltip_text=_("Help") + " (F1)")
        bar.pack_end(button, False, False, 0)
        bar.pack_end(self.size, False, False, 0)
        bar.pack_end(Gtk.Image(icon_name="image-x-generic-symbolic"), False, False, 0)
        self.random_button = Gtk.Button(
            label=_("Random image"), always_show_image=True,
            image=Gtk.Image.new_from_icon_name("media-playlist-shuffle-symbolic", Gtk.IconSize.BUTTON),
            tooltip_text=_("Set a random image from this folder as wallpaper (Ctrl + R)"))
        self.random_button.connect("clicked", lambda _button: self.choose_random())
        self.slideshow_button = SlideshowButton(self.config, self.toggle_slideshow,
                                                self._on_interval_changed)
        buttons = Gtk.Box(spacing=8, margin_end=16)
        buttons.pack_start(self.random_button, False, False, 0)
        buttons.pack_start(self.slideshow_button, False, False, 0)
        bar.pack_end(buttons, False, False, 0)
        return bar

    def show_help(self):
        if not self._help:
            self._help = HelpWindow(self)
            self._help.connect("destroy", self._on_help_closed)
        self._help.present()

    def _on_help_closed(self, _window):
        self._help = None

    def show_about(self):
        about_dialog(self).present()

    # --- Folder --------------------------------------------------------------

    def open_folder(self, folder, select=None):
        """Show the images of a folder. `select`: path of the image that will be selected."""
        self._folder = folder
        is_favorites = folder == favorites.FOLDER
        self.grid.show_folder_symbol = is_favorites
        self.random_button.set_sensitive(False)
        paths = list(self.favorites) if is_favorites else []
        name = self._folder_name(folder)
        self._folder_label.set_text(name)
        self.grid.set_images([])
        self._update_slideshow()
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
                    _("No favorite images yet. Click the heart on an image to add it."))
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
                self.random_button.set_sensitive(True)
                self._update_slideshow()
                if select:
                    self.grid.select(select)
                    self.grid.grab_focus()
            if not self.sidebar.get_can_focus():
                self.grid.grab_focus()
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _folder_name(folder):
        return _("Favorites") if folder == favorites.FOLDER else GLib.filename_display_name(folder)

    def show_in_folder(self, path):
        """Open the folder of an image, here and in the tree."""
        folder = os.path.dirname(path)
        self.sidebar.show_folder(folder)
        self.open_folder(folder, select=path)

    def _toggle_favorite(self, path):
        # In the favorites folder, the image stays visible until the folder is opened again:
        # a click by mistake can be undone.
        try:
            self.favorites.toggle(path)
        except OSError as error:
            self._show_error(_("The favorites could not be saved."), str(error))
        self.grid.queue_draw()

    def _toggle_favorite_folder(self, path):
        try:
            self.favorite_folders.toggle(path)
        except OSError as error:
            self._show_error(_("The favorites could not be saved."), str(error))
        self.sidebar.update_favorites()

    def _show_message(self, text):
        self._message.set_text(text)
        self._stack.set_visible_child_name("message")

    # --- Wallpaper -----------------------------------------------------------

    def choose(self, path, is_slide=False):
        self._requested = path
        self._slide = path if is_slide else None
        if not is_slide:
            self._error.hide()
        self.panel.set_busy(True)
        self._update_current()
        values = self.panel.values()
        mode = values.pop("avoid_panel")
        margins = (0, 0, 0, 0) if mode == "no" else desktop.panel_margins(mode == "centered")
        values["color"] = tuple(values["color"])
        folder = temporary.TEMPORARY_DIR if values.pop("temporary") else WALLPAPER_DIR
        self._renderer.request(folder, path, Options(**values), margins)

    def choose_random(self):
        """Choose one of the images that are shown at the moment."""
        current = self._requested or (self.config["source"] if self._shows_own_wallpaper() else None)
        path = self._shuffle.pick((image.path for image in self.grid.images), current)
        if path:
            self.grid.select(path)
            self.choose(path)

    # --- Slideshow -----------------------------------------------------------

    def toggle_slideshow(self):
        if self.slideshow.folder:
            self._stop_slideshow()
            return
        self._listing = None
        self.slideshow.start(self._folder)
        self.config.save()
        self._update_autostart()
        self._update_slideshow()

    def _stop_slideshow(self):
        """Also called if the wallpaper does not come from this app any more."""
        if not self.slideshow.folder:
            return
        self.slideshow.stop()
        self._listing = None    # a folder on a network drive may block for a long time
        if self._slide:
            self._stop_request()
        self.config.save()
        self._update_autostart()
        self._update_slideshow()
        if self.background:     # nothing left to do
            GLib.idle_add(self.destroy)

    def _on_interval_changed(self, minutes):
        self.config["slideshow_interval"] = minutes
        self.config.save()

    def _update_autostart(self):
        try:
            self.slideshow.update_autostart()
        except OSError as error:
            self._show_error(_("The slideshow cannot continue after the next login."), str(error))

    def _update_slideshow(self):
        running = self.slideshow.folder
        path = self._folder_name(running or self._folder or "")
        self.slideshow_button.update(bool(running), os.path.basename(path) or path, path,
                                     bool(self.grid.images), self.config["temporary"])

    def _next_slide(self):
        """Look for the next image. New files are included, and the folder may be unavailable."""
        if self._requested or self._listing:
            return
        self._listing = number = object()
        folder = self.slideshow.folder
        paths = list(self.favorites) if folder == favorites.FOLDER else None

        def work():
            try:
                result = files.list_images(folder) if paths is None else files.find_images(paths)
            except OSError:
                result = []
            GLib.idle_add(done, result)

        def done(images):
            if number is not self._listing:
                return GLib.SOURCE_REMOVE  # stopped in the meantime
            self._listing = None
            if self._requested or not self.slideshow.is_due():
                return GLib.SOURCE_REMOVE  # the user has chosen an image in the meantime
            current = self.config["source"] if self._shows_own_wallpaper() else None
            path = self._shuffle.pick((image.path for image in images), current)
            if path:
                self.choose(path, is_slide=True)
            elif images:    # there is only this one
                self.slideshow.restart_interval()
                self.config.save()
            else:
                self.slideshow.retry_later()
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    # --- Current wallpaper ---------------------------------------------------

    def _shows_own_wallpaper(self):
        """False if the wallpaper has been changed by another program since."""
        output = self.config["output"]
        return bool(output) and desktop.current_wallpaper_uri() == Path(output).as_uri()

    def _on_wallpaper_changed(self):
        """Called for every change, by this app or by another program."""
        if not self._is_generated(desktop.current_wallpaper_uri()):
            if self.config["output"]:
                # Another program has replaced the wallpaper of this app: "Back" returns to it.
                self.config["previous"] = {"source": self.config["source"]}
            self._stop_slideshow()
        self._update_current()

    def _update_current(self):
        """Update everything that shows the current wallpaper or depends on where it comes from."""
        own = self._shows_own_wallpaper()
        self.grid.set_current(self.config["source"] if own else None)
        self.panel.save_button.set_sensitive(
            own and not self._requested and self._saved != self.config["output"])
        previous = self.config["previous"]
        self.panel.back_button.set_sensitive(
            bool(self._requested or (previous and previous != self._current_entry())))
        uri = desktop.current_wallpaper_uri()
        self.panel.show_wallpaper(uri, GLib.filename_display_basename(self.config["source"]) if own
                                  else self._name_of(uri))
        after = self._wallpaper_after_restart()["uri"] if self.config["temporary"] else None
        self.panel.show_after_restart(after, self._name_of(after) if after else "")

    @staticmethod
    def _name_of(uri):
        path = Gio.File.new_for_uri(uri).get_path()
        return GLib.filename_display_basename(path) if path else ""

    @staticmethod
    def _is_generated(uri):
        return any(uri.startswith(folder.as_uri() + "/")
                   for folder in (WALLPAPER_DIR, temporary.TEMPORARY_DIR))

    def _wallpaper_after_restart(self):
        """In temporary mode: the last wallpaper that does not come from this app."""
        state = desktop.snapshot()
        if state["uri"] and not self._is_generated(state["uri"]):
            return state
        foreign = self.config["foreign"]
        if foreign and Gio.File.new_for_uri(foreign["uri"]).query_exists():
            return foreign
        return desktop.default_wallpaper()

    def _current_entry(self):
        """Describe the current wallpaper for "previous", see Config. Empty if it cannot return."""
        if self._shows_own_wallpaper():
            return {"source": self.config["source"]}
        state = desktop.snapshot()
        # A leftover of this app will be deleted with the next wallpaper.
        return state if state["uri"] and not self._is_generated(state["uri"]) else {}

    def _remember_current(self, new_source=None):
        """Call this before another wallpaper is set."""
        entry = self._current_entry()
        if not entry or entry == {"source": new_source}:
            return  # in the second case, only the options are different
        self.config["previous"] = entry
        if "uri" in entry:
            self.config["foreign"] = entry

    def go_back(self):
        """Exchange the current and the previous wallpaper. The current options apply."""
        if not self.panel.back_button.get_sensitive():
            return
        self.grid.stop_timer()
        self._error.hide()
        shown = self.config["source"] if self._shows_own_wallpaper() else None
        if self._requested and self._requested != shown:
            self._stop_request()  # the new wallpaper is not visible yet: just keep the current one
            self.slideshow.restart_interval()
            return
        previous = self.config["previous"]
        if not previous:
            return
        if "source" in previous:
            self.choose(previous["source"])  # afterwards, the current one is the previous one
            return
        self._restore(previous)

    def restore_original(self):
        """In temporary mode: do now what would happen at the next login."""
        self.grid.stop_timer()
        self._error.hide()
        self._restore(self._wallpaper_after_restart())

    def _restore(self, entry):
        """Set a wallpaper that does not come from this app. `entry`: see desktop.snapshot()."""
        self._stop_request()
        self._stop_slideshow()
        if entry == desktop.snapshot():
            return
        file = Gio.File.new_for_uri(entry["uri"])
        if file.get_path() and not file.query_exists():
            self._show_error(_("The previous wallpaper no longer exists."), file.get_path())
            return
        self._remember_current()
        self.config["source"] = self.config["output"] = ""
        self.config.save()
        desktop.restore(entry)
        temporary.cancel()
        self._renderer.keep_only()
        self._update_current()

    def _stop_request(self):
        self._renderer.cancel()
        self._requested = self._slide = None
        self.panel.set_busy(False)
        self._update_current()

    def save_permanently(self):
        if not self.panel.save_button.get_sensitive():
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
                self.panel.set_note(
                    _("Saved in {}").format(GLib.filename_display_name(folder)))
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work).start()  # not a daemon: finish even if the window is closed

    def _on_options_changed(self, _panel):
        values = self.panel.values()
        is_temporary = values.pop("temporary")
        if is_temporary != self.config["temporary"]:
            self._set_temporary(is_temporary)
            self._update_autostart()
            self._update_slideshow()
        own_source = self.config["source"] if self._shows_own_wallpaper() else None
        changed = any(self.config[name] != value for name, value in values.items())
        for name, value in values.items():
            self.config[name] = value
        self.config.save()
        # Never replace a wallpaper that does not come from this app.
        if self._requested:
            self.choose(self._requested, is_slide=self._requested == self._slide)
        elif own_source and changed:
            self.choose(own_source)
        else:
            self._update_current()

    def _set_temporary(self, is_temporary):
        """Switch the mode and move the current wallpaper, at once: the setting always fits to it."""
        slideshow = self.slideshow.folder
        if not self._shows_own_wallpaper():
            self.config.set_temporary(is_temporary)
            self.config["slideshow"] = slideshow
            return
        source, old = self.config["source"], self.config["output"]
        output = None
        try:
            output = self._renderer.copy(
                old, temporary.TEMPORARY_DIR if is_temporary else WALLPAPER_DIR)
            if is_temporary:
                temporary.schedule(self._wallpaper_after_restart())
        except OSError as error:
            if output:
                output.unlink(missing_ok=True)
            self.panel.reset_switch("temporary", not is_temporary)
            self._show_error(_("The wallpaper could not be saved."), str(error))
            return
        desktop.set_wallpaper(output)
        if not is_temporary:
            temporary.cancel()
        self.config.set_temporary(is_temporary)
        self.config["slideshow"] = slideshow
        self.config["source"], self.config["output"] = source, str(output)
        self.config.save()
        if self._saved == old:
            self._saved = str(output)
        self._renderer.keep_only(output)

    def _on_wallpaper_ready(self, source, output):
        self._requested = None
        self.panel.set_busy(False)
        is_temporary = output.parent == temporary.TEMPORARY_DIR
        if is_temporary:
            try:
                temporary.schedule(self._wallpaper_after_restart())
            except OSError as error:  # it would stay forever, as a missing file
                output.unlink(missing_ok=True)
                self._on_wallpaper_error(source, str(error))
                return
        self._slide = None
        self._remember_current(source)
        desktop.set_wallpaper(output)
        if not is_temporary:
            temporary.cancel()
        self._renderer.keep_only(output)
        self.config["source"], self.config["output"] = source, str(output)
        self.slideshow.restart_interval()
        self.config.save()
        self._update_current()
        if self.background:
            self._renderer.free_memory()
        if self.closing:
            self.destroy()

    def _on_wallpaper_error(self, source, message):
        is_slide = source == self._slide
        self._stop_request()
        if is_slide:
            self.slideshow.retry_later()  # with another image
            return
        name = GLib.filename_display_basename(source)
        self._show_error(_("Could not create the wallpaper from “{}”.").format(name), message)

    def _show_error(self, title, message):
        # File names may contain invalid characters.
        self._error_label.set_text(f"{title}\n{message}".encode("utf-8", "replace").decode("utf-8"))
        self._error.show()
        if self.closing or self.background:
            self.closing = self.background = False
            self.present()

    # --- Other events --------------------------------------------------------

    def _on_size_changed(self, scale):
        size = round(scale.get_value() / SIZE_STEP) * SIZE_STEP
        if size != self.config["thumbnail_size"]:
            self.config["thumbnail_size"] = size
            self.grid.set_size(size)

    def _zoom(self, steps):
        self.size.set_value(self.config["thumbnail_size"] + steps * SIZE_STEP)

    def _on_key_press(self, _window, event):
        if event.keyval == Gdk.KEY_F1:
            self.show_help()
            return Gdk.EVENT_STOP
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
            if event.keyval in (Gdk.KEY_r, Gdk.KEY_R):
                self.choose_random()
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_d, Gdk.KEY_D):
                if self.sidebar.has_focus():
                    if self.sidebar.selected_folder():
                        self._toggle_favorite_folder(self.sidebar.selected_folder())
                elif self.grid.selected_image():
                    self._toggle_favorite(self.grid.selected_image())
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self._zoom(1)
                return Gdk.EVENT_STOP
            if event.keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self._zoom(-1)
                return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def return_from_background(self):
        """The window may have been hidden for a long time, maybe since the login."""
        self.background = False
        self.sidebar.update_roots()
        self.sidebar.show_folder(self._folder)
        self.open_folder(self._folder)

    def _on_destroy(self, _window):
        self._folder = None     # ignore the result of open_folder()

    def _on_delete(self, *_args):
        self.config["folder"] = self._folder
        if not self.is_maximized():
            self.config["window"] = list(self.get_size())
        self.config.save()
        if self._requested or self.slideshow.folder:  # finish the wallpaper first
            if self._help:
                self._help.destroy()
            self.background = bool(self.slideshow.folder)
            self.closing = not self.background
            if self.background and not self._requested:
                self._renderer.free_memory()
            self.hide()
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE


class App(Gtk.Application):
    def __init__(self, background=False):
        super().__init__(application_id=APP_ID)
        self._background = background   # start only the slideshow, without a window
        self._window = None

    def do_activate(self):
        background, self._background = self._background, False
        window = self._window
        if not window:
            if not desktop.is_supported():
                if background:
                    return
                dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR,
                                           buttons=Gtk.ButtonsType.CLOSE,
                                           text=_("Pretty Wallpaper needs the Cinnamon desktop."))
                dialog.run()
                dialog.destroy()
                return
            self._window = window = Window(self)
            window.connect("destroy", self._on_destroy)
            if background:
                window.background = True
                if not window.slideshow.folder:
                    window.destroy()
                return
        window.closing = False
        if window.background:
            window.return_from_background()
        window.present()

    def _on_destroy(self, _window):
        self._window = None


def main():
    GLib.set_prgname(APP_ID)  # lets the panel match the window to its menu entry
    GLib.set_application_name("Pretty Wallpaper")
    data = Path(__file__).resolve().parent.parent / "data"
    if data.is_dir():  # started from the project: the icon may not be installed
        Gtk.IconTheme.get_default().append_search_path(str(data))
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    background = OPTION in sys.argv[1:]
    app = App(background)
    if background:
        app.register(None)
        if app.get_is_remote():     # running already: do not open its window
            return 0
    return app.run(sys.argv[:1])
