"""Grid of thumbnails. Only visible cells are drawn, and only drawn cells request a thumbnail."""
import math

from gi.repository import Gdk, GLib, GObject, Gtk, Pango, PangoCairo

from . import files
from .heart import RED, folder_path, heart_path
from .i18n import _
from .lazy import LazyLoader
from .thumbnails import FAILED, ThumbnailLoader

MIN_SIZE, MAX_SIZE, SIZE_STEP = 96, 512, 32
HEART_SIZE = 32     # clickable area, also of the folder symbol
KEY_DELAY = 400     # ms without a key press until the selected image is chosen


class _ThumbnailCell(Gtk.CellRenderer):
    index = GObject.Property(type=int, default=-1)

    def __init__(self, grid):
        super().__init__()
        self._grid = grid

    def do_render(self, cr, widget, _background_area, cell_area, _flags):
        if not 0 <= self.index < len(self._grid.images):
            return
        image = self._grid.images[self.index]
        size = min(cell_area.width, cell_area.height)
        surface = self._grid.loader.get(image, size * widget.get_scale_factor())
        if surface is None or surface is FAILED:
            icon = "image-missing" if surface is FAILED else "image-x-generic"
            try:
                pixbuf = Gtk.IconTheme.get_default().load_icon(icon, 48, Gtk.IconLookupFlags.FORCE_SIZE)
            except GLib.Error:
                return  # not in this icon theme
            surface = Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)
            scale = 1
        else:
            scale = min(size / surface.get_width(), size / surface.get_height())
            scale = min(scale, 1) if max(surface.get_width(), surface.get_height()) < 128 else scale
        width, height = surface.get_width() * scale, surface.get_height() * scale
        x = cell_area.x + (cell_area.width - width) / 2
        y = cell_area.y + (cell_area.height - height) / 2
        cr.save()
        cr.translate(x, y)
        cr.scale(scale, scale)
        cr.set_source_surface(surface, 0, 0)
        cr.paint()
        cr.restore()
        if image.path == self._grid.current:
            self._draw_check(cr, widget, x + width, y)
        self._grid.heart_positions[self.index] = heart = (x, y)
        favorite = image.path in self._grid.favorites
        if favorite or self.index == self._grid.hovered:
            self._draw_symbol(cr, heart_path, *heart, favorite)
        if self._grid.show_folder_symbol and self.index == self._grid.hovered:
            self._draw_symbol(cr, folder_path, x, y + HEART_SIZE, False)

    @staticmethod
    def _draw_symbol(cr, create_path, left, top, filled):
        """A filled heart marks favorites; an outline invites to click."""
        cr.save()
        create_path(cr, left + HEART_SIZE / 2 + 2, top + HEART_SIZE / 2 + 3)
        cr.set_source_rgba(*(*RED, 1) if filled else (0, 0, 0, 0.35))
        cr.fill_preserve()
        # White with a dark edge is visible on every image.
        cr.set_source_rgba(0, 0, 0, 0.4)
        cr.set_line_width(4)
        cr.stroke_preserve()
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(2)
        cr.stroke()
        cr.restore()

    @staticmethod
    def _draw_check(cr, widget, right, top):
        """Mark the image that is the current wallpaper."""
        found, color = widget.get_style_context().lookup_color("theme_selected_bg_color")
        cr.new_path()
        cr.arc(right - 18, top + 18, 12, 0, 2 * math.pi)
        cr.set_source_rgb(*(color.red, color.green, color.blue) if found else (0.2, 0.5, 0.9))
        cr.fill_preserve()
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(2)
        cr.stroke()
        cr.move_to(right - 23, top + 18)
        cr.line_to(right - 19.5, top + 22)
        cr.line_to(right - 13, top + 14)
        cr.stroke()


class _DimensionsCell(Gtk.CellRenderer):
    """Width and height of the image. The space is reserved, the text may arrive later."""
    index = GObject.Property(type=int, default=-1)

    def __init__(self, grid):
        super().__init__()
        self._grid = grid

    def do_render(self, cr, widget, _background_area, cell_area, _flags):
        if not 0 <= self.index < len(self._grid.images):
            return
        dimensions = self._grid.dimensions.get(self._grid.images[self.index])
        if not dimensions:
            return
        layout = widget.create_pango_layout("{} × {}".format(*dimensions))
        layout.set_attributes(self._grid.small_text)
        width, height = layout.get_pixel_size()
        context = widget.get_style_context()
        color = context.get_color(context.get_state())
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha * 0.7)
        cr.move_to(cell_area.x + (cell_area.width - width) / 2,
                   cell_area.y + (cell_area.height - height) / 2)
        PangoCairo.show_layout(cr, layout)


class ImageGrid(Gtk.IconView):
    __gsignals__ = {
        "image-chosen": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "heart-clicked": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "folder-clicked": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "zoom": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, favorites):
        self._store = Gtk.ListStore(int, str)
        super().__init__(model=self._store, activate_on_single_click=True, tooltip_column=-1,
                         column_spacing=4, row_spacing=4, item_padding=6)
        self.images = []
        self.current = None
        self.favorites = favorites
        self.show_folder_symbol = False # below the heart of the hovered image
        self.hovered = None             # index of the image below the pointer
        self.heart_positions = {}       # index: (left, top), set while drawing
        self.loader = ThumbnailLoader(self.queue_draw)
        self.dimensions = LazyLoader(files.dimensions, self.queue_draw, workers=2, limit=20000)
        self._timer = 0
        self._folder_time = None        # of the last click on a folder symbol

        self._thumbnail = _ThumbnailCell(self)
        self._label = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE, xalign=0.5)
        self._dimensions = _DimensionsCell(self)
        self.small_text = Pango.AttrList()
        self.small_text.insert(Pango.attr_scale_new(0.85))
        self.pack_start(self._thumbnail, False)
        self.pack_start(self._label, False)
        self.pack_start(self._dimensions, False)
        self.add_attribute(self._thumbnail, "index", 0)
        self.add_attribute(self._label, "text", 1)
        self.add_attribute(self._dimensions, "index", 0)

        self.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
                        | Gdk.EventMask.ENTER_NOTIFY_MASK)
        self.connect("button-press-event", self._on_button_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("enter-notify-event", self._on_motion)
        self.connect("leave-notify-event", lambda _view, _event: self._hover(None))
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._on_query_tooltip)
        self.connect("item-activated", self._on_activated)
        self.connect("selection-changed", self._on_selection_changed)
        self.connect("scroll-event", self._on_scroll)
        self._scrolled = 0.0

    def set_images(self, images):
        self.stop_timer()
        self.loader.cancel()
        self.dimensions.cancel()
        self.images = images
        self.hovered = None
        self.heart_positions.clear()
        self.set_model(None)  # much faster than updating the visible view row by row
        self._store.clear()
        for index, image in enumerate(images):
            self._store.append((index, image.name))
        self.set_model(self._store)
        self.get_vadjustment().set_value(0)

    def set_size(self, size):
        visible = self.get_visible_range()
        # Fixed sizes spare GTK from measuring every single image.
        self._thumbnail.set_fixed_size(size, size)
        self._label.set_fixed_size(size, -1)
        layout = self.create_pango_layout("0 × 0")
        layout.set_attributes(self.small_text)
        self._dimensions.set_fixed_size(size, layout.get_pixel_size()[1])
        self.heart_positions.clear()
        self.set_item_width(size)
        if visible:  # keep the same images in view, once the new layout is known
            GLib.idle_add(self._scroll_to_top, visible[0])

    def _scroll_to_top(self, tree_path):
        self.scroll_to_path(tree_path, True, 0, 0)
        return GLib.SOURCE_REMOVE

    def set_current(self, path):
        self.current = path
        self.queue_draw()

    def selected_image(self):
        selected = self.get_selected_items()
        return self.images[self._store[selected[0]][0]].path if selected else None

    def select(self, path):
        """Select an image and scroll to it, without choosing it as wallpaper."""
        index = next((index for index, image in enumerate(self.images) if image.path == path), None)
        if index is None:
            return
        tree_path = Gtk.TreePath.new_from_indices([index])
        self.set_cursor(tree_path, None, False)
        self.select_path(tree_path)
        self.stop_timer()
        GLib.idle_add(self._scroll_to_selected, path)  # once the layout of a new folder is known

    def _scroll_to_selected(self, path):
        if self.selected_image() == path:
            self.scroll_to_path(self.get_selected_items()[0], False, 0, 0)
        return GLib.SOURCE_REMOVE

    def _index_at(self, x, y):
        tree_path = self.get_path_at_pos(int(x), int(y))
        return self._store[tree_path][0] if tree_path else None

    def _symbol_at(self, x, y):
        """Return (index, signal) of the symbol at a position, or (None, None)."""
        index = self._index_at(x, y)
        if index in self.heart_positions:
            left, top = self.heart_positions[index]
            if 0 <= x - left <= HEART_SIZE + 4:
                if 0 <= y - top <= HEART_SIZE + 4:
                    return index, "heart-clicked"
                if self.show_folder_symbol and 0 <= y - top <= 2 * HEART_SIZE + 4:
                    return index, "folder-clicked"
        return None, None

    def _on_query_tooltip(self, _view, x, y, _keyboard, tooltip):
        if self._symbol_at(*self.convert_widget_to_bin_window_coords(x, y))[1] != "folder-clicked":
            return False
        tooltip.set_text(_("Show in folder"))
        return True

    def _hover(self, index):
        if index != self.hovered:
            self.hovered = index
            self.queue_draw()
        return Gdk.EVENT_PROPAGATE

    def _on_motion(self, _view, event):
        return self._hover(self._index_at(event.x, event.y))

    def _on_button_press(self, _view, event):
        """A click on a symbol must not choose the image as wallpaper."""
        # The second half of a double click on the folder symbol could hit an image in the new folder.
        double_click = self.get_settings().get_property("gtk-double-click-time")
        if self._folder_time is not None and 0 <= event.time - self._folder_time <= double_click:
            return Gdk.EVENT_STOP
        index, signal = self._symbol_at(event.x, event.y)
        if event.button != Gdk.BUTTON_PRIMARY or not signal:
            return Gdk.EVENT_PROPAGATE
        # A double click also sends two single clicks, which have been handled already.
        if event.type == Gdk.EventType.BUTTON_PRESS:
            if signal == "folder-clicked":
                self._folder_time = event.time
            self.emit(signal, self.images[index].path)
        return Gdk.EVENT_STOP

    def _choose(self, tree_path):
        self.stop_timer()
        self.emit("image-chosen", self.images[self._store[tree_path][0]].path)

    def _on_activated(self, _view, tree_path):
        self._choose(tree_path)

    def _on_selection_changed(self, _view):
        # Clicks are handled by item-activated. With the arrow keys, wait for a short pause.
        self.stop_timer()
        event = Gtk.get_current_event()
        if event and event.type == Gdk.EventType.KEY_PRESS and self.get_selected_items():
            self._timer = GLib.timeout_add(KEY_DELAY, self._on_timeout)

    def _on_timeout(self):
        self._timer = 0
        selected = self.get_selected_items()
        if selected:
            self._choose(selected[0])
        return GLib.SOURCE_REMOVE

    def stop_timer(self):
        """Do not choose the image that was selected with the arrow keys."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _on_scroll(self, _view, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return Gdk.EVENT_PROPAGATE
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            self._scrolled -= event.get_scroll_deltas()[2]
        elif event.direction == Gdk.ScrollDirection.UP:
            self._scrolled += 1
        elif event.direction == Gdk.ScrollDirection.DOWN:
            self._scrolled -= 1
        steps = int(self._scrolled)
        if steps:
            self._scrolled -= steps
            self.emit("zoom", steps)
        return Gdk.EVENT_STOP
