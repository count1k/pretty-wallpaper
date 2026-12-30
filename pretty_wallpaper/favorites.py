"""Images and folders marked with a heart. Only their paths are stored, the files stay where they are."""
import json
import os
from pathlib import Path

from gi.repository import GLib

from . import NAME

FAVORITES_FILE = Path(GLib.get_user_config_dir()) / NAME / "favorites.json"
FOLDERS_FILE = FAVORITES_FILE.with_name("favorite-folders.json")
FOLDER = "favorites:"   # stands for the favorite images wherever a folder path is expected


class Favorites:
    """Either images or folders, depending on the file."""

    def __init__(self, file=FAVORITES_FILE):
        self._file = file
        self._paths = {}  # a dict keeps the order
        self.error = None   # OSError if the file cannot be read: then it must not be replaced
        try:
            stored = json.loads(file.read_text("utf-8"))
            if not isinstance(stored, list):
                raise ValueError("not a list")
        except FileNotFoundError:
            return
        except ValueError:
            # Keep a broken file, the next change would overwrite it.
            try:
                os.replace(file, file.with_suffix(".broken"))
            except OSError as error:
                self.error = error
            return
        except OSError as error:
            self.error = error
            return
        self._paths = dict.fromkeys(path for path in stored if isinstance(path, str))

    def __contains__(self, path):
        return path in self._paths

    def __iter__(self):
        return iter(self._paths)

    def __len__(self):
        return len(self._paths)

    def toggle(self, path):
        """Add or remove a path. Raises OSError, without a change, if it cannot be stored."""
        if self.error:
            raise self.error
        paths = dict(self._paths)
        if path in paths:
            del paths[path]
        else:
            paths[path] = None
        temporary = self._file.with_suffix(".tmp")
        self._file.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(list(paths), indent=1), "utf-8")
        os.replace(temporary, self._file)
        self._paths = paths
