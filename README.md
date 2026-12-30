# Pretty Wallpaper

A wallpaper browser for Linux Mint (Cinnamon). Browse your image folders with large
thumbnails and set an image as wallpaper with a single click. The image is never cropped or
distorted: it is fitted to the screen, with a drop shadow, on top of a blurred copy of itself.

![Main window with folder tree, thumbnails and image options](data/screenshot.png)

## Features

- **Large thumbnails**, from 96 to 512 pixels. The thumbnail cache is shared with Nemo.
- **One click sets the wallpaper.** With the arrow keys, it is set after a short pause.
- **Favorites:** click the heart on an image or on a folder. Your favorites are at the top of the
  folder tree. Point at a favorite image and click the folder symbol to find it in its folder.
- **Random image** from the open folder or from your favorites. No image is repeated until all of
  them have been shown.
- **Slideshow** with random images from a folder or from your favorites, every minute up to once a day.
  It continues after you close the window, and after the next login.
- **Back** to the previous wallpaper, even if it was not set with this app. Another click returns.
- **Save permanently:** keeps a copy of the finished wallpaper in your pictures folder. Otherwise
  only the current one is kept.
- **Only until restart:** wallpapers are only kept in memory, and the previous wallpaper is back at
  the next login. Click its small preview to restore it immediately.
- **Help** in the app: press F1, or use the menu at the bottom right.
- Your original images are never changed.

What is new in each version: [release notes](RELEASE_NOTES.md).

### Image options

All options apply immediately to the current wallpaper, if it was set with this app.

| Option | Effect |
|---|---|
| Size: Normal | As large as possible, but small images are not enlarged |
| Size: 3/4 | At most three quarters of the width and height of the screen |
| Size: Max | As large as possible |
| Shadow | Drop shadow around the image |
| Keep panel clear: Yes | Fits the image into the area that is not covered by the panel. It is only reduced if necessary |
| Keep panel clear: Centered | Also keeps the same space free on the opposite side, so that the image is in the center of the screen |
| Background: Blurred | Blurred copy of the image |
| Background: Color | A plain color of your choice |
| Black and white | Image and background, with automatic contrast |

3/4 and Max enlarge small images up to twice their size, with sharpened edges.

### Keyboard

| Keys | Action |
|---|---|
| Arrow keys | Select an image |
| Alt + Left | Back to the previous wallpaper, and forth again |
| Ctrl + D | Add the selected image or folder to the favorites, or remove it |
| Ctrl + R | Random image from the open folder |
| Ctrl + S | Save the wallpaper permanently |
| Ctrl + Plus / Minus, Ctrl + mouse wheel | Thumbnail size |
| F5 | Reload the folder |
| F1 | Help |

## Installation

Requires the Cinnamon desktop on X11, on Linux Mint 21 or newer. Developed on Linux Mint 22.3.

**Package:** download the `.deb` file from the
[releases](https://github.com/count1k/pretty-wallpaper/releases) and open it with a double click, or
install it in a terminal:

```
sudo apt install ./pretty-wallpaper_*_all.deb
```

You find Pretty Wallpaper in the menu afterwards. `sudo apt remove pretty-wallpaper` uninstalls it.

**From source**, for the current user only and without root permissions:

```
git clone https://github.com/count1k/pretty-wallpaper.git
cd pretty-wallpaper
./install.sh
```

If packages are missing, the script shows the command to install them. Run it again after an update.
`./install.sh --remove` uninstalls the app. Do this before you switch to the `.deb` package, because
the menu would still start the old copy.

### Uninstalling and your data

Uninstalling never deletes your favorites and settings, not even with `sudo apt purge`. They are still
there if you install the app again. To delete them as well, first choose another wallpaper in the system
settings, because the current one is deleted too. This also ends the slideshow. Then run:

```
rm -r ~/.config/pretty-wallpaper ~/.local/share/pretty-wallpaper
rm -f ~/.config/autostart/pretty-wallpaper-restore.desktop ~/.config/autostart/pretty-wallpaper-slideshow.desktop
```

Your original images and the wallpapers that you have saved permanently are not affected.

## Good to know

- While the slideshow is running, the app stays active without a window. Open it again to stop the
  slideshow. It also ends if the wallpaper is changed by another program. After an update of the app,
  the old version stays active until you log out, or until you stop the slideshow and close the window.
- With several monitors, all of them show the same wallpaper. It is made for the primary monitor.
- Setting a wallpaper turns off the slideshow of Cinnamon, which would replace it otherwise.
- "Only until restart" also forgets the previous image and the last folder. Thumbnails stay in the cache
  that is shared with Nemo, and favorites and saved wallpapers are kept.
- The app is available in English, Chinese (simplified), Dutch, French, German, Italian, Japanese,
  Polish, Portuguese (Brazil), Russian, Spanish, Turkish and Ukrainian. Except for English and German,
  the translations were created with AI and have not been checked by native speakers.
  Corrections in `po/` are welcome.

## Development

`./pretty-wallpaper` starts the app from the project folder. Run `po/update.sh` once to get the
translations there, and again after changing texts. To add a language, create `po/<code>.po` and add
`Comment` and `Keywords` to the `.desktop` file in `data/`.

```
sudo apt install python3-pytest xvfb
python3 -m pytest tests
```

`packaging/build-deb.sh` builds the `.deb` package in `dist/`. For a new version, change `VERSION` in
`pretty_wallpaper/__init__.py` and add an entry to `packaging/changelog`.

The tests use an invisible display and their own profile, so your wallpaper stays untouched.

| Path | Content |
|---|---|
| `pretty_wallpaper/imaging.py` | Creates the wallpaper, without any GUI |
| `pretty_wallpaper/desktop.py` | Everything that depends on Cinnamon |
| `pretty_wallpaper/app.py`, `grid.py`, `sidebar.py`, `panel.py`, `help.py` | Window, thumbnails, folder tree, options, help |
| `pretty_wallpaper/slideshow.py` | Slideshow and its start at the next login |

## How it was made

This app was created by vibe coding: the ideas, decisions and everyday testing are by Count1k, the
code, tests and texts were written by AI (Claude, with Claude Code).

## Credits

The sample images in the screenshot are from Linux Mint's wallpaper collection, by Jason Leung,
Jigar Panchal, Milad Fakurian and Pawel Czerwinski (Unsplash License).

## License

Copyright (C) 2026 Count1k

Pretty Wallpaper is free software, licensed under the [GNU General Public License v3.0](LICENSE).
It comes without any warranty. The sample images in the screenshot are not covered by this license.
