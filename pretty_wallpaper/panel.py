"""Column on the right: the current wallpaper and the image options, always visible."""
import threading

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango

from . import desktop
from .i18n import _

WIDTH = 256
SMALL_WIDTH = 72    # preview of the wallpaper after the restart
CARD_PADDING = 10
# Based on the colors of the theme, so that it fits to light and dark ones.
STYLE = b"""
.pretty-card {
    border: 1px solid alpha(currentColor, 0.15);
    border-radius: 8px;
    background-color: alpha(currentColor, 0.04);
}
.pretty-card separator { background-color: alpha(currentColor, 0.1); min-height: 1px; }
.pretty-after { padding: 2px; }
.pretty-spinner { color: white; background-color: rgba(0, 0, 0, 0.5); border-radius: 16px; }
"""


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
        style = Gtk.CssProvider()
        style.load_from_data(STYLE)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.switches = {}
        self._switch_handlers = {}
        self._wallpaper_name = self._note = ""
        self.choices = {}   # option: {value: button}
        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=12)
        self._box.set_size_request(WIDTH, -1)
        self.add(self._box)
        self._build_current()
        self._build_options(config)
        self._update_color_button()

    # --- Widgets -------------------------------------------------------------

    def _build_current(self):
        # The space is reserved, so that nothing below jumps when the wallpaper changes.
        width, height = desktop.primary_monitor_size()
        self._ratio = max(0.4, min(1, height / width))
        self._preview = Preview(WIDTH, round(WIDTH * self._ratio), Gtk.IconSize.DIALOG)
        self._spinner = Gtk.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, no_show_all=True)
        self._spinner.set_size_request(32, 32)
        self._spinner.get_style_context().add_class("pretty-spinner")
        overlay = Gtk.Overlay(tooltip_text=_("Current wallpaper"))
        overlay.add(self._preview)
        overlay.add_overlay(self._spinner)
        self._name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)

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
        for widget in (overlay, self._name, buttons):
            self._box.pack_start(widget, False, False, 0)

    def _build_options(self, config):
        self._add_card(
            _("Image"),
            self._choices(config, "size", (
                ("normal", _("Normal"), _("As large as possible, but small images are not enlarged")),
                ("three_quarters", _("3/4"),
                 _("At most three quarters of the screen, small images are enlarged up to twice the size")),
                ("max", _("Max"), _("As large as possible, small images are enlarged up to twice the size"))),
                _("Size")),
            self._choices(config, "avoid_panel", (
                ("no", _("No"), None),
                ("yes", _("Yes"),
                 _("Shrink images that would be covered by the panel, unless it hides automatically")),
                ("centered", _("Centered"),
                 _("Keep the same space free on the opposite side, so that the image is centered on the screen"))),
                _("Keep panel clear")),
            self._switch(config, "shadow", _("_Shadow"), _("Drop shadow around the image")))

        red, green, blue = (value / 255 for value in config["color"])
        self.color_button = Gtk.ColorButton(rgba=Gdk.RGBA(red, green, blue, 1), no_show_all=True,
                                            title=_("Background color"), tooltip_text=_("Background color"))
        self.color_button.connect("color-set", self._on_changed)
        self._add_card(
            _("Background"),
            self._choices(config, "blur", (
                (True, _("_Blurred"), _("Blurred copy of the image, instead of a plain color")),
                (False, _("_Color"), None)), extra=self.color_button))

        self._add_card(
            _("General"),
            self._switch(config, "grayscale", _("Black and _white"),
                         _("With more contrast. Applies to the image and the background")),
            self._build_temporary(config))

    def _build_temporary(self, config):
        self._after_preview = Preview(SMALL_WIDTH, round(SMALL_WIDTH * self._ratio), Gtk.IconSize.BUTTON)
        heading = Gtk.Label(label=_("Afterwards:"), xalign=0)
        self._after_name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        for label in (heading, self._after_name):
            label.get_style_context().add_class("dim-label")
            texts.pack_start(label, False, False, 0)
        content = Gtk.Box(spacing=10)
        content.pack_start(self._after_preview, False, False, 0)
        content.pack_start(texts, True, True, 0)
        self._after_row = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self._after_row.get_style_context().add_class("pretty-after")
        self._after_row.add(content)
        self._after_row.connect("clicked", lambda _button: self.emit("restore-clicked"))
        self._after_row.show_all()
        self._after_row.set_no_show_all(True)
        self._after_row.hide()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(self._switch(
            config, "temporary", _("Only until _restart"),
            _("Keep the wallpaper only in memory. After the next login, the previous one is back")),
            False, False, 0)
        box.pack_start(self._after_row, False, False, 0)
        return box

    def _add_card(self, title, *rows):
        """A heading and a frame that contains the rows, with lines in between."""
        heading = Gtk.Label(xalign=0, margin_top=4)
        heading.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.get_style_context().add_class("pretty-card")
        for row in rows:
            if card.get_children():
                card.pack_start(Gtk.Separator(), False, False, 0)
            row.set_property("margin", CARD_PADDING)
            row.set_margin_top(5)
            row.set_margin_bottom(5)
            card.pack_start(row, False, False, 0)
        self._box.pack_start(heading, False, False, 0)
        self._box.pack_start(card, False, False, 0)

    def _choices(self, config, name, choices, text=None, extra=None):
        """Linked buttons for (value, label, tooltip) in the full width, below the text."""
        buttons = Gtk.Box()
        buttons.get_style_context().add_class("linked")
        self.choices[name] = {}
        group = None
        for value, label, tooltip in choices:
            button = Gtk.RadioButton(label=label, use_underline=True, tooltip_text=tooltip,
                                     draw_indicator=False, group=group)
            group = group or button
            self.choices[name][value] = button
            buttons.pack_start(button, True, True, 0)
        if extra:
            buttons.pack_start(extra, False, False, 0)
        self.choices[name][config[name]].set_active(True)
        for button in self.choices[name].values():
            button.connect("toggled", self._on_choice_toggled)
        if not text:
            return buttons
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row.pack_start(Gtk.Label(label=text, xalign=0), False, False, 0)
        row.pack_start(buttons, False, False, 0)
        return row

    def _on_choice_toggled(self, button):
        if button.get_active():  # the other button of the pair reports as well
            self._on_changed()

    def _switch(self, config, name, text, tooltip=None):
        self.switches[name] = switch = Gtk.Switch(active=config[name], valign=Gtk.Align.CENTER)
        self._switch_handlers[name] = switch.connect("notify::active", self._on_changed)
        row = Gtk.Box(spacing=12, tooltip_text=tooltip)
        label = Gtk.Label(label=text, use_underline=True, mnemonic_widget=switch, xalign=0)
        row.pack_start(label, True, True, 0)
        row.pack_end(switch, False, False, 0)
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
        self.color_button.set_visible(self.choices["blur"][False].get_active())

    # --- Current wallpaper ---------------------------------------------------

    def set_busy(self, busy):
        self._spinner.set_visible(busy)
        self._spinner.set_property("active", busy)
        self.set_note("")

    def set_note(self, text):
        """Show a message instead of the name, until the next wallpaper. Empty: show the name."""
        self._note = text
        self._update_name()

    def _update_name(self):
        text = self._note or self._wallpaper_name
        self._name.set_text(text)
        self._name.set_tooltip_text(text or None)
        context = self._name.get_style_context()
        (context.add_class if self._note else context.remove_class)("dim-label")

    def show_after_restart(self, uri, name):
        """Show which wallpaper will follow, or nothing if `uri` is None."""
        self._after_row.set_visible(uri is not None)
        if uri is not None:
            self._after_preview.show_uri(uri)
            self._after_name.set_text(name)
            self._after_row.set_tooltip_text(_("Click to restore this wallpaper now") + f"\n{name}")

    def show_wallpaper(self, uri, name):
        self._wallpaper_name = name
        self._update_name()
        self._preview.show_uri(uri)
