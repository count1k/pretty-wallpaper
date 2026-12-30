"""Run with: python3 -m unittest discover tests   (or pytest)"""
import contextlib
import gettext
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pretty_wallpaper import files, imaging, saving
from pretty_wallpaper.config import Config
from pretty_wallpaper.favorites import Favorites
from pretty_wallpaper.imaging import Options, compose

EXTENSION = ROOT.parent / "wallpaper-shellextension" / "pretty-wallpaper.py"
SIZE = (640, 360)


def sample(size=(900, 1200), mode="RGBA"):
    noise = np.random.default_rng(1).integers(0, 255, (8, 6, 3), dtype=np.uint8)
    return Image.fromarray(noise).resize(size, Image.BICUBIC).convert(mode)


class Compose(unittest.TestCase):
    @unittest.skipUnless(EXTENSION.exists(), "Nemo action not available")
    def test_default_is_identical_to_nemo_action(self):
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("nemo_action", EXTENSION)
        original = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(original)
        for size in ((900, 1200), (1600, 500), (100, 80)):
            image = sample(size)
            self.assertEqual(compose(image, SIZE).tobytes(), original.compose(image, SIZE).tobytes())

    def test_plain_background(self):
        result = compose(sample(), SIZE, Options(blur=False, shadow=False, color=(10, 200, 30)))
        self.assertEqual((result.size, result.mode), (SIZE, "RGB"))
        self.assertEqual(result.getpixel((0, 0)), (10, 200, 30))
        self.assertEqual(result.getpixel((184, 180)), (10, 200, 30))   # image is 270 px wide
        self.assertNotEqual(result.getpixel((187, 180)), (10, 200, 30))

    def test_shadow_on_plain_background(self):
        result = compose(sample(), SIZE, Options(blur=False, shadow=True, color=(200, 200, 200)))
        self.assertLess(result.getpixel((183, 180))[0], 150)
        self.assertGreater(result.getpixel((0, 180))[0], 195)

    def test_blur_without_shadow_is_brighter(self):
        with_shadow = np.asarray(compose(sample(), SIZE), dtype=int)
        without = np.asarray(compose(sample(), SIZE, Options(shadow=False)), dtype=int)
        self.assertGreater(without[180, 183].sum(), with_shadow[180, 183].sum())

    def test_small_images_are_not_enlarged(self):
        result = compose(Image.new("RGBA", (20, 10), "red"), SIZE, Options(False, False))
        self.assertEqual(int((np.asarray(result)[..., 0] == 255).sum()), 200)

    def test_sizes(self):
        cases = (((100, 80), (100, 80), (200, 160), (200, 160)),
                 ((400, 100), (400, 100), (480, 120), (640, 160)),
                 ((640, 360), (640, 360), (480, 270), (640, 360)),
                 ((1280, 720), (640, 360), (480, 270), (640, 360)),
                 ((300, 1200), (90, 360), (68, 270), (90, 360)))
        for size, *expected in cases:
            for name, result in zip(imaging.SIZES, expected):
                options = Options(blur=False, shadow=False, color=(0, 0, 255), size=name)
                for alpha in (255, 128):
                    image = Image.new("RGBA", size, (255, 0, 0, alpha))
                    red = np.asarray(compose(image, SIZE, options))[..., 0] > 60
                    self.assertEqual((int(red.any(0).sum()), int(red.any(1).sum())), result, (size, name))

    def test_contrast_curve(self):
        def image(low, high):
            levels = np.linspace(low, high, 256).round().astype(np.uint8)
            return Image.fromarray(np.tile(levels, (64, 1))).convert("RGBA")
        for low, high in ((0, 255), (40, 200), (120, 180), (5, 60), (90, 90)):
            curve = imaging.contrast_curve(image(low, high))
            self.assertTrue((np.diff(curve) >= 0).all())
            self.assertTrue(curve.min() >= 0 and curve.max() <= 255)
        dull = imaging.contrast_curve(image(40, 200))
        self.assertLess(dull[41], 5)
        self.assertGreater(dull[199], 240)
        fog = imaging.contrast_curve(image(120, 180))
        self.assertGreater(fog[120], 60)        # does not become black
        night = imaging.contrast_curve(image(5, 60))
        self.assertLess(night[60], 100)         # does not become bright
        imaging.contrast_curve(Image.new("RGBA", (5, 5)))   # transparent: no error

    def test_grayscale_includes_the_background(self):
        for options in (Options(grayscale=True), Options(False, True, (200, 30, 90), grayscale=True)):
            pixels = np.asarray(compose(sample(), SIZE, options), dtype=int)
            self.assertEqual(int(np.ptp(pixels, axis=2).max()), 0)
            self.assertGreater(int(np.ptp(pixels)), 50)

    def test_margins_keep_the_image_clear_but_not_the_background(self):
        options = Options(blur=False, shadow=False, color=(0, 0, 255))
        image = Image.new("RGBA", (1600, 900), "red")
        for margins in ((0, 0, 0, 20), (0, 30, 0, 0), (40, 0, 0, 0), (0, 0, 25, 10)):
            left, top, right, bottom = margins
            red = np.asarray(compose(image, SIZE, options, margins))[..., 0] > 0
            rows, columns = np.flatnonzero(red.any(1)), np.flatnonzero(red.any(0))
            self.assertGreaterEqual(rows[0], top)
            self.assertLess(rows[-1], SIZE[1] - bottom)
            self.assertGreaterEqual(columns[0], left)
            self.assertLess(columns[-1], SIZE[0] - right)
            self.assertTrue(len(rows) == SIZE[1] - top - bottom or len(columns) == SIZE[0] - left - right)
        blurred = compose(image, SIZE, Options(shadow=False), (0, 0, 0, 20))
        self.assertGreater(blurred.getpixel((320, 355))[0], 250)  # background behind the panel

    def test_margins_do_not_shrink_images_that_fit(self):
        result = compose(Image.new("RGBA", (100, 340), "red"), SIZE, Options(False, False), (0, 0, 0, 20))
        self.assertEqual(int((np.asarray(result)[..., 0] == 255).sum()), 100 * 340)
        self.assertEqual(result.getpixel((320, 339)), (255, 0, 0))
        self.assertEqual(result.getpixel((320, 340)), (0, 0, 0))


    def test_margins_shrink_only_if_necessary(self):
        image = Image.new("RGBA", (1280, 720), "red")
        for name, margins, expected in (
                ("three_quarters", (0, 0, 0, 20), (480, 270)), ("three_quarters", (0, 20, 0, 20), (480, 270)),
                ("three_quarters", (0, 0, 0, 90), (480, 270)), ("three_quarters", (0, 0, 0, 120), (427, 240)),
                ("three_quarters", (200, 0, 0, 0), (440, 248)),
                ("normal", (0, 0, 0, 20), (604, 340)), ("max", (0, 0, 0, 20), (604, 340))):
            options = Options(blur=False, shadow=False, color=(0, 0, 255), size=name)
            red = np.asarray(compose(image, SIZE, options, margins))[..., 0] > 0
            self.assertEqual((int(red.any(0).sum()), int(red.any(1).sum())), expected, (name, margins))
            self.assertLess(np.flatnonzero(red.any(1))[-1], SIZE[1] - margins[3])


class LoadImage(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_orientation(self):
        upright = Image.new("RGB", (60, 40), "blue")
        upright.paste("red", (0, 0, 30, 20))    # top left
        undo = {1: None, 2: Image.FLIP_LEFT_RIGHT, 3: Image.ROTATE_180, 4: Image.FLIP_TOP_BOTTOM,
                5: Image.TRANSPOSE, 6: Image.ROTATE_90, 7: Image.TRANSVERSE, 8: Image.ROTATE_270}
        for orientation, method in undo.items():
            stored = upright if method is None else upright.transpose(method)
            exif = Image.Exif()
            exif[274] = orientation
            stored.save(self.folder / "x.tif", tiffinfo={274: orientation})
            stored.save(self.folder / "x.jpg", exif=exif, quality=100)
            for name in ("x.tif", "x.jpg"):
                image = imaging.load_image(self.folder / name)
                self.assertEqual(image.size, (60, 40), (name, orientation))
                self.assertGreater(image.getpixel((10, 8))[0], 200, (name, orientation))
                self.assertGreater(image.getpixel((50, 32))[2], 200, (name, orientation))

    def test_grayscale_with_more_than_8_bits(self):
        cases = ((np.uint16, 65535), (np.int32, 65535), (np.int32, 2**31 - 1), (np.float32, 1), (np.float32, 255))
        for dtype, white in cases:
            levels = np.array([[0, white / 2, white]] * 3).astype(dtype)
            Image.fromarray(levels).save(self.folder / "gray.tif")
            pixels = np.asarray(imaging.load_image(self.folder / "gray.tif"))[0, :, 0]
            self.assertTrue(np.abs(pixels.astype(int) - (0, 127, 255)).max() <= 1, (dtype, white, pixels))

    def test_huge_images_are_reduced(self):
        Image.new("RGB", (400, 100), "red").save(self.folder / "x.png")
        with mock.patch.object(imaging, "HUGE", 10000):
            image = imaging.load_image(self.folder / "x.png")
        self.assertEqual((image.size, image.getpixel((0, 0))), ((200, 50), (255, 0, 0, 255)))
        self.assertGreaterEqual(Image.MAX_IMAGE_PIXELS * 2, 20000 * 9500)

    def test_vector_images_are_drawn_large(self):
        (self.folder / "x.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="48" height="24"><rect width="48" height="24"/></svg>')
        self.assertEqual(imaging.load_image(self.folder / "x.svg").size, (3840, 1920))


class Loader(unittest.TestCase):
    """Without threads: call _deliver() like the worker would do."""

    def loader(self, limit):
        from pretty_wallpaper import lazy
        return lazy.LazyLoader(lambda key: key, lambda: None, workers=0, limit=limit, cost=lambda value: 10)

    def test_visible_values_are_kept(self):
        loader = self.loader(50)
        for key in range(20):
            loader._deliver(key, key, False)
        self.assertEqual([loader.get(key) for key in range(20)], list(range(20)))
        with mock.patch("time.monotonic", return_value=time.monotonic() + 60):
            loader._deliver(20, 20, False)
        self.assertEqual(sorted(loader._cache), [16, 17, 18, 19, 20])
        self.assertEqual(loader._total, 50)

    def test_failures_are_tried_again_after_a_reload(self):
        loader = self.loader(50)
        loader._deliver("good", 1, False)
        loader._deliver("bad", None, True)
        self.assertIsNone(loader.get("bad", "loading"))
        loader.cancel()
        self.assertEqual((loader.get("bad", "loading"), loader.get("good"), loader._total), ("loading", 1, 10))


class Random(unittest.TestCase):
    def test_no_early_repetition(self):
        from pretty_wallpaper.shuffle import Shuffle
        shuffle, current = Shuffle(), None
        for _round in range(20):
            picked = []
            for _image in range(4):
                before, current = current, shuffle.pick("abcd", current)
                self.assertNotEqual(before, current)
                picked.append(current)
            self.assertGreaterEqual(len(set(picked)), 3)
        shuffle = Shuffle()
        self.assertEqual({shuffle.pick("abcd") for _image in range(4)}, set("abcd"))
        # Other folders do not count, and the current image is never picked again.
        self.assertEqual(shuffle.pick("xa", "a"), "x")
        self.assertIsNone(shuffle.pick("a", "a"))
        self.assertIsNone(shuffle.pick(""))


class SlideshowTiming(unittest.TestCase):
    def test_due(self):
        from pretty_wallpaper import slideshow
        config = {"slideshow": "", "slideshow_interval": 5, "slideshow_changed": 0}
        due = []
        show = slideshow.Slideshow(config, lambda: due.append(1))
        show.start("/x")
        self.assertEqual((show.folder, len(due)), ("/x", 1))
        with mock.patch.object(slideshow.time, "time") as clock:
            for now, action, expected in (
                    (1000, show.restart_interval, 0), (1299, None, 0), (1300, None, 1),
                    (1300, show.retry_later, 0), (1359, None, 0), (1360, None, 1),
                    (9999, show.restart_interval, 0),
                    (500, None, 0), (799, None, 0), (800, None, 1)):    # the clock has been set back
                clock.return_value = now
                due.clear()
                if action:
                    action()
                show._check()
                self.assertEqual(len(due), expected, now)
        show.stop()
        self.assertEqual((show.folder, show._timer), ("", 0))

    def test_desktop_entry_values(self):
        from gi.repository import GLib

        from pretty_wallpaper.temporary import escape, quote
        path = '/a b/$x`"%\\y'
        entry = GLib.KeyFile()
        text = f"[Desktop Entry]\nExec={quote(path)} --x\nTryExec={escape(path)}\n"
        entry.load_from_data(text, len(text.encode()), 0)
        command = entry.get_string("Desktop Entry", "Exec").replace("%%", "%")
        self.assertEqual(GLib.shell_parse_argv(command)[1], [path, "--x"])
        self.assertEqual(entry.get_string("Desktop Entry", "TryExec"), path)


class Files(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_list_images(self):
        for name in ("b10.jpg", "b9.JPG", "ä.png", ".hidden.jpg", "text.txt", "doc.pdf", "x.webp"):
            (self.folder / name).touch()
        (self.folder / "folder.jpg").mkdir()
        (self.folder / "broken.jpg").symlink_to("missing")
        open(os.fsencode(self.folder) + b"/bad\xff.png", "w").close()
        names = [image.name for image in files.list_images(str(self.folder))]
        self.assertEqual(len(names), 5)
        self.assertLess(names.index("b9.JPG"), names.index("b10.jpg"))
        self.assertTrue(all(name.encode("utf-8") for name in names))

    def test_list_folders(self):
        for name in ("b", "a", ".hidden"):
            (self.folder / name).mkdir()
        (self.folder / "file").touch()
        self.assertEqual([name for _path, name in files.list_folders(str(self.folder))], ["a", "b"])

    def test_names_in_all_scripts_can_be_sorted(self):
        import locale
        before = locale.setlocale(locale.LC_COLLATE)
        self.addCleanup(locale.setlocale, locale.LC_COLLATE, before)
        with contextlib.suppress(locale.Error):
            locale.setlocale(locale.LC_COLLATE, "")
        for code in (*range(0x20, 0xd800), *range(0xe000, 0x11000), *range(0x1f300, 0x1fb00), 0x20000):
            self.assertIsInstance(files.sort_key(chr(code)), bytes)
        names = ["中国 10", "中国 9", "b", "한국", "日本", "русский", "a", "ü"]
        for name in names:
            (self.folder / name).mkdir()
            Image.new("RGB", (4, 4)).save(self.folder / f"{name}.png")
        folders = [name for _path, name in files.list_folders(str(self.folder))]
        images = [image.name[:-4] for image in files.list_images(str(self.folder))]
        for found in (folders, images):
            self.assertEqual(sorted(found), sorted(names))
            self.assertLess(found.index("a"), found.index("b"))
            self.assertLess(found.index("中国 9"), found.index("中国 10"))

    def test_config_size(self):
        file = self.folder / "settings.json"
        for stored, expected in (({"enlarge": True}, "max"), ({"enlarge": False}, "normal"),
                                 ({"enlarge": True, "size": "three_quarters"}, "three_quarters"),
                                 ({"size": "huge"}, "normal"), ({"size": []}, "normal")):
            file.write_text(json.dumps(stored))
            self.assertEqual(Config(file)["size"], expected)

    def test_config_previous(self):
        file = self.folder / "settings.json"
        image, foreign = {"source": "/a.jpg"}, {"uri": "file:///b.jpg", "options": "zoom", "slideshow": True}
        for stored, previous, last_foreign in (
                ({"previous": image, "foreign": foreign}, image, foreign),
                ({"previous": foreign}, foreign, {}),
                ({"previous": {"uri": "x"}, "foreign": []}, {}, {}),
                ({"history": [foreign, image]}, image, foreign),        # old version
                ({"history": [foreign], "restore": {}}, foreign, foreign),
                ({"history": ["x"]}, {}, {})):
            file.write_text(json.dumps(stored))
            config = Config(file)
            self.assertEqual((config["previous"], config["foreign"]), (previous, last_foreign), stored)
            config.save()
            self.assertNotIn("history", file.read_text())

    def test_config_panel(self):
        file = self.folder / "settings.json"
        for stored, mode in ((True, "yes"), (False, "no"), ("centered", "centered"), ("x", "yes"), ([], "yes")):
            file.write_text(json.dumps({"avoid_panel": stored}))
            self.assertEqual(Config(file)["avoid_panel"], mode, stored)

    def test_panel_margins(self):
        from types import SimpleNamespace as Box

        from pretty_wallpaper import desktop
        screen = Box(x=100, y=0, width=1000, height=500)
        free = Box(x=100, y=0, width=900, height=450)      # panels on the right and at the bottom
        monitor = Box(get_geometry=lambda: screen, get_workarea=lambda: free)
        with mock.patch.object(desktop, "_primary_monitor", lambda: monitor):
            self.assertEqual(desktop.panel_margins(), (0, 0, 0.1, 0.1))
            self.assertEqual(desktop.panel_margins(centered=True), (0.1, 0.1, 0.1, 0.1))

    def test_config_temporary(self):
        file, session = self.folder / "settings.json", self.folder / "run" / "session.json"
        standard = {"uri": "file:///mint.jpg", "options": "zoom", "slideshow": False}
        config = Config(file, session)
        config["source"], config["folder"] = "/public.jpg", "/public"
        config.set_temporary(True)
        config["source"], config["folder"], config["foreign"] = "/secret.jpg", "/secret", standard
        config["previous"] = {"source": "/secret2.jpg"}
        config["blur"] = False
        config.save()
        self.assertNotIn("secret", file.read_text())
        again = Config(file, session)       # app restarted, same session
        self.assertEqual((again["source"], again["previous"]),
                         ("/secret.jpg", {"source": "/secret2.jpg"}))
        session.unlink()                    # computer restarted
        after = Config(file, session)
        self.assertEqual((after["source"], after["previous"], after["foreign"]), ("", {}, standard))
        self.assertEqual((after["temporary"], after["blur"]), (True, False))
        again.set_temporary(False)
        again.save()
        self.assertNotIn("secret", file.read_text())
        self.assertEqual(Config(file, session)["previous"], standard)

    def test_config_slideshow(self):
        file, session = self.folder / "settings.json", self.folder / "run" / "session.json"
        config = Config(file, session)
        config["slideshow"], config["slideshow_interval"] = "/public", 5
        config.set_temporary(True)
        config["slideshow"] = "/secret"
        config.save()
        self.assertNotIn("secret", file.read_text())
        self.assertEqual(Config(file, session)["slideshow"], "/secret")
        session.unlink()                    # computer restarted: the slideshow has ended
        after = Config(file, session)
        self.assertEqual((after["slideshow"], after["slideshow_interval"]), ("", 5))
        file.write_text('{"slideshow_interval": 7}')
        self.assertEqual(Config(file, session)["slideshow_interval"], 30)

    def test_find_images_skips_missing_files(self):
        for name in ("b.png", "a.png"):
            (self.folder / name).touch()
        paths = [str(self.folder / name) for name in ("b.png", "missing.png", "a.png")]
        self.assertEqual([image.name for image in files.find_images(paths)], ["a.png", "b.png"])

    def test_dimensions(self):
        for name in ("a.jpg", "a.png", "a.tif", "a.webp"):
            for orientation, expected in ((1, (30, 20)), (6, (20, 30))):
                exif = Image.Exif()
                exif[274] = orientation
                file = str(self.folder / name)
                Image.new("RGB", (30, 20)).save(file, exif=exif)
                image = files.find_images([file])[0]
                self.assertEqual(files.dimensions(image), expected, name)
                self.assertEqual(imaging.load_image(file).size, expected, name)
        file = self.folder / "a.svg"
        file.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"/>')
        self.assertEqual(files.dimensions(files.find_images([str(file)])[0]), (40, 10))

    def test_save_copy(self):
        self.assertEqual(saving.wallpaper_dir(self.folder), self.folder / "Wallpaper")
        (self.folder / "wallpapers").mkdir()
        folder = saving.wallpaper_dir(self.folder)
        self.assertEqual(folder.name, "wallpapers")
        saved = [saving.save_copy(io.BytesIO(b"data"), "ä" * 200, folder) for _ in range(3)]
        self.assertEqual(len(set(saved)), 3)
        self.assertTrue(all(file.read_bytes() == b"data" for file in saved))

        class Broken(io.BytesIO):
            def read(self, *_args):
                raise OSError("disk error")
        with self.assertRaises(OSError):
            saving.save_copy(Broken(), "x", folder)
        self.assertEqual(len(list(folder.iterdir())), 3)

    def test_favorites(self):
        file = self.folder / "sub" / "favorites.json"
        favorites = Favorites(file)
        for path in ("/b", "/a", os.fsdecode(b"/bad\xff"), "/b"):
            favorites.toggle(path)
        self.assertEqual(list(Favorites(file)), ["/a", os.fsdecode(b"/bad\xff")])
        file.write_text("{broken")
        self.assertEqual(len(Favorites(file)), 0)
        self.assertEqual(file.with_suffix(".broken").read_text(), "{broken")

    def test_unreadable_favorites_are_not_replaced(self):
        file = self.folder / "favorites.json"
        file.write_text('["/a"]')
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("no")):
            favorites = Favorites(file)
        self.assertEqual((len(favorites), str(favorites.error)), (0, "no"))
        self.assertRaises(OSError, favorites.toggle, "/b")
        self.assertEqual(file.read_text(), '["/a"]')

    def test_thumbnail_failures(self):
        """Only a broken image is marked as failed for all programs, not one that cannot be read."""
        from pretty_wallpaper import thumbnails
        good, broken, missing = (self.folder / name for name in ("good.png", "broken.png", "missing.png"))
        Image.new("RGB", (300, 200), "red").save(good)
        broken.write_text("x")
        loader = object.__new__(thumbnails.ThumbnailLoader)
        for path, saved, marked in ((good, 1, 0), (broken, 0, 1), (missing, 0, 0)):
            factory = mock.Mock(**{"lookup.return_value": None})
            real = thumbnails.GnomeDesktop.DesktopThumbnailFactory.new(thumbnails.Size.LARGE)
            factory.generate_thumbnail.side_effect = real.generate_thumbnail
            loader._factories = {thumbnails.Size.LARGE: factory}
            image = files.ImageFile(str(path), path.name, "image/png", 1)
            if saved:
                self.assertGreater(loader._load((image, thumbnails.Size.LARGE)).get_width(), 200)
            else:
                self.assertRaises(Exception, loader._load, (image, thumbnails.Size.LARGE))
            self.assertEqual((factory.save_thumbnail.call_count, factory.create_failed_thumbnail.call_count),
                             (saved, marked), path)

    def test_config_survives_broken_files(self):
        file = self.folder / "settings.json"
        for text in ("", "[]", '{"blur": "yes", "color": [1], "window": ["a", "b"], "other": 1}'):
            file.write_text(text)
            config = Config(file)
            self.assertIs(config["blur"], True)
            self.assertEqual((config["color"], config["window"]), ([0, 0, 0], [1280, 760]))
        config["folder"] = os.fsdecode(b"/bad\xff")
        config.save()
        self.assertEqual(Config(file)["folder"], os.fsdecode(b"/bad\xff"))
        self.assertNotIn("other", json.loads(file.read_text()))


@unittest.skipUnless(shutil.which("msgfmt") and shutil.which("xgettext"), "gettext is missing")
class Translations(unittest.TestCase):
    def test_complete_and_consistent(self):
        """Every language has every text, with the same placeholders and mnemonics."""
        sources = sorted(str(file) for file in (ROOT / "pretty_wallpaper").glob("*.py"))
        template = subprocess.run(
            ["xgettext", "--from-code=UTF-8", "--language=Python", "--keyword=_", "--keyword=ngettext:1,2",
             "-o", "-", *sources], check=True, capture_output=True).stdout
        with tempfile.TemporaryDirectory() as name:
            catalog = Path(name) / "messages.mo"

            def read(po):
                subprocess.run(["msgfmt", "--check", "-o", str(catalog), "-"], input=po, check=True)
                with catalog.open("rb") as file:
                    texts = gettext.GNUTranslations(file)._catalog
                return {key: text for key, text in texts.items() if key}

            # Fills in the original texts, because empty translations are left out.
            template = template.replace(b"CHARSET", b"UTF-8").replace(
                b"nplurals=INTEGER; plural=EXPRESSION", b"nplurals=2; plural=(n != 1)")
            english = subprocess.run(["msgen", "-"], input=template,
                                     check=True, capture_output=True).stdout
            wanted = {key[0] if isinstance(key, tuple) else key for key in read(english)}
            desktop_file = next((ROOT / "data").glob("*.desktop")).read_text("utf-8")
            languages = sorted((ROOT / "po").glob("*.po"))
            self.assertGreaterEqual(len(languages), 12)
            for file in languages:
                texts = read(file.read_bytes())
                self.assertEqual({key[0] if isinstance(key, tuple) else key for key in texts}, wanted, file)
                for key, text in texts.items():
                    original = key[0] if isinstance(key, tuple) else key
                    for mark in ("{}", "_"):
                        self.assertEqual(text.count(mark), original.count(mark), (file.name, text))
                self.assertIn(f"Comment[{file.stem}]=", desktop_file)


if __name__ == "__main__":
    unittest.main()
