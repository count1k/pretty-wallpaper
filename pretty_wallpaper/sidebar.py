"""Folder tree. Top level: favorites, places, bookmarks (shared with Nemo) and drives."""
import os
import threading
from pathlib import Path

from gi.repository import Gio, GLib, GObject, Gtk

from . import favorites, files
from .i18n import _

PATH, NAME, ICON, LOADED = range(4)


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


class Sidebar(Gtk.TreeView):
    __gsignals__ = {"folder-selected": (GObject.SignalFlags.RUN_FIRST, None, (object,))}

    def __init__(self, **properties):
        self._store = Gtk.TreeStore(object, str, str, bool)
        super().__init__(model=self._store, headers_visible=False, enable_search=True,
                         search_column=NAME, **properties)
        column = Gtk.TreeViewColumn()
        icon, text = Gtk.CellRendererPixbuf(), Gtk.CellRendererText()
        column.pack_start(icon, False)
        column.pack_start(text, True)
        column.add_attribute(icon, "icon-name", ICON)
        column.add_attribute(text, "text", NAME)
        self.append_column(column)

        # A row without children, so there is nothing to load.
        self._store.append(None, [favorites.FOLDER, _("Favorites"), "emblem-favorite", True])
        seen = set()
        for path, name, icon_name in _roots():
            if path not in seen:
                seen.add(path)
                self._append(None, path, name, icon_name)

        self._selection_handler = self.get_selection().connect("changed", self._on_selection_changed)
        self.connect("row-expanded", lambda _view, tree_iter, _path: self._load(tree_iter))
        self.connect("row-activated", self._on_row_activated)

    def _append(self, parent, path, name, icon_name="folder"):
        tree_iter = self._store.append(parent, [path, name, icon_name, False])
        self._store.append(tree_iter, [None, _("Loading…"), None, True])  # makes the row expandable

    def _on_selection_changed(self, selection):
        store, tree_iter = selection.get_selected()
        if tree_iter and store[tree_iter][PATH]:
            self._load(tree_iter)  # removes the arrow if there are no subfolders
            self.emit("folder-selected", store[tree_iter][PATH])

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
            except OSError:
                folders = []
            GLib.idle_add(done, folders)

        def done(folders):
            if reference.valid():
                parent = self._store.get_iter(reference.get_path())
                if not self._store[parent][LOADED]:
                    self._store[parent][LOADED] = True
                    placeholder = self._store.iter_children(parent)
                    for path, name in folders:
                        self._append(parent, path, name)
                    # Last, because a row without children would collapse.
                    self._store.remove(placeholder)
                if then:
                    then()
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    def reveal(self, folder):
        """Expand the tree down to `folder` and select it, without emitting `folder-selected`."""
        def contains(path):
            return folder == path or folder.startswith(path.rstrip("/") + "/")

        roots = [row for row in self._store if contains(row[PATH])]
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
