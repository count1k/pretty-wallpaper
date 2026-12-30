"""Settings of the app, stored as JSON."""
import copy
import json
import os
import sys
from pathlib import Path

from gi.repository import GLib

from . import NAME
from .imaging import SIZES

CONFIG_FILE = Path(GLib.get_user_config_dir()) / NAME / "settings.json"
WALLPAPER_DIR = Path(GLib.get_user_data_dir()) / NAME

DEFAULTS = {
    "folder": "",            # empty: pictures folder
    "thumbnail_size": 256,
    "blur": True,
    "shadow": True,
    "color": [0, 0, 0],
    "size": "normal",        # one of imaging.SIZES
    "grayscale": False,
    "avoid_panel": True,     # keep the image clear of the panel
    "window": [1280, 760],
    "source": "",            # original image of the current wallpaper
    "output": "",            # file generated from it
    # Earlier wallpapers, newest last: {"source": path}, or desktop.snapshot() for foreign ones
    "history": [],
}


class Config:
    def __init__(self, file=CONFIG_FILE):
        self._file = file
        self._values = copy.deepcopy(DEFAULTS)
        try:
            stored = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            if stored.get("enlarge") is True:  # up to version 0.1
                stored.setdefault("size", "max")
            if stored.get("size") not in SIZES:
                stored.pop("size", None)
            # Ignore unknown keys and values of the wrong type, e.g. after manual edits.
            self._values.update((key, value) for key, value in stored.items()
                                if key in DEFAULTS and self._valid(value, DEFAULTS[key]))

    @staticmethod
    def _valid(value, default):
        if type(value) is not type(default):
            return False
        if default == []:
            return all(Config._valid_history_entry(entry) for entry in value)
        return not isinstance(default, list) or (
            len(value) == len(default) and all(type(v) is int for v in value))

    @staticmethod
    def _valid_history_entry(entry):
        if not isinstance(entry, dict):
            return False
        types = {key: type(value) for key, value in entry.items()}
        return types in ({"source": str}, {"uri": str, "options": str, "slideshow": bool})

    def __getitem__(self, key):
        return self._values[key]

    def __setitem__(self, key, value):
        self._values[key] = value

    def save(self):
        temporary = self._file.with_suffix(".tmp")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(self._values, indent=2), "utf-8")
            os.replace(temporary, self._file)
        except OSError as error:
            print(f"{self._file}: {error}", file=sys.stderr)
