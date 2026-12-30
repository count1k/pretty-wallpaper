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

PANEL_MODES = "no", "yes", "centered"
INTERVALS = 1, 5, 15, 30, 60, 3 * 60, 24 * 60     # minutes
DEFAULTS = {
    "folder": "",            # empty: pictures folder
    "thumbnail_size": 256,
    "blur": True,
    "shadow": True,
    "color": [0, 0, 0],
    "size": "normal",        # one of imaging.SIZES
    "grayscale": False,
    "avoid_panel": "yes",    # keep the image clear of the panel, one of PANEL_MODES
    "window": [1280, 760],
    "temporary": False,      # wallpapers disappear at the end of the session
    "source": "",            # original image of the current wallpaper
    "output": "",            # file generated from it
    # The wallpaper before the current one: {"source": path}, or desktop.snapshot() if it does
    # not come from this app
    "previous": {},
    "foreign": {},           # desktop.snapshot() of the last wallpaper that does not come from this app
    "slideshow": "",         # folder of the running slideshow, empty: off
    "slideshow_interval": 30,   # minutes, one of INTERVALS
    "slideshow_changed": 0,  # time of the last change, in seconds since 1970
}
# In temporary mode, these are only kept in memory: they tell which images have been used.
SESSION_KEYS = ("folder", "source", "output", "previous", "slideshow")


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
            if not self["foreign"]:  # see _migrate()
                self["foreign"] = session.get("foreign", {})

    def _session_values(self):
        return {key: copy.deepcopy(self._values[key]) for key in SESSION_KEYS}

    def _read(self, file):
        try:
            stored = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(stored, dict):
            return {}
        self._migrate(stored)
        if stored.get("size") not in SIZES:
            stored.pop("size", None)
        if stored.get("avoid_panel") not in PANEL_MODES:
            stored.pop("avoid_panel", None)
        if stored.get("slideshow_interval") not in INTERVALS:
            stored.pop("slideshow_interval", None)
        # Ignore unknown keys and values of the wrong type, e.g. after manual edits.
        return {key: value for key, value in stored.items()
                if key in DEFAULTS and self._valid(value, DEFAULTS[key])}

    @staticmethod
    def _migrate(stored):
        """Convert settings of version 0.1 from before the first release."""
        if stored.get("enlarge") is True:
            stored.setdefault("size", "max")
        if isinstance(stored.get("avoid_panel"), bool):
            stored["avoid_panel"] = "yes" if stored["avoid_panel"] else "no"
        history = stored.pop("history", None)
        if isinstance(history, list) and history:
            stored.setdefault("previous", history[-1])
            foreign = [entry for entry in history if isinstance(entry, dict) and "uri" in entry]
            stored.setdefault("foreign", stored.get("restore") or (foreign[-1] if foreign else {}))

    @staticmethod
    def _valid(value, default):
        if type(value) is not type(default):
            return False
        if default == {}:
            types = {key: type(content) for key, content in value.items()}
            return types in ({}, {"source": str}, {"uri": str, "options": str, "slideshow": bool})
        return not isinstance(default, list) or (
            len(value) == len(default) and all(type(v) is int for v in value))

    def __getitem__(self, key):
        return self._values[key]

    def __setitem__(self, key, value):
        self._values[key] = value

    def set_temporary(self, temporary):
        if temporary == self["temporary"]:
            return
        if temporary:
            # The current wallpaper becomes temporary as well, its permanent file is deleted.
            self._kept = {**self._session_values(), "source": "", "output": "", "previous": {},
                          "slideshow": ""}
        else:
            # Forget the images of the temporary mode, but not the wallpaper from before.
            self._values.update(self._kept)
            self["previous"] = self["foreign"]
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
