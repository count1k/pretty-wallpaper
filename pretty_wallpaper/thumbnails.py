"""Load thumbnails in the background, from the cache that is shared with Nemo."""
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GnomeDesktop

from .lazy import LazyLoader

Size = GnomeDesktop.DesktopThumbnailSize
FAILED = object()
MEMORY = 200_000_000     # bytes


class ThumbnailLoader:
    def __init__(self, on_ready):
        self._factories = {size: GnomeDesktop.DesktopThumbnailFactory.new(size)
                           for size in (Size.NORMAL, Size.LARGE, Size.XLARGE)}
        self._loader = LazyLoader(self._load, on_ready, workers=4, limit=MEMORY, failed=FAILED,
                                  convert=lambda pixbuf: Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None),
                                  cost=lambda surface: surface.get_stride() * surface.get_height())
        self.cancel = self._loader.cancel

    def get(self, image, pixels):
        """Return a cairo surface, FAILED, or None while the thumbnail is loading."""
        # The normal cache size (128) is only good enough for small thumbnails.
        size = Size.NORMAL if pixels <= 128 else Size.LARGE if pixels <= 256 else Size.XLARGE
        return self._loader.get((image, size))

    def _load(self, key):
        image, size = key
        uri = Gio.File.new_for_path(image.path).get_uri()
        factory = self._factories[size]
        # Nemo may have stored just the larger size.
        for candidate in (size, Size.LARGE) if size == Size.NORMAL else (size,):
            path = self._factories[candidate].lookup(uri, image.mtime)
            if path:
                return GdkPixbuf.Pixbuf.new_from_file(path)
        if not factory.can_thumbnail(uri, image.mime, image.mtime):
            raise ValueError("no thumbnail possible")
        # The optional parameter `cancellable` is left out: it does not exist in Linux Mint 21.
        try:
            pixbuf = factory.generate_thumbnail(uri, image.mime)
        except GLib.Error:
            pixbuf = None
        try:
            if pixbuf:
                factory.save_thumbnail(pixbuf, uri, image.mtime)
            else:
                # Other programs will not try again. So this must not be a problem of the network.
                with open(image.path, "rb") as file:
                    file.read(1)
                factory.create_failed_thumbnail(uri, image.mtime)
        except (GLib.Error, OSError):
            pass  # cache not writable: the thumbnail is still usable
        if not pixbuf:
            raise ValueError("no thumbnail possible")
        return pixbuf
