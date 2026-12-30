#!/bin/bash
# Installs the app for the current user. "./install.sh --remove" uninstalls it.
# Copies instead of links: the project may be on a network drive that is not always available.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$HOME/.local/lib/pretty-wallpaper"
id=io.github.count1k.PrettyWallpaper
desktop="$data/applications/$id.desktop"
icon="$data/icons/hicolor/scalable/apps/$id.svg"

if [[ "${1:-}" == "--remove" ]]; then
    rm -rf "$app"
    rm -f "$desktop" "$icon"
    echo "Removed. Your settings and the current wallpaper are kept."
    exit
fi

if ! /usr/bin/python3 -c "
import PIL, numpy, cairo, gi
gi.require_version('Gtk', '3.0'); gi.require_version('GnomeDesktop', '3.0')" 2>/dev/null || ! command -v msgfmt >/dev/null; then
    echo "Packages are missing: sudo apt install python3-pil python3-numpy python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gnomedesktop-3.0 gettext" >&2
    exit 1
fi
rm -rf "$app"
mkdir -p "$app/pretty_wallpaper"
install -m 755 "$src/pretty-wallpaper" "$app/"
install -m 644 "$src"/pretty_wallpaper/*.py "$app/pretty_wallpaper/"
for po in "$src"/po/*.po; do
    target="$app/locale/$(basename "$po" .po)/LC_MESSAGES"
    mkdir -p "$target"
    msgfmt -o "$target/pretty-wallpaper.mo" "$po"
done
install -D -m 644 "$src/data/$id.svg" "$icon"
mkdir -p "$(dirname "$desktop")"
sed "s|^Exec=.*|Exec=\"$app/pretty-wallpaper\"|" "$src/data/$id.desktop" > "$desktop"
gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "Installed. You can find Pretty Wallpaper in the menu."
