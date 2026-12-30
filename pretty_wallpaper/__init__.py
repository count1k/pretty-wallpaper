"""Browse image folders and set pretty wallpapers on Cinnamon."""
APP_ID = "io.github.count1k.PrettyWallpaper"
NAME = "pretty-wallpaper"   # directories, gettext domain
VERSION = "0.2"
WEBSITE = "https://github.com/count1k/pretty-wallpaper"

import gi

for _name, _version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("GdkPixbuf", "2.0"), ("PangoCairo", "1.0"),
                        ("GnomeDesktop", "3.0")):
    gi.require_version(_name, _version)
