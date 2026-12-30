"""Help window and "About" dialog."""
from gi.repository import Gdk, GLib, Gtk

from . import APP_ID, VERSION, WEBSITE
from .i18n import _

CTRL, ALT = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.MOD1_MASK


def _plain(label):
    """Label of an option without its mnemonic, which is "(_X)" in some languages."""
    start = label.find("(_")
    return label[:start].strip() if start > 0 else label.replace("_", "")


def _keys(*shortcuts):
    """Names of the keys in the language of the user, translated by GTK."""
    return "\n".join(Gtk.accelerator_get_label(key, modifiers) for key, modifiers in shortcuts)


def _content():
    """Yield (heading, text, rows), with rows of (name, description)."""
    yield _("Set a wallpaper"), _(
        "Choose a folder on the left and click an image. It is fitted to the screen without being "
        "cropped. Your original images are never changed."), ()
    yield _("Favorites"), _(
        "Click the heart on an image or to the right of a folder. Your favorites are at the top of "
        "the folder tree.") + "\n" + _(
        "To find a favorite image in its folder, point at it and click the folder symbol."), ()
    yield _("Random image"), _(
        "Sets a random image from the open folder or from your favorites. No image is repeated until "
        "all of them have been shown."), ()
    yield _("Slideshow"), _(
        "Changes the wallpaper automatically, with random images from the open folder or from your "
        "favorites. It continues after you close the window. To stop it, open the app again. It also "
        "ends if the wallpaper is changed by another program."), ()
    yield _("Back"), _(
        "Switches between the current and the previous wallpaper, even if the previous one was not "
        "set with this app."), ()
    yield _("Save permanently"), _(
        "Stores a copy of the finished wallpaper in your pictures folder. Otherwise, only the "
        "current wallpaper is kept."), ()
    yield _plain(_("Only until _restart")), _(
        "The wallpaper is kept only in memory. After the next login, the wallpaper shown below the "
        "switch is back. Click it to restore it immediately."), ()
    yield _("Image options"), _(
        "The options apply immediately to the current wallpaper, if it was set with this app."), (
        (_plain(_("_Blurred")), _("Blurred copy of the image, instead of a plain color")),
        (_("Normal"), _("As large as possible, but small images are not enlarged")),
        (_("3/4"), _("At most three quarters of the screen, small images are enlarged up to twice the size")),
        (_("Max"), _("As large as possible, small images are enlarged up to twice the size")),
        (_plain(_("_Shadow")), _("Drop shadow around the image")),
        (_("Keep panel clear"),
         _("Shrink images that would be covered by the panel, unless it hides automatically")),
        (_("Centered"),
         _("Keep the same space free on the opposite side, so that the image is centered on the screen")),
        (_plain(_("Black and _white")), _("With more contrast. Applies to the image and the background")))
    yield _("Keyboard shortcuts"), None, (
        ("← ↑ ↓ →", _("Select an image. After a short pause, it becomes the wallpaper")),
        (_keys((Gdk.KEY_Left, ALT)), _("Back")),
        (_keys((Gdk.KEY_d, CTRL)), _("Add the selected image or folder to the favorites, or remove it")),
        (_keys((Gdk.KEY_r, CTRL)), _("Random image")),
        (_keys((Gdk.KEY_s, CTRL)), _("Save permanently")),
        (_keys((Gdk.KEY_plus, CTRL), (Gdk.KEY_minus, CTRL)), _("Thumbnail size (Ctrl + mouse wheel)")),
        (_keys((Gdk.KEY_F5, 0)), _("Reload the folder")),
        (_keys((Gdk.KEY_F1, 0)), _("Help")))
    yield _("Good to know"), _(
        "With several monitors, all of them show the same wallpaper. It is made for the primary "
        "monitor. Setting a wallpaper turns off the slideshow of Cinnamon."), ()


class HelpWindow(Gtk.Window):
    def __init__(self, parent):
        super().__init__(title=_("Help"), transient_for=parent, destroy_with_parent=True,
                         default_width=620, default_height=640,
                         window_position=Gtk.WindowPosition.CENTER_ON_PARENT)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=24)
        for heading, text, rows in _content():
            label = self._label(heading, margin_top=12 if box.get_children() else 0)
            label.set_markup(f"<b>{GLib.markup_escape_text(heading)}</b>")
            box.pack_start(label, False, False, 0)
            if text:
                box.pack_start(self._label(text), False, False, 0)
            if rows:
                box.pack_start(self._table(rows), False, False, 0)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scrolled.add(box)
        self.add(scrolled)
        self.connect("key-press-event", self._on_key_press)
        scrolled.show_all()

    @staticmethod
    def _label(text, **properties):
        return Gtk.Label(label=text, wrap=True, xalign=0, yalign=0, **properties)

    def _table(self, rows):
        grid = Gtk.Grid(column_spacing=18, row_spacing=6, margin_top=4)
        for index, (name, description) in enumerate(rows):
            name = self._label(name, width_chars=16, max_width_chars=16)
            name.get_style_context().add_class("dim-label")
            description = self._label(description, hexpand=True)
            grid.attach(name, 0, index, 1, 1)
            grid.attach(description, 1, index, 1, 1)
        return grid

    def _on_key_press(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE


def about_dialog(parent):
    dialog = Gtk.AboutDialog(
        transient_for=parent, modal=True, destroy_with_parent=True,
        program_name="Pretty Wallpaper", version=VERSION, logo_icon_name=APP_ID,
        comments=_("Browse your images and set them as pretty wallpapers"),
        website=WEBSITE, website_label=WEBSITE.partition("://")[2],
        copyright="© 2026 Count1k", license_type=Gtk.License.GPL_3_0_ONLY)
    dialog.connect("response", lambda widget, _response: widget.destroy())
    return dialog
