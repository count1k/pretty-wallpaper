"""Keep a wallpaper permanently. Same folder and file names as the Nemo action."""
import os
import shutil
from datetime import datetime
from pathlib import Path

from gi.repository import GLib


def pictures_dir():
    home = Path(GLib.get_home_dir())
    pictures = Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or home)
    return pictures if pictures != home else home / "Pictures"  # no pictures folder configured


def wallpaper_dir(pictures):
    """Use an existing folder, whatever its case; "Wallpaper" is preferred."""
    if pictures.is_dir():
        found = [path for path in pictures.iterdir()
                 if path.name.lower() in ("wallpaper", "wallpapers") and path.is_dir()]
        if found:
            return min(found, key=lambda path: (path.name != "Wallpaper", path.name))
    return pictures / "Wallpaper"


def save_copy(file, stem, folder=None):
    """Copy the open PNG `file` to a new file, never overwriting an existing one. May block."""
    folder = folder or wallpaper_dir(pictures_dir())
    folder.mkdir(parents=True, exist_ok=True)
    stem = os.fsencode(stem)[:100].decode("utf-8", "ignore")  # file names are limited to 255 bytes
    name = f"pretty_{stem}-{datetime.now():%Y%m%d-%H%M%S}"
    target, number = folder / f"{name}.png", 2
    while True:
        try:
            output = open(target, "xb")
            break
        except FileExistsError:
            target, number = folder / f"{name}-{number}.png", number + 1
    try:
        with output:
            shutil.copyfileobj(file, output)
    except BaseException:
        target.unlink(missing_ok=True)  # do not leave an incomplete file behind
        raise
    return target
