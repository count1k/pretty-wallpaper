"""List images and folders. These functions may block (network drives): call them in a thread."""
import ctypes
import os
from typing import NamedTuple

from gi.repository import GdkPixbuf, Gio, GLib
from PIL import Image


class ImageFile(NamedTuple):
    path: str
    name: str       # for display, always valid Unicode
    mime: str
    mtime: int


def _supported_extensions():
    Image.init()
    extensions = {e.lower() for e, name in Image.registered_extensions().items() if name in Image.OPEN}
    for fmt in GdkPixbuf.Pixbuf.get_formats():
        extensions.update("." + e.lower() for e in fmt.get_extensions())
    return extensions


EXTENSIONS = _supported_extensions()


_glib = ctypes.CDLL("libglib-2.0.so.0")
_glib.g_utf8_collate_key_for_filename.argtypes = ctypes.c_char_p, ctypes.c_ssize_t
_glib.g_utf8_collate_key_for_filename.restype = ctypes.c_void_p
_glib.g_free.argtypes = ctypes.c_void_p,
_glib.g_free.restype = None


def sort_key(name):
    """Return bytes for sorting names like Nemo does: by language, and "9" before "10".

    GLib.utf8_collate_key_for_filename() fails with many Chinese and other characters, because
    their keys are not valid Unicode text.
    """
    key = _glib.g_utf8_collate_key_for_filename(name.encode("utf-8", "replace"), -1)
    try:
        return ctypes.string_at(key)
    finally:
        _glib.g_free(key)


def _image_file(path, is_file, stat):
    """Return an ImageFile, or None if this is not a readable image file."""
    name = os.path.basename(path)
    if os.path.splitext(name)[1].lower() not in EXTENSIONS:
        return None
    name = GLib.filename_display_name(name)
    mime = Gio.content_type_guess(name, None)[0]
    if not mime.startswith("image/"):  # e.g. PDF, which Pillow registers as well
        return None
    try:
        return ImageFile(path, name, mime, int(stat().st_mtime)) if is_file() else None
    except OSError:
        return None


def _sorted(images):
    return sorted(filter(None, images), key=lambda image: sort_key(image.name))


def list_images(folder):
    with os.scandir(folder) as entries:
        return _sorted(_image_file(entry.path, entry.is_file, entry.stat)
                       for entry in entries if not entry.name.startswith("."))


def find_images(paths):
    """Like list_images(), for single files. Skips files that are missing at the moment."""
    return _sorted(_image_file(path, lambda: os.path.isfile(path), lambda: os.stat(path))
                   for path in paths)


def dimensions(image):
    """Return (width, height) as displayed. Reads just the beginning of most files."""
    try:
        with Image.open(image.path) as img:
            if img.format == "TIFF":  # newer versions of Pillow have already rotated img.size
                (width, height), orientation = (img.tag_v2[256], img.tag_v2[257]), img.tag_v2.get(274)
            else:
                width, height = img.size
                # Without this check, getexif() would decode a whole PNG.
                orientation = img.getexif().get(274) if "exif" in img.info else None
    except (Image.UnidentifiedImageError, Image.DecompressionBombError):
        fmt, width, height = GdkPixbuf.Pixbuf.get_file_info(image.path)  # HEIC, SVG etc.
        if not fmt:
            raise
        orientation = None
    return (height, width) if orientation in (5, 6, 7, 8) else (width, height)


def list_folders(folder):
    """Return (path, display name) of all visible subfolders."""
    folders = []
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.name.startswith(".") and entry.is_dir():
                    folders.append((entry.path, GLib.filename_display_name(entry.name)))
            except OSError:
                continue
    return sorted(folders, key=lambda item: sort_key(item[1]))
