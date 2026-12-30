#!/bin/bash
# Collect the texts, update the translations and compile them to locale/ for running from the project.
set -euo pipefail
cd "$(dirname "$0")/.."
xgettext --from-code=UTF-8 --language=Python --keyword=_ --keyword=ngettext:1,2 \
    --package-name=pretty-wallpaper --add-comments=Translators --sort-by-file \
    -o po/pretty-wallpaper.pot pretty_wallpaper/*.py
sed -i 's/charset=CHARSET/charset=UTF-8/' po/pretty-wallpaper.pot
for po in po/*.po; do
    msgmerge --quiet --no-fuzzy-matching --update --backup=none "$po" po/pretty-wallpaper.pot
    msgattrib --no-obsolete -o "$po" "$po"
    target="locale/$(basename "$po" .po)/LC_MESSAGES"
    mkdir -p "$target"
    msgfmt --check --statistics -o "$target/pretty-wallpaper.mo" "$po"
done
