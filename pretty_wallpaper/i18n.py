"""Translations. Compiled catalogs live in locale/ next to the package, or in the system."""
import gettext
import locale
from pathlib import Path

from . import NAME

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass

_local = Path(__file__).resolve().parent.parent / "locale"
_translation = gettext.translation(NAME, _local if _local.is_dir() else None, fallback=True)
_ = _translation.gettext
ngettext = _translation.ngettext
