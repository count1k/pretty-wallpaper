"""Runs the real window on an invisible display, with its own profile: the desktop is not touched."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BUS = """<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><policy context="default">
<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""


def child():
    """Inside the test session: choose an image, switch both options off, close the window."""
    signal.alarm(20)  # ends a hanging run, xvfb-run then cleans up
    sys.path.insert(0, str(ROOT))
    from gi.repository import GLib

    from pretty_wallpaper import app, desktop
    desktop.panel_margins = lambda centered: (0, 0.1 * centered, 0, 0.1)  # there is no panel on the test display
    application = app.App()
    results = []

    def step():
        window = application.get_active_window()
        done = window and window.grid.images and not window._requested
        if done and not results:
            results.append("started")
            window.choose(window.grid.images[0].path)
        elif done and len(results) == 1:
            results.append(desktop.current_wallpaper_uri())
            window.panel.choices["blur"][False].set_active(True)
            window.panel.switches["shadow"].set_active(False)
        elif done and len(results) == 2:
            from PIL import Image
            results.append(desktop.current_wallpaper_uri())
            with Image.open(window.config["output"]) as image:
                results.append([image.getpixel((640, y)) for y in (0, 719, 720)])
            window.panel.choices["avoid_panel"]["centered"].set_active(True)
        elif done:
            results.append(desktop.current_wallpaper_uri())
            window.close()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(100, step)
    application.run([])
    print(json.dumps(results))


def child_back():
    """Foreign wallpaper, image 0, back twice, other option, image 1, back twice."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from gi.repository import GLib

    from pretty_wallpaper import app, desktop
    before = {"uri": Path(sys.argv[2]).as_uri(), "options": "centered", "slideshow": True}
    desktop.restore(before)
    application = app.App()
    results = []

    def state():
        window = application.get_active_window()
        return [os.path.basename(window.config["source"]), desktop.snapshot() == before,
                window.panel.back_button.get_sensitive()]

    def steps(window):
        yield
        for action in (lambda: window.choose(window.grid.images[0].path),
                       window.go_back, window.go_back,
                       lambda: window.panel.switches["shadow"].set_active(False),
                       lambda: window.choose(window.grid.images[1].path),
                       window.go_back, window.go_back):
            action()
            yield
            results.append(state())
        # Back while the new image is still being created: nothing changes.
        window.choose(window.grid.images[0].path)
        window.go_back()
        yield
        results.append(state())
        window.close()

    running = []

    def step():
        window = application.get_active_window()
        if not window or not window.grid.images or window._requested:
            return GLib.SOURCE_CONTINUE
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(50, step)
    application.run([])
    print(json.dumps(results))


def child_robust():
    """Situations in which something goes wrong or happens at the same time."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from gi.repository import GLib

    from pretty_wallpaper import app, desktop, files, temporary
    base = Path(sys.argv[2])
    foreign = [{"uri": f"file:///{name}.png", "options": "zoom", "slideshow": False} for name in "ab"]
    desktop.restore(foreign[0])
    application = app.App()
    results = {}

    def steps(window):
        config, switch = window.config, window.panel.switches["temporary"]
        red, blue = (image.path for image in window.grid.images)

        def state():
            output = Path(config["output"])
            return [config["temporary"], switch.get_active(), output.parent == temporary.TEMPORARY_DIR,
                    output.exists() and desktop.current_wallpaper_uri() == output.as_uri(),
                    temporary.AUTOSTART.exists()]
        window.choose(red)
        yield
        # Another program changes the wallpaper: "Back" returns to the one of this app.
        desktop.restore(foreign[1])
        yield
        window.go_back()
        yield
        results["back"] = [os.path.basename(config["source"]), config["previous"] == foreign[1]]
        # The original image is not available: switching works nevertheless, in both directions.
        os.rename(red, base / "hidden")
        switch.set_active(True)
        results["on"] = state()
        yield
        switch.set_active(False)
        results["off"] = state()
        yield
        results["later"] = state()
        # No space left: nothing changes.
        copy, window._renderer.copy = window._renderer.copy, mock.Mock(side_effect=OSError("full"))
        switch.set_active(True)
        results["full"] = [*state(), window._error.get_visible()]
        window._renderer.copy = copy
        # A key press selects an image, "Back" follows immediately.
        window.grid._timer = GLib.timeout_add(100, window.grid._on_timeout)
        window.go_back()
        results["timer"] = window.grid._timer
        yield
        # A folder that is not available at first can be expanded later.
        tree = window.sidebar
        window._toggle_favorite_folder(str(base))
        row, = tree.get_model()[0].iterchildren()
        with mock.patch.object(files, "list_folders", side_effect=OSError("offline")):
            tree.expand_row(row.path, False)
            yield
            results["offline"] = [tree.row_expanded(row.path), row[3]]
        tree.expand_row(row.path, False)
        yield
        results["online"] = [tree.row_expanded(row.path), row[3]]
        # Close the window immediately after a click.
        window.choose(blue)
        window.close()

    running, ticks = [], [0]

    def step():
        window = application.get_active_window()
        ticks[0] += 1
        if not window or not window.grid.images or window._requested or ticks[0] % 4:
            return GLib.SOURCE_CONTINUE
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(50, step)
    application.run([])
    results["closed"] = desktop.current_wallpaper_uri()
    print(json.dumps(results))


def child_temporary():
    """Foreign wallpaper, image 0, temporary mode on, image 1. Optionally back to normal."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from gi.repository import GLib

    from pretty_wallpaper import app, desktop
    desktop.restore({"uri": Path(sys.argv[2]).as_uri(), "options": "centered", "slideshow": True})
    application = app.App()
    results = []

    def steps(window):
        temporary = window.panel.switches["temporary"]
        actions = [lambda: window.choose(window.grid.images[0].path),
                   lambda: temporary.set_active(True),
                   lambda: window.choose(window.grid.images[1].path)]
        if sys.argv[3] == "off":
            actions.append(lambda: temporary.set_active(False))
        if sys.argv[3] == "restore":
            # Twice: the second click has no effect. Then back to the image and restore again.
            actions += [window.panel._after_row.clicked, window.panel._after_row.clicked,
                        window.go_back, window.panel._after_row.clicked]
        for action in actions:
            action()
            yield
            results.append([desktop.current_wallpaper_uri(), window.panel._after_name.get_text()
                            if window.panel._after_row.get_visible() else None])
        window.close()

    running = []

    def step():
        window = application.get_active_window()
        if not window or not window.grid.images or window._requested:
            return GLib.SOURCE_CONTINUE
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(50, step)
    application.run([])
    print(json.dumps(results))


def child_favorite_folders():
    """Click on hearts in the folder tree. Report the rows below the favorites and what is open."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from gi.repository import Gdk, GLib

    from pretty_wallpaper import app, sidebar
    base = sys.argv[2]
    names = {"images": "a/Trip", "sub": "a/Trip/Sub", "other": "b/Trip"}
    paths = {key: f"{base}/{name}" for key, name in names.items()}
    sidebar._roots = lambda: [(path, os.path.basename(path), "folder") for path in
                              (f"{base}/a", f"{base}/b")]
    application = app.App()
    results = []
    clock = [1000]

    def press(tree, row, from_right, delay=1000):
        """Send a click to a row. Return True if the tree has not passed it on."""
        area = tree.get_cell_area(row.path, tree._heart_column)
        clock[0] += delay
        event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
        event.button.button, event.button.time = 1, clock[0]
        event.button.x, event.button.y = area.x + area.width - from_right, area.y + 5
        return tree._on_button_press(tree, event.button)

    def find(rows, path):
        for row in rows:
            if row[0] == path:
                return row
            found = find(row.iterchildren(), path)
            if found:
                return found
        return None

    def steps(window):
        tree = window.sidebar
        store = tree.get_model()

        def report(*more):
            selected = tree.get_selection().get_selected()[1]
            results.append([[row[1] for row in store[0].iterchildren()],
                            str(store.get_path(selected)) if selected else None,
                            window._folder == paths["images"], *more])
        for row in list(store)[1:]:
            tree.expand_row(row.path, False)
        yield
        report()
        roots = list(store)[1:]
        trip = find(roots, paths["images"])
        text, heart = press(tree, trip, 60), press(tree, trip, 20)
        double = press(tree, find(roots, paths["other"]), 20, 100)  # ignored: too fast
        yield
        report(text, heart, double, tree.row_expanded(store[0].path))
        press(tree, find(list(store)[1:], paths["other"]), 20)
        yield
        report()
        tree.get_selection().select_path("0:0")     # open the first favorite, then remove it
        yield
        report()
        press(tree, store["0:0"], 20)
        yield
        report()
        window.close()

    running, ticks = [], [0]

    def step():
        window = application.get_active_window()
        ticks[0] += 1
        if not window or not window.grid.images or ticks[0] % 3:
            return GLib.SOURCE_CONTINUE
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(100, step)
    application.run([])
    print(json.dumps(results))


def child_favorite_image():
    """Show a favorite image in its folder with a click on its symbol. Then random images."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from gi.repository import Gdk, GLib

    from pretty_wallpaper import app, desktop, sidebar
    base = sys.argv[2]
    sidebar._roots = lambda: [(base, "base", "folder")]
    application = app.App()
    results = {}

    def click(grid, x, y):
        event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
        event.button.button, event.button.x, event.button.y = 1, x, y
        return grid._on_button_press(grid, event.button)

    def steps(window):
        grid, tree = window.grid, window.sidebar
        results["favorites"] = [len(grid.images), tree.get_selection().get_selected()[1] is not None]
        x, y = grid.heart_positions[0]
        path = grid.images[0].path
        results["symbols"] = [grid._symbol_at(x + 15, y + dy)[1] for dy in (15, 50, 90)]
        wallpaper = desktop.current_wallpaper_uri()
        results["handled"] = click(grid, x + 15, y + 50)
        yield
        store, selected = tree.get_selection().get_selected()
        first, last = grid.get_visible_range()
        results["folder"] = [window._folder == os.path.dirname(path) == store[selected][0],
                             grid.selected_image() == path, len(grid.images), first[0] > 0,
                             first <= grid.get_selected_items()[0] <= last, grid.has_focus()]
        results["unchanged"] = desktop.current_wallpaper_uri() == wallpaper and not window._requested
        results["no symbol"] = grid._symbol_at(*(value + add for value, add in zip(
            grid.heart_positions[first[0]], (15, 50))))[1]
        window.random_button.clicked()
        results["selected"] = grid.selected_image() == window._requested
        yield
        one = window.config["source"]
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.window, event.key.keyval, event.key.send_event = window.get_window(), Gdk.KEY_r, True
        event.key.state = Gdk.ModifierType.CONTROL_MASK
        window.emit("key-press-event", event)
        yield
        two = window.config["source"]
        results["random"] = [one != two, grid.selected_image() == two, grid._timer,
                             os.path.dirname(two) == window._folder]
        window.close()

    running, ticks = [], [0]

    def step():
        window = application.get_active_window()
        ticks[0] += 1
        if not window or not window.grid.images or window._requested or ticks[0] % 4:
            return GLib.SOURCE_CONTINUE
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(150, step)
    application.run([])
    print(json.dumps(results))


def child_slideshow():
    """Start the slideshow, close the window, log in again, then change the wallpaper elsewhere."""
    signal.alarm(25)
    sys.path.insert(0, str(ROOT))
    from gi.repository import GLib

    from pretty_wallpaper import app, desktop, slideshow
    slideshow.CHECK = 100
    results = {}

    def run(steps, background=False):
        application = app.App(background)
        running = []

        def step():
            window = application._window
            if not window or window._requested or window._listing or not window.grid.images:
                return GLib.SOURCE_CONTINUE
            if not running:
                running.append(steps(application, window))
            return next(running[0], "end") != "end"
        source = GLib.timeout_add(300, step)
        application.run([])
        if not running:
            GLib.source_remove(source)
        return bool(running)

    def state(window):
        output = Path(window.config["output"])
        return [os.path.basename(window.config["source"]), window.get_visible(),
                output.exists() and desktop.current_wallpaper_uri() == output.as_uri(),
                slideshow.AUTOSTART.exists()]

    def first(application, window):
        button = window.slideshow_button
        results["before"] = [button.toggle.get_sensitive(), slideshow.AUTOSTART.exists()]
        button.interval.set_active_id("5")
        button.toggle.clicked()
        yield
        results["started"] = state(window)
        yield
        results["not due"] = state(window)
        window.close()
        yield
        window.config["slideshow_changed"] = 0
        yield
        yield
        results["hidden"] = state(window)
        application.activate()
        yield
        results["opened"] = [*state(window), window.background]
        window.choose(window.grid.images[0].path)     # does not end the slideshow
        yield
        results["chosen"] = [*state(window), bool(window.slideshow.folder)]
        window.panel.switches["temporary"].set_active(True)
        results["temporary"] = [*state(window), bool(window.slideshow.folder)]
        window.panel.switches["temporary"].set_active(False)
        results["permanent"] = [*state(window), bool(window.slideshow.folder)]
        # A broken image and a missing folder are skipped without a message.
        folder = window.slideshow.folder
        window.config["slideshow"], window.config["slideshow_changed"] = sys.argv[2] + "/broken", 0
        yield
        yield
        results["broken"] = [*state(window), window._error.get_visible()]
        window.config["slideshow"], window.config["slideshow_changed"] = "/missing", 0
        yield
        yield
        results["missing"] = [*state(window), window._error.get_visible()]
        window.config["slideshow"] = folder
        window.config.save()
        application.quit()      # like the end of the session

    def login(application, window):
        results["login"] = [*state(window), window.background]
        window.config["slideshow_changed"] = 0
        yield
        yield
        results["login later"] = state(window)
        desktop.restore({"uri": "file:///other.png", "options": "zoom", "slideshow": False})

    run(first)
    run(login, background=True)
    results["ended"] = [slideshow.AUTOSTART.exists(), desktop.current_wallpaper_uri()]
    results["nothing to do"] = run(login, background=True)
    print(json.dumps(results))


def child_slideshow_robust():
    """The user, other programs and slow folders interfere with the slideshow."""
    signal.alarm(30)
    sys.path.insert(0, str(ROOT))
    import time

    from gi.repository import Gdk, GLib, Gtk

    from pretty_wallpaper import app, desktop, files, slideshow, temporary
    slideshow.CHECK = 100
    base, results, list_images = Path(sys.argv[2]), {}, files.list_images
    images, broken = str(base / "images"), str(base / "broken" / "a.png")
    application = app.App()

    def foreign(name):
        desktop.restore({"uri": f"file:///{name}.png", "options": "zoom", "slideshow": False})

    def wait(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            yield

    def slow(folder):
        found = list_images(folder)
        time.sleep(1)
        return found

    def steps(window):
        config, toggle = window.config, window.slideshow_button.toggle

        def until(condition):
            while not condition():
                yield

        def idle():
            return not window._requested and not window._listing
        foreign("a")
        # There is nothing to show in an empty folder.
        window.open_folder(str(base / "empty"))
        results["empty"] = [toggle.get_sensitive()]
        yield from wait(0.3)
        results["empty"].append(toggle.get_sensitive())
        window.open_folder(images)
        yield from until(lambda: window.grid.images)
        # Another program changes the wallpaper while the first image is being created.
        toggle.clicked()
        yield from until(lambda: window._slide)
        foreign("b")
        yield from wait(0.5)
        results["foreign"] = [window.slideshow.folder, desktop.current_wallpaper_uri()]
        # An option is changed, then the slideshow is stopped: the pending image is cancelled.
        toggle.clicked()
        yield from until(lambda: window._slide)
        window.panel.switches["shadow"].set_active(False)
        toggle.clicked()
        yield from wait(0.5)
        results["stopped"] = [window._requested, desktop.current_wallpaper_uri()]
        # The user chooses an image while the folder is being read.
        toggle.clicked()
        yield from until(idle)
        with mock.patch.object(files, "list_images", slow):
            config["slideshow_changed"] = 0
            yield from until(lambda: window._listing)
            chosen, = (image.path for image in window.grid.images if image.path != config["source"])
            window.choose(chosen)
            yield from wait(1.5)
            results["chosen"] = config["source"] == chosen
            # A folder that does not respond does not block the next slideshow.
            config["slideshow_changed"] = 0
            yield from until(lambda: window._listing)
            toggle.clicked()
        toggle.clicked()
        yield from wait(0.6)
        results["not blocked"] = config["source"] != chosen
        # An error of the user's own choice is shown, although the window has been closed.
        window.choose(broken)
        window.close()
        yield from until(idle)
        results["error"] = [window.get_visible(), window._error.get_visible(), window.background]
        config["slideshow_changed"] = 0
        yield from wait(0.5)
        results["error"].append(window._error.get_visible())
        # The folder was not available when the window was hidden.
        os.rename(images, images + "2")
        window.open_folder(images)
        yield from wait(0.2)
        window.close()
        os.rename(images + "2", images)
        second = subprocess.Popen([str(ROOT / "pretty-wallpaper"), slideshow.OPTION])
        yield from until(lambda: second.poll() is not None)
        results["second start"] = [second.returncode, window.get_visible()]
        application.activate()
        yield from wait(0.3)
        results["back"] = [window.get_visible(), len(window.grid.images)]
        # Temporary mode is not possible: no endless attempts.
        toggle.clicked()
        window.panel.switches["temporary"].set_active(True)
        with mock.patch.object(temporary, "schedule", side_effect=OSError("full")) as schedule:
            toggle.clicked()
            yield from wait(1)
            results["attempts"] = schedule.call_count
        toggle.clicked()
        # The second half of a double click on the folder symbol hits nothing.
        grid = window.grid
        window._toggle_favorite(images + "/x.png")
        window.open_folder("favorites:")
        yield from until(lambda: grid.heart_positions)
        event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
        event.button.button, event.button.time = 1, 1000
        event.button.x, event.button.y = (value + add for value, add in zip(grid.heart_positions[0], (15, 50)))
        grid._on_button_press(grid, event.button)
        yield from until(lambda: grid.heart_positions)
        event.button.time = 1100
        results["double"] = [window._folder == images, grid._on_button_press(grid, event.button)]
        event.button.time = 9000
        results["double"].append(grid._on_button_press(grid, event.button))
        # The folder is not in the tree: moving the focus must not open another one.
        window.show_in_folder(str(base / ".hidden" / "x.png"))
        yield from wait(0.3)
        for _index in range(8):
            window.child_focus(Gtk.DirectionType.TAB_FORWARD)
            yield
        results["hidden"] = window._folder == str(base / ".hidden")
        window.close()

    running = []

    def step():
        window = application._window
        if not running:
            if not window or not window.grid.images:
                return GLib.SOURCE_CONTINUE
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(5, step)
    application.run([])
    print(json.dumps(results))


def child_help():
    """Open the help window with F1, twice, and close it with Escape. Then open the About dialog."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    from pretty_wallpaper import app
    from gi.repository import Gdk, GLib, Gtk  # after the package, which chooses the versions
    application = app.App()
    results = []

    def press(window, key):
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.window, event.key.keyval, event.key.send_event = window.get_window(), key, True
        window.emit("key-press-event", event)

    def steps(window):
        press(window, Gdk.KEY_F1)
        first = window._help
        yield
        press(window, Gdk.KEY_F1)
        results.append(first.get_visible() and window._help is first)
        press(first, Gdk.KEY_Escape)
        yield
        results.append(window._help is None)
        window.show_about()
        yield
        dialog, = (item for item in Gtk.Window.list_toplevels() if isinstance(item, Gtk.AboutDialog))
        results.append([dialog.get_version(), dialog.get_website()])
        dialog.response(Gtk.ResponseType.DELETE_EVENT)
        yield
        window.close()

    running = []

    def step():
        window = application.get_active_window()
        if not running:
            running.append(steps(window))
        return next(running[0], "end") != "end"

    GLib.timeout_add(500, step)
    application.run([])
    print(json.dumps(results))


def child_languages():
    """Report the width of the right column and of the help window in every language."""
    signal.alarm(20)
    sys.path.insert(0, str(ROOT))
    import gettext
    import io

    from gi.repository import Gtk

    from pretty_wallpaper import help, panel
    from pretty_wallpaper.config import Config
    results = {}
    for file in sorted((ROOT / "po").glob("*.po")):
        compiled = subprocess.run(["msgfmt", "-o", "-", str(file)], check=True, capture_output=True).stdout
        panel._ = help._ = gettext.GNUTranslations(io.BytesIO(compiled)).gettext
        window = Gtk.Window()
        window.add(panel.Panel(Config()))
        window.get_child().show_all()
        window.get_child().show_after_restart("file:///x.png", "x.png")
        help_window = help.HelpWindow(window)
        results[file.stem] = (window.get_child().get_preferred_width()[0],
                              help_window.get_child().get_preferred_width()[0],
                              window.get_child().get_child().get_preferred_height()[1])
    print(json.dumps(results))


@unittest.skipUnless(shutil.which("xvfb-run") and shutil.which("dbus-run-session"), "xvfb is missing")
class Ui(unittest.TestCase):
    @contextlib.contextmanager
    def run_child(self, *arguments, more_files=None):
        """Yield the profile folder and the result of the child."""
        from PIL import Image
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
            profile = Path(name)
            for folder in ("config/pretty-wallpaper", "data", "cache", "run", "images"):
                (profile / folder).mkdir(parents=True, mode=0o700)
            Image.new("RGB", (400, 1000), "red").save(profile / "images" / "red.png")
            Image.new("RGB", (400, 300), "blue").save(profile / "images" / "x.png")
            (profile / "config/pretty-wallpaper/settings.json").write_text(
                json.dumps({"folder": str(profile / "images")}))
            for path, content in (more_files or {}).items():
                (profile / path).parent.mkdir(parents=True, exist_ok=True)
                (profile / path).write_bytes(content(profile))
            (profile / "bus.conf").write_text(BUS)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER")}
            env.update(XDG_CONFIG_HOME=f"{name}/config", XDG_DATA_HOME=f"{name}/data",
                       XDG_CACHE_HOME=f"{name}/cache", XDG_RUNTIME_DIR=f"{name}/run",
                       GSETTINGS_BACKEND="keyfile", GIO_USE_VFS="local")
            run = subprocess.run(
                ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", "dbus-run-session",
                 f"--config-file={profile}/bus.conf", sys.executable, __file__,
                 *(argument.format(profile=name) for argument in arguments)],
                env=env, capture_output=True, text=True, timeout=40)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.env = env
            yield profile, json.loads(run.stdout.splitlines()[-1])

    def test_back(self):
        with self.run_child("child_back", "{profile}/images/x.png") as (profile, results):
            # source, foreign wallpaper restored, button active
            red, blue, foreign = ["red.png", False, True], ["x.png", False, True], ["", True, True]
            self.assertEqual(results, [red, foreign, red, red, blue, red, blue, blue])
            self.assertEqual(len(list((profile / "data/pretty-wallpaper").iterdir())), 1)

    def gsettings(self, *arguments):
        return subprocess.run(["gsettings", *arguments], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def login(self, profile):
        """Do what the session does with the autostart entry."""
        from gi.repository import GLib
        entry = GLib.KeyFile()
        entry.load_from_file(str(profile / "config/autostart/pretty-wallpaper-restore.desktop"), 0)
        command = GLib.shell_parse_argv(entry.get_string("Desktop Entry", "Exec"))[1]
        subprocess.run(command, env=self.env, check=True)

    def test_temporary(self):
        schema = "org.cinnamon.desktop.background"
        with self.run_child("child_temporary", "{profile}/images/x.png", "on") as (profile, results):
            data, run = profile / "data/pretty-wallpaper", profile / "run/pretty-wallpaper"
            self.assertTrue(results[0][0].startswith(data.as_uri()))
            for uri, _after in results[1:]:
                self.assertTrue(uri.startswith(run.as_uri()))
            self.assertIsNone(results[0][1])
            self.assertTrue(results[2][1].endswith("x.png"))
            self.assertEqual([file.name for file in data.iterdir()], ["restore.sh"])
            self.assertEqual(len(list(run.glob("*.png"))), 1)
            shutil.rmtree(run)
            self.login(profile)
            self.assertEqual(self.gsettings("get", schema, "picture-uri"),
                             f"'{(profile / 'images/x.png').as_uri()}'")
            self.assertEqual(self.gsettings("get", schema, "picture-options"), "'centered'")
            self.assertEqual(self.gsettings("get", schema + ".slideshow", "slideshow-enabled"), "true")
            self.assertEqual(list(data.iterdir()) + list((profile / "config/autostart").iterdir()), [])

    def test_temporary_keeps_a_newer_foreign_wallpaper(self):
        schema = "org.cinnamon.desktop.background"
        with self.run_child("child_temporary", "{profile}/images/x.png", "on") as (profile, _results):
            self.gsettings("set", schema, "picture-uri", "file:///other.png")
            self.login(profile)
            self.assertEqual(self.gsettings("get", schema, "picture-uri"), "'file:///other.png'")

    def test_restore_original_by_click(self):
        schema = "org.cinnamon.desktop.background"
        with self.run_child("child_temporary", "{profile}/images/x.png", "restore") as (profile, results):
            original = (profile / "images/x.png").as_uri()
            uris = [uri for uri, _after in results[2:]]
            self.assertEqual([uri == original for uri in uris], [False, True, True, False, True])
            self.assertEqual(self.gsettings("get", schema, "picture-options"), "'centered'")
            self.assertEqual(self.gsettings("get", schema + ".slideshow", "slideshow-enabled"), "true")
            self.assertEqual(list((profile / "run/pretty-wallpaper").glob("*.png")), [])
            self.assertEqual(list((profile / "config/autostart").iterdir()), [])

    def test_temporary_off_makes_the_wallpaper_permanent(self):
        with self.run_child("child_temporary", "{profile}/images/x.png", "off") as (profile, results):
            files = list((profile / "data/pretty-wallpaper").iterdir())
            self.assertEqual([file.as_uri() for file in files], [results[-1][0]])
            self.assertEqual(list((profile / "config/autostart").iterdir()), [])
            self.assertEqual(list((profile / "run/pretty-wallpaper").iterdir()), [])

    def test_favorite_folders(self):
        def image(profile):
            return (profile / "images/x.png").read_bytes()
        more = {"tree/a/Trip/x.png": image, "tree/a/Trip/Sub/x.png": image, "tree/b/Trip/x.png": image,
                "config/pretty-wallpaper/settings.json":
                    lambda profile: json.dumps({"folder": f"{profile}/tree/a/Trip"}).encode()}
        with self.run_child("child_favorite_folders", "{profile}/tree", more_files=more) as (profile, results):
            start, first, second, opened, removed = results
            self.assertEqual(start, [[], "1:0", True])
            self.assertEqual(first, [["Trip"], "1:0", True, False, True, True, True])
            self.assertEqual(second, [["Trip (a)", "Trip (b)"], "1:0", True])
            self.assertEqual(opened, [["Trip (a)", "Trip (b)"], "0:0", True])
            self.assertEqual(removed, [["Trip"], "1:0", True])  # still open, selected in the tree
            stored = (profile / "config/pretty-wallpaper/favorite-folders.json").read_text()
            self.assertEqual(json.loads(stored), [f"{profile}/tree/b/Trip"])

    def test_favorite_image_in_its_folder_and_random(self):
        def image(profile):
            return (profile / "images/x.png").read_bytes()
        more = {f"tree/a/b/{number:02}.png": image for number in range(60)}
        more["config/pretty-wallpaper/favorites.json"] = \
            lambda profile: json.dumps([f"{profile}/tree/a/b/50.png"]).encode()
        more["config/pretty-wallpaper/settings.json"] = lambda _profile: b'{"folder": "favorites:"}'
        with self.run_child("child_favorite_image", "{profile}/tree", more_files=more) as (_profile, results):
            self.assertEqual(results["favorites"], [1, True])
            self.assertEqual(results["symbols"], ["heart-clicked", "folder-clicked", None])
            self.assertTrue(results["handled"])
            self.assertEqual(results["folder"], [True, True, 60, True, True, True])
            self.assertTrue(results["unchanged"])
            self.assertIsNone(results["no symbol"])
            self.assertTrue(results["selected"])
            self.assertEqual(results["random"], [True, True, 0, True])

    def test_slideshow(self):
        with self.run_child("child_slideshow", "{profile}",
                            more_files={"broken/a.png": lambda _profile: b"broken"}) as (profile, results):
            self.assertEqual(results["before"], [True, False])
            one = results["started"][0]
            two, = {"red.png", "x.png"} - {one}
            self.assertEqual(results["started"], [one, True, True, True])
            self.assertEqual(results["not due"], results["started"])
            self.assertEqual(results["hidden"], [two, False, True, True])
            self.assertEqual(results["opened"], [two, True, True, True, False])
            self.assertEqual(results["chosen"], ["red.png", True, True, True, True])
            self.assertEqual(results["temporary"], ["red.png", True, True, False, True])
            self.assertEqual(results["permanent"], results["chosen"])
            self.assertEqual(results["broken"], ["red.png", True, True, True, False])
            self.assertEqual(results["missing"], results["broken"])
            self.assertEqual(results["login"], ["red.png", False, True, True, True])
            self.assertEqual(results["login later"], ["x.png", False, True, True])
            self.assertEqual(results["ended"], [False, "file:///other.png"])
            self.assertFalse(results["nothing to do"])
            settings = json.loads((profile / "config/pretty-wallpaper/settings.json").read_text())
            self.assertEqual((settings["slideshow"], settings["slideshow_interval"]), ("", 5))

    def test_slideshow_robust(self):
        def image(profile):
            return (profile / "images/x.png").read_bytes()
        more = {"broken/a.png": lambda _profile: b"broken", "empty/a.txt": lambda _profile: b"",
                ".hidden/x.png": image}
        with self.run_child("child_slideshow_robust", "{profile}", more_files=more) as (_profile, results):
            self.assertEqual(results["empty"], [False, False])
            self.assertEqual(results["foreign"], ["", "file:///b.png"])
            self.assertEqual(results["stopped"], [None, "file:///b.png"])
            self.assertTrue(results["chosen"])
            self.assertTrue(results["not blocked"])
            self.assertEqual(results["error"], [True, True, False, True])
            self.assertEqual(results["second start"], [0, False])
            self.assertEqual(results["back"], [True, 2])
            self.assertEqual(results["attempts"], 1)
            self.assertEqual(results["double"], [True, True, False])
            self.assertTrue(results["hidden"])

    def test_robust(self):
        with self.run_child("child_robust", "{profile}") as (profile, results):
            self.assertEqual(results["back"], ["red.png", True])
            self.assertEqual(results["on"], [True, True, True, True, True])
            self.assertEqual(results["off"], [False, False, False, True, False])
            self.assertEqual(results["later"], results["off"])
            self.assertEqual(results["full"], [*results["off"], True])
            self.assertEqual(results["timer"], 0)
            self.assertEqual((results["offline"], results["online"]), ([False, False], [True, True]))
            # The wallpaper that was requested last has been finished.
            file, = (profile / "data/pretty-wallpaper").glob("*.png")
            self.assertEqual(results["closed"], file.as_uri())
            settings = json.loads((profile / "config/pretty-wallpaper/settings.json").read_text())
            self.assertEqual((os.path.basename(settings["source"]), settings["output"]), ("x.png", str(file)))

    def test_help_and_about(self):
        from pretty_wallpaper import VERSION, WEBSITE
        with self.run_child("child_help") as (_profile, results):
            self.assertEqual(results, [True, True, [VERSION, WEBSITE]])

    @unittest.skipUnless(shutil.which("msgfmt"), "gettext is missing")
    def test_all_languages_fit(self):
        """A long text would make the right column wider."""
        with self.run_child("child_languages") as (_profile, results):
            self.assertGreaterEqual(len(results), 12)
            for language, (panel, help_window, height) in results.items():
                self.assertLessEqual(panel, 300, language)  # 280 in English; depends on the font
                self.assertLessEqual(help_window, 620, language)
                # Visible without scrolling in a window of the default size
                self.assertLessEqual(height, 717, language)

    def test_choose_and_switch(self):
        from PIL import Image
        with self.run_child("child") as (profile, (_started, first, second, pixels, last)):
            self.assertEqual(len({first, second, last}), 3)
            self.assertEqual(pixels, [[255, 0, 0], [255, 0, 0], [0, 0, 0]])
            files = list((profile / "data/pretty-wallpaper").iterdir())
            self.assertEqual([file.as_uri() for file in files], [last])  # old one is deleted
            with Image.open(files[0]) as result:
                self.assertEqual(result.size, (1280, 800))
                self.assertEqual(result.getpixel((0, 0)), (0, 0, 0))
                self.assertEqual(result.getpixel((640, 79)), (0, 0, 0))     # centered
                self.assertEqual(result.getpixel((640, 80)), (255, 0, 0))
                self.assertEqual(result.getpixel((640, 719)), (255, 0, 0))
                self.assertEqual(result.getpixel((640, 720)), (0, 0, 0))
            settings = json.loads((profile / "config/pretty-wallpaper/settings.json").read_text())
            self.assertEqual((settings["blur"], settings["shadow"], settings["avoid_panel"]),
                             (False, False, "centered"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child()
    elif sys.argv[1:2] == ["child_back"]:
        child_back()
    elif sys.argv[1:2] == ["child_favorite_folders"]:
        child_favorite_folders()
    elif sys.argv[1:2] == ["child_favorite_image"]:
        child_favorite_image()
    elif sys.argv[1:2] == ["child_slideshow_robust"]:
        child_slideshow_robust()
    elif sys.argv[1:2] == ["child_slideshow"]:
        child_slideshow()
    elif sys.argv[1:2] == ["child_robust"]:
        child_robust()
    elif sys.argv[1:2] == ["child_help"]:
        child_help()
    elif sys.argv[1:2] == ["child_languages"]:
        child_languages()
    elif sys.argv[1:2] == ["child_temporary"]:
        child_temporary()
    else:
        unittest.main()
