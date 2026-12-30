"""Folder tree. Top level: favorites, places, bookmarks (shared with Nemo) and drives.

The favorites row stands for the favorite images. Its children are the favorite folders.
"""
import os
import threading
from collections import Counter
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from . import favorites, files
from .heart import RED, heart_path
from .i18n import _

PATH, NAME, ICON, LOADED, TOOLTIP = range(5)
HEART_WIDTH = 36    # clickable column at the right edge, with space for an overlay scrollbar


def _bookmarks():
    """Yield (path, label) of the local bookmarks. Does not touch the folders: they may be offline."""
    try:
        text = (Path(GLib.get_user_config_dir()) / "gtk-3.0" / "bookmarks").read_text("utf-8")
    except (OSError, ValueError):
        return
    for line in text.splitlines():
        uri, _space, label = line.strip().partition(" ")
        path = Gio.File.new_for_uri(uri).get_path() if uri else None
        if path:
            yield path, label or GLib.filename_display_basename(path)


def _roots():
    home = GLib.get_home_dir()
    yield home, _("Home"), "user-home"
    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    if pictures and pictures != home:
        yield pictures, GLib.filename_display_basename(pictures), "folder-pictures"
    for path, label in _bookmarks():
        yield path, label, "user-bookmarks"
    for mount in Gio.VolumeMonitor.get().get_mounts():
        path = mount.get_root().get_path()
        if path and not mount.is_shadowed():
            yield path, mount.get_name(), "drive-harddisk"
    yield "/", _("File System"), "drive-harddisk"


class _HeartCell(Gtk.CellRenderer):
    """Filled for favorite folders, an outline below the pointer."""
    path = GObject.Property(type=object)

    def __init__(self, favorite_folders):
        super().__init__()
        self._favorites = favorite_folders

    def do_render(self, cr, widget, _background_area, cell_area, flags):
        if self.path in (None, favorites.FOLDER):
            return
        favorite = self.path in self._favorites
        if not favorite and not flags & Gtk.CellRendererState.PRELIT:
            return
        cr.save()
        heart_path(cr, cell_area.x + 12, cell_area.y + cell_area.height / 2 + 0.5, 0.62)
        if favorite:
            cr.set_source_rgb(*RED)
            cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1)  # visible on a selected row in any color
        else:
            context = widget.get_style_context()
            Gdk.cairo_set_source_rgba(cr, context.get_color(context.get_state()))
        cr.set_line_width(1.2)
        cr.stroke()
        cr.restore()


class Sidebar(Gtk.TreeView):
    __gsignals__ = {
        "folder-selected": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "heart-clicked": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, favorite_folders, **properties):
        self._store = Gtk.TreeStore(object, str, str, bool, str)
        self._favorites = favorite_folders
        super().__init__(model=self._store, headers_visible=False, enable_search=True,
                         search_column=NAME, tooltip_column=TOOLTIP, **properties)
        column = Gtk.TreeViewColumn()
        column.set_expand(True)
        icon, text = Gtk.CellRendererPixbuf(), Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        heart = _HeartCell(favorite_folders)
        column.pack_start(icon, False)
        column.pack_start(text, True)
        column.add_attribute(icon, "icon-name", ICON)
        column.add_attribute(text, "text", NAME)
        self.append_column(column)
        self._heart_column = Gtk.TreeViewColumn(None, heart, path=PATH)
        self._heart_column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self._heart_column.set_fixed_width(HEART_WIDTH)
        self.append_column(self._heart_column)

        # Marked as loaded: update_favorites() takes care of the children.
        self._store.append(None, [favorites.FOLDER, _("Favorites"), "emblem-favorite", True, None])
        self._root_names = {}
        for path, name, icon_name in _roots():
            if path not in self._root_names:
                self._root_names[path] = name
                self._insert(None, -1, path, name, icon_name)

        self._selection_handler = self.get_selection().connect("changed", self._on_selection_changed)
        self.get_selection().connect("changed", self._on_any_selection)
        self.connect("row-expanded", lambda _view, tree_iter, _path: self._load(tree_iter))
        self.connect("row-activated", self._on_row_activated)
        self.connect("button-press-event", self._on_button_press)
        self._heart_time = None     # of the last click on a heart
        self.update_favorites()

    def update_roots(self):
        """Add new drives and bookmarks."""
        for position, (path, name, icon_name) in enumerate(_roots(), 1):
            if path not in self._root_names:
                self._root_names[path] = name
                self._insert(None, position, path, name, icon_name)

    def _insert(self, parent, position, path, name, icon_name="folder", tooltip=None):
        tree_iter = self._store.insert(parent, position, [path, name, icon_name, False, tooltip])
        # makes the row expandable
        self._store.append(tree_iter, [None, _("Loading…"), None, True, None])

    def selected_folder(self):
        """Path of the selected folder. None for the favorite images."""
        store, tree_iter = self.get_selection().get_selected()
        path = store[tree_iter][PATH] if tree_iter else None
        return None if path == favorites.FOLDER else path

    def _favorite_names(self):
        """Return (path, name) of the favorite folders. Equal names are followed by the parent."""
        names = {path: self._root_names.get(path) or GLib.filename_display_basename(path)
                 for path in self._favorites}
        equal = Counter(names.values())
        for path in sorted(names, key=lambda path: (files.sort_key(names[path]), path)):
            name = names[path]
            if equal[name] > 1:
                name += f" ({GLib.filename_display_basename(os.path.dirname(path))})"
            yield path, name

    def update_favorites(self):
        """Show the current favorite folders. Unchanged rows stay expanded or collapsed."""
        parent = self._store[0]
        was_empty = not self._store.iter_has_child(parent.iter)
        wanted = list(self._favorite_names())
        paths = {path for path, _name in wanted}
        selection = self.get_selection()
        # If the selected row disappears, GTK selects another one, which must not be opened.
        with selection.handler_block(self._selection_handler):
            for row in list(parent.iterchildren()):
                if row[PATH] in paths:
                    continue
                store, selected = selection.get_selected()
                folder = None
                if selected and (store.get_path(selected) == row.path
                                 or store.is_ancestor(row.iter, selected)):
                    folder = store[selected][PATH]
                store.remove(row.iter)
                if folder:  # it is still open: select it at its usual place
                    selection.unselect_all()
                    self.reveal(folder)
        for position, (path, name) in enumerate(wanted):
            rows = list(parent.iterchildren())
            if position < len(rows) and rows[position][PATH] == path:
                rows[position][NAME] = name
            else:
                tooltip = GLib.markup_escape_text(GLib.filename_display_name(path))
                self._insert(parent.iter, position, path, name, tooltip=tooltip)
        if was_empty and wanted:
            self.expand_row(parent.path, False)
        self.queue_draw()

    def _on_button_press(self, _view, event):
        """A click on the heart must not open the folder."""
        # A new favorite moves the rows, so the second half of a double click could hit another row.
        double_click = self.get_settings().get_property("gtk-double-click-time")
        if self._heart_time is not None and 0 <= event.time - self._heart_time <= double_click:
            return Gdk.EVENT_STOP
        found = self.get_path_at_pos(int(event.x), int(event.y))
        if event.button != Gdk.BUTTON_PRIMARY or not found:
            return Gdk.EVENT_PROPAGATE
        path = self._store[found[0]][PATH]
        if path in (None, favorites.FOLDER) or found[1] != self._heart_column:
            return Gdk.EVENT_PROPAGATE
        if event.type == Gdk.EventType.BUTTON_PRESS:
            self._heart_time = event.time
            self.emit("heart-clicked", path)
        return Gdk.EVENT_STOP

    def _on_selection_changed(self, selection):
        store, tree_iter = selection.get_selected()
        if tree_iter and store[tree_iter][PATH]:
            self._load(tree_iter)  # removes the arrow if there are no subfolders
            self.emit("folder-selected", store[tree_iter][PATH])

    def _on_any_selection(self, selection):
        if selection.count_selected_rows():
            self.set_can_focus(True)    # see show_folder()

    def _on_row_activated(self, _view, tree_path, _column):
        if self.row_expanded(tree_path):
            self.collapse_row(tree_path)
        else:
            self.expand_row(tree_path, False)

    def _load(self, tree_iter, then=None):
        """Read the subfolders of a row once, in a thread. Afterwards call `then()`."""
        row = self._store[tree_iter]
        if row[LOADED]:
            if then:
                then()
            return
        reference = Gtk.TreeRowReference.new(self._store, row.path)

        def work(path=row[PATH]):
            try:
                folders = files.list_folders(path)
            except PermissionError:
                folders = []
            except OSError:
                folders = None  # e.g. a network drive that is not available
            GLib.idle_add(done, folders)

        def done(folders):
            if folders is None:
                if reference.valid():  # so that it can be expanded again, which is the next attempt
                    self.collapse_row(reference.get_path())
            elif reference.valid():
                parent = self._store.get_iter(reference.get_path())
                if not self._store[parent][LOADED]:
                    self._store[parent][LOADED] = True
                    placeholder = self._store.iter_children(parent)
                    for path, name in folders:
                        self._insert(parent, -1, path, name)
                    # Last, because a row without children would collapse.
                    self._store.remove(placeholder)
                if then:
                    then()
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    def show_folder(self, folder):
        """Like reveal(), but replace the current selection. Call grab_focus() of another widget."""
        # Without a selection, a tree selects its first row when it gets the focus, which would open
        # it. The folder may be missing in the tree, e.g. below a hidden folder.
        self.set_can_focus(False)
        with self.get_selection().handler_block(self._selection_handler):
            self.get_selection().unselect_all()
        self.reveal(folder)

    def reveal(self, folder):
        """Expand the tree down to `folder` and select it, without emitting `folder-selected`."""
        def contains(path):
            return folder == path or folder.startswith(path.rstrip("/") + "/")

        # Favorites first: max() returns the first one of equal paths.
        roots = [row for row in (*self._store[0].iterchildren(), *self._store) if contains(row[PATH])]
        if roots:
            self._reveal_below(max(roots, key=lambda row: len(row[PATH])).iter, folder, contains)

    def _reveal_below(self, tree_iter, folder, contains):
        tree_path = self._store.get_path(tree_iter)
        if self._store[tree_iter][PATH] == folder:
            selection = self.get_selection()
            if selection.get_selected()[1]:
                return  # the user was faster
            with selection.handler_block(self._selection_handler):
                self.expand_to_path(tree_path)
                selection.select_path(tree_path)
            self.scroll_to_cell(tree_path, None, True, 0.4, 0)
            return
        reference = Gtk.TreeRowReference.new(self._store, tree_path)

        def descend():
            if not reference.valid():
                return
            for child in self._store[reference.get_path()].iterchildren():
                if child[PATH] and contains(child[PATH]):
                    self._reveal_below(child.iter, folder, contains)
                    return

        self._load(tree_iter, descend)
