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
SESSION_FILE = Path(GLib.get_user_runtime_dir()) / NAME / "session.json"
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
    "temporary": False,      # wallpapers disappear at the end of the session
    "source": "",            # original image of the current wallpaper
    "output": "",            # file generated from it
    # Earlier wallpapers, newest last: {"source": path}, or desktop.snapshot() for foreign ones
    "history": [],
    "restore": {},           # desktop.snapshot() that replaces a temporary wallpaper
}
# In temporary mode, these are only kept in memory: they tell which images have been used.
SESSION_KEYS = ("folder", "source", "output", "history", "restore")


class Config:
    def __init__(self, file=CONFIG_FILE, session_file=SESSION_FILE):
        self._file = file
        self._session_file = session_file
        self._values = copy.deepcopy(DEFAULTS)
        self._values.update(self._read(file))
        self._kept = self._session_values()     # what the file contains in temporary mode
        if self["temporary"]:
            session = self._read(session_file)
            self._values.update((key, session[key]) for key in SESSION_KEYS if key in session)

    def _session_values(self):
        return {key: copy.deepcopy(self._values[key]) for key in SESSION_KEYS}

    def _read(self, file):
        try:
            stored = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(stored, dict):
            return {}
        if stored.get("enlarge") is True:  # up to version 0.1
            stored.setdefault("size", "max")
        if stored.get("size") not in SIZES:
            stored.pop("size", None)
        # Ignore unknown keys and values of the wrong type, e.g. after manual edits.
        return {key: value for key, value in stored.items()
                if key in DEFAULTS and self._valid(value, DEFAULTS[key])}

    @staticmethod
    def _valid(value, default):
        if type(value) is not type(default):
            return False
        if default == []:
            return all(Config._valid_history_entry(entry) for entry in value)
        if default == {}:
            return value == {} or ("uri" in value and Config._valid_history_entry(value))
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

    def set_temporary(self, temporary):
        if temporary == self["temporary"]:
            return
        if temporary:
            # The current wallpaper becomes temporary as well, its permanent file is deleted.
            self._kept = {**self._session_values(), "source": "", "output": ""}
        else:
            # Forget the images of the temporary mode, but not the wallpaper from before.
            before = self["restore"]
            self._values.update(self._kept)
            if before and before not in self["history"]:
                self["history"].append(before)
            self._session_file.unlink(missing_ok=True)
        self["temporary"] = temporary

    def save(self):
        if self["temporary"]:
            self._write(self._session_file, self._session_values())
            self._write(self._file, {**self._values, **self._kept})
        else:
            self._write(self._file, self._values)

    @staticmethod
    def _write(file, values):
        temporary = file.with_suffix(".tmp")
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(values, indent=2), "utf-8")
            os.replace(temporary, file)
        except OSError as error:
            print(f"{file}: {error}", file=sys.stderr)
