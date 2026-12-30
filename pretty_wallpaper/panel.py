"""Column on the right: the current wallpaper and the image options, always visible."""
import threading

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango

from . import desktop
from .i18n import _

WIDTH = 256
SMALL_WIDTH = 72    # preview of the wallpaper after the restart


class Preview(Gtk.Image):
    """Small picture of a wallpaper file, loaded in the background. Its space is reserved."""

    def __init__(self, width, height, icon_size):
        super().__init__()
        self.set_size_request(width, height)
        self._size = width, height
        self._icon_size = icon_size     # of the placeholder
        self._uri = None

    def show_uri(self, uri):
        if uri == self._uri:
            return
        self._uri = uri
        scale = self.get_scale_factor()
        width, height = (length * scale for length in self._size)

        def work():
            try:
                size = max(width, height)  # photos may have to be rotated
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    Gio.File.new_for_uri(uri).get_path(), size, size, True).apply_embedded_orientation()
                fit = min(width / pixbuf.get_width(), height / pixbuf.get_height())
                if fit < 1:
                    pixbuf = pixbuf.scale_simple(max(1, round(pixbuf.get_width() * fit)),
                                                 max(1, round(pixbuf.get_height() * fit)),
                                                 GdkPixbuf.InterpType.BILINEAR)
            except (GLib.Error, TypeError):  # missing, broken or not a local file
                pixbuf = None
            GLib.idle_add(done, pixbuf)

        def done(pixbuf):
            if uri == self._uri:  # otherwise the wallpaper has changed again
                if pixbuf:
                    self.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pixbuf, scale, None))
                else:
                    self.set_from_icon_name("image-x-generic-symbolic", self._icon_size)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()


class Panel(Gtk.ScrolledWindow):
    __gsignals__ = {name: (GObject.SignalFlags.RUN_FIRST, None, ())
                    for name in ("options-changed", "back-clicked", "save-clicked", "restore-clicked")}

    def __init__(self, config):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.switches = {}
        self._switch_handlers = {}
        self.choices = {}   # option: {value: button}
        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=12)
        self._box.set_size_request(WIDTH, -1)
        self.add(self._box)
        self._build_current(config)
        self._build_options(config)
        self._update_color_button()

    # --- Widgets -------------------------------------------------------------

    def _add_heading(self, text, extra=None):
        first = not self._box.get_children()
        row = Gtk.Box(spacing=8, margin_top=0 if first else 12)
        label = Gtk.Label(xalign=0)
        label.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
        row.pack_start(label, False, False, 0)
        if extra:
            row.pack_start(extra, False, False, 0)
        self._box.pack_start(row, False, False, 0)

    def _build_current(self, config):
        self._spinner = Gtk.Spinner()
        self._add_heading(_("Current wallpaper"), self._spinner)

        # The space is reserved, so that nothing below jumps when the wallpaper changes.
        width, height = desktop.primary_monitor_size()
        ratio = max(0.4, min(1, height / width))
        self._preview = Preview(WIDTH, round(WIDTH * ratio), Gtk.IconSize.DIALOG)
        self._name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self._note = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self._note.get_style_context().add_class("dim-label")
        for widget in (self._preview, self._name, self._note):
            self._box.pack_start(widget, False, False, 0)

        self.back_button = Gtk.Button(
            label=_("Back"), sensitive=False, always_show_image=True,
            image=Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        self.back_button.set_tooltip_text(_("Back to the previous wallpaper. Click again to return (Alt + Left)"))
        self.back_button.connect("clicked", lambda _button: self.emit("back-clicked"))
        self.save_button = Gtk.Button(label=_("Save permanently"), sensitive=False)
        self.save_button.set_tooltip_text(
            _("Save the current wallpaper in your pictures folder (Ctrl + S)"))
        self.save_button.connect("clicked", lambda _button: self.emit("save-clicked"))
        buttons = Gtk.Box(spacing=8)
        buttons.pack_start(self.back_button, False, False, 0)
        buttons.pack_start(self.save_button, True, True, 0)
        self._box.pack_start(buttons, False, False, 0)

        self._add_switch(
            config, "temporary", _("Only until _restart"),
            _("Keep the wallpaper only in memory. After the next login, the previous one is back"))
        self._after_preview = Preview(SMALL_WIDTH, round(SMALL_WIDTH * ratio), Gtk.IconSize.BUTTON)
        heading = Gtk.Label(label=_("Afterwards:"), xalign=0)
        self._after_name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        for label in (heading, self._after_name):
            label.get_style_context().add_class("dim-label")
            texts.pack_start(label, False, False, 0)
        content = Gtk.Box(spacing=12)
        content.pack_start(self._after_preview, False, False, 0)
        content.pack_start(texts, True, True, 0)
        self._after_row = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self._after_row.add(content)
        self._after_row.connect("clicked", lambda _button: self.emit("restore-clicked"))
        self._after_row.show_all()
        self._after_row.set_no_show_all(True)
        self._after_row.hide()
        self._box.pack_start(self._after_row, False, False, 0)

    def _build_options(self, config):
        self._add_heading(_("Background"))
        self._add_switch(config, "blur", _("_Blurred"),
                         _("Blurred copy of the image, instead of a plain color"))
        red, green, blue = (value / 255 for value in config["color"])
        self.color_button = Gtk.ColorButton(rgba=Gdk.RGBA(red, green, blue, 1),
                                            title=_("Background color"))
        self.color_button.connect("color-set", self._on_changed)
        self._color_row = self._add_row(_("_Color"), self.color_button)

        self._add_heading(_("Image"))
        self._add_choices(config, "size", _("Size"), (
            ("normal", _("Normal"), _("As large as possible, but small images are not enlarged")),
            ("three_quarters", _("3/4"),
             _("At most three quarters of the screen, small images are enlarged up to twice the size")),
            ("max", _("Max"), _("As large as possible, small images are enlarged up to twice the size"))))
        self._add_switch(config, "shadow", _("_Shadow"))
        self._add_choices(config, "avoid_panel", _("Keep panel clear"), (
            ("no", _("No"), None),
            ("yes", _("Yes"),
             _("Shrink images that would be covered by the panel, unless it hides automatically")),
            ("centered", _("Centered"),
             _("Keep the same space free on the opposite side, so that the image is centered on the screen"))),
            below=True)
        self._add_switch(config, "grayscale", _("Black and _white"),
                         _("With more contrast. Applies to the image and the background"))

    def _add_choices(self, config, name, text, choices, below=False):
        """Linked buttons for (value, label, tooltip), next to the text or below it."""
        buttons = Gtk.Box()
        buttons.get_style_context().add_class("linked")
        self.choices[name] = {}
        group = None
        for value, label, tooltip in choices:
            button = Gtk.RadioButton(label=label, tooltip_text=tooltip, draw_indicator=False, group=group)
            group = group or button
            self.choices[name][value] = button
            buttons.pack_start(button, below, below, 0)
        self.choices[name][config[name]].set_active(True)
        for button in self.choices[name].values():
            button.connect("toggled", self._on_choice_toggled)
        if below:
            self._box.pack_start(Gtk.Label(label=text, xalign=0), False, False, 0)
            self._box.pack_start(buttons, False, False, 0)
        else:
            self._add_row(text, buttons)

    def _on_choice_toggled(self, button):
        if button.get_active():  # the other button of the pair reports as well
            self._on_changed()

    def _add_switch(self, config, name, text, tooltip=None):
        self.switches[name] = switch = Gtk.Switch(active=config[name], valign=Gtk.Align.CENTER)
        self._switch_handlers[name] = switch.connect("notify::active", self._on_changed)
        self._add_row(text, switch, tooltip)

    def _add_row(self, text, widget, tooltip=None):
        row = Gtk.Box(spacing=12, tooltip_text=tooltip)
        label = Gtk.Label(label=text, use_underline=True, mnemonic_widget=widget, xalign=0)
        row.pack_start(label, True, True, 0)
        row.pack_end(widget, False, False, 0)
        self._box.pack_start(row, False, False, 0)
        return row

    # --- Options -------------------------------------------------------------

    def values(self):
        """Return all options, with the names and types of the configuration."""
        rgba = self.color_button.get_rgba()
        values = {name: switch.get_active() for name, switch in self.switches.items()}
        for name, buttons in self.choices.items():
            values[name] = next(value for value, button in buttons.items() if button.get_active())
        values["color"] = [round(value * 255) for value in (rgba.red, rgba.green, rgba.blue)]
        return values

    def reset_switch(self, name, active):
        """Change a switch without reporting it."""
        with self.switches[name].handler_block(self._switch_handlers[name]):
            self.switches[name].set_active(active)

    def _on_changed(self, *_args):
        self._update_color_button()
        self.emit("options-changed")

    def _update_color_button(self):
        self._color_row.set_sensitive(not self.switches["blur"].get_active())

    # --- Current wallpaper ---------------------------------------------------

    def set_busy(self, busy):
        self._spinner.set_property("active", busy)
        self.set_note(_("Creating wallpaper…") if busy else "")

    def set_note(self, text):
        self._note.set_text(text)
        self._note.set_tooltip_text(text or None)

    def show_after_restart(self, uri, name):
        """Show which wallpaper will follow, or nothing if `uri` is None."""
        self._after_row.set_visible(uri is not None)
        if uri is not None:
            self._after_preview.show_uri(uri)
            self._after_name.set_text(name)
            self._after_row.set_tooltip_text(_("Click to restore this wallpaper now") + f"\n{name}")

    def show_wallpaper(self, uri, name):
        self._name.set_text(name)
        self._name.set_tooltip_text(name or None)
        self._preview.show_uri(uri)
