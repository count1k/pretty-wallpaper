#!/bin/bash
# Build dist/pretty-wallpaper_<version>_all.deb. Needs dpkg-deb and gettext, but no root permissions.
set -euo pipefail
cd "$(dirname "$0")/.."
id=io.github.count1k.PrettyWallpaper
version=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' pretty_wallpaper/__init__.py)
if [[ "$(head -n 1 packaging/changelog)" != "pretty-wallpaper ($version) "* ]]; then
    echo "packaging/changelog has no entry for version $version" >&2
    exit 1
fi

# Not in the project folder: a network drive may not support file permissions.
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
umask 022
share="$root/usr/share"
app="$share/pretty-wallpaper"
doc="$share/doc/pretty-wallpaper"

install -D -m 755 pretty-wallpaper "$app/pretty-wallpaper"
install -D -m 644 -t "$app/pretty_wallpaper" pretty_wallpaper/*.py
mkdir -p "$root/usr/bin"
ln -s ../share/pretty-wallpaper/pretty-wallpaper "$root/usr/bin/pretty-wallpaper"
for po in po/*.po; do
    target="$share/locale/$(basename "$po" .po)/LC_MESSAGES"
    mkdir -p "$target"
    msgfmt -o "$target/pretty-wallpaper.mo" "$po"
done
install -D -m 644 -t "$share/applications" "data/$id.desktop"
install -D -m 644 -t "$share/icons/hicolor/scalable/apps" "data/$id.svg"
install -D -m 644 -t "$doc" packaging/copyright
gzip -9n < packaging/changelog > "$doc/changelog.gz"
mkdir -p "$share/man/man1"
gzip -9n < packaging/pretty-wallpaper.1 > "$share/man/man1/pretty-wallpaper.1.gz"

size=$(du -sk --apparent-size "$root/usr" | cut -f 1)
mkdir "$root/DEBIAN"
sed "s/@VERSION@/$version/; s/@SIZE@/$size/" packaging/control.in > "$root/DEBIAN/control"
install -m 755 -t "$root/DEBIAN" packaging/postinst packaging/prerm
(cd "$root" && find usr -type f -print0 | sort -z | xargs -0 md5sum) > "$root/DEBIAN/md5sums"

mkdir -p dist
# xz can be installed by every version of Debian, Ubuntu and Mint.
dpkg-deb --root-owner-group -Zxz --build "$root" "dist/pretty-wallpaper_${version}_all.deb"
