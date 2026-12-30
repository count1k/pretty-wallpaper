"""Create wallpaper files in the background. Only the newest request counts."""
import ctypes
import math
import shutil
import threading
import time
from pathlib import Path

from gi.repository import GLib

from . import desktop, imaging


class WallpaperRenderer:
    def __init__(self, folders, on_done, on_error):
        self._folders = folders         # everywhere wallpapers may have been created
        self._on_done = on_done         # (source, output path), in the main thread
        self._on_error = on_error       # (source, message), in the main thread
        self._pending = None
        self._number = 0
        self._condition = threading.Condition()
        self._loaded = (None, None)     # last image: options can be changed without reloading
        threading.Thread(target=self._work, daemon=True).start()

    def request(self, folder, source, options, margins=(0, 0, 0, 0)):
        """Create a wallpaper in `folder`. `margins`: see desktop.panel_margins()."""
        with self._condition:
            self._number += 1
            self._pending = (self._number, folder, source, options, margins)
            self._condition.notify()

    def cancel(self):
        with self._condition:
            self._number += 1
            self._pending = None

    def free_memory(self):
        """Forget the last image, and return the memory to the system: large images need a lot."""
        self._loaded = (None, None)
        try:
            ctypes.CDLL(None).malloc_trim(0)
        except (AttributeError, OSError):
            pass  # only available in glibc

    def keep_only(self, output=None):
        """Delete all generated wallpapers except `output`."""
        for folder in self._folders:
            for file in folder.glob("wallpaper-*.png"):
                if file != output:
                    file.unlink(missing_ok=True)

    @staticmethod
    def _new_file(folder):
        """Always a new name: Cinnamon ignores changes to a file it already shows."""
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"wallpaper-{time.time_ns()}.png"

    def copy(self, wallpaper, folder):
        """Copy a finished wallpaper to one of the other folders. Raises OSError."""
        output = self._new_file(folder)
        try:
            shutil.copyfile(wallpaper, output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
        return output

    def _work(self):
        while True:
            with self._condition:
                while not self._pending:
                    self._condition.wait()
                number, folder, source, options, margins = self._pending
                self._pending = None
            try:
                output = self._render(folder, source, options, margins)
            except Exception as error:
                message = getattr(error, "message", "") or str(error) or type(error).__name__
                GLib.idle_add(self._finish, number, self._on_error, source, message)
            else:
                GLib.idle_add(self._finish, number, self._on_done, source, output)

    def _render(self, folder, source, options, margins):
        key = (source, Path(source).stat().st_mtime_ns)
        loaded = self._loaded
        if loaded[0] != key:
            self._loaded = loaded = (None, None)  # free the old image first
            self._loaded = loaded = (key, imaging.load_image(source))
        width, height = size = desktop.primary_screen_size()
        # Round up, but not because of tiny floating point errors.
        pixels = [math.ceil(margin * length - 0.01)
                  for margin, length in zip(margins, (width, height, width, height))]
        result = imaging.compose(loaded[1], size, options, pixels)
        output = self._new_file(folder)
        try:
            result.save(output, compress_level=1)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
        return output

    def _finish(self, number, callback, source, value):
        if number == self._number:
            callback(source, value)
        elif isinstance(value, Path):
            value.unlink(missing_ok=True)  # outdated by a newer request
        return GLib.SOURCE_REMOVE
