"""Tests for the look and the small scripts of the agent screens.
Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

STICK = Path(__file__).resolve().parents[1] / "stick"
ROOT = STICK / "root"
SIZE = "1440x900"


def load_space():
    path = str(ROOT / "usr/local/bin/t3os-space")
    loader = importlib.machinery.SourceFileLoader("t3os_space", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("t3os_space", loader))
    sys.dont_write_bytecode, before = True, sys.dont_write_bytecode
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


class DesktopTests(unittest.TestCase):
    def test_every_file_has_the_same_screen_size(self):
        for name in ("root/etc/systemd/user/t3os-display.service", "root/usr/local/bin/t3os-space",
                     "root/usr/local/lib/t3os/panel", "root/usr/local/lib/t3os/desktop_mcp.py", "desktop.sh"):
            with self.subTest(name=name):
                text = (STICK / name).read_text()
                self.assertIn(SIZE, text)
                # desktop.sh names the size from before 0.0.1 once, to find the old picture.
                self.assertEqual(set(re.findall(r"\b\d{4}x\d{3,4}\b", text)) - {SIZE},
                                 {"1280x800"} if name == "desktop.sh" else set())
        header = (ROOT / "usr/local/share/t3os/desktop.png").read_bytes()[16:24]
        self.assertEqual("%dx%d" % struct.unpack(">II", header), SIZE)

    def test_the_main_screen_waits_only_for_a_gpu_that_can_get_a_render_node(self):
        unit = (ROOT / "etc/systemd/user/t3os-display.service").read_text()
        command = re.search(r"^ExecStart=/bin/sh -c '(.*?)'$", unit, re.M | re.S).group(1)
        network, qemu = "00:03.0 0200: 8086:100e", "00:02.0 0300: 1234:1111 (rev 02)"
        aspeed, intel = "03:00.0 0300: 1a03:2000 (rev 41)", "00:02.0 0300: 8086:46a6 (rev 0c)"
        nvidia = "01:00.0 0302: 10de:2684 (rev a1)"
        for chips, waits in (((), False), ((network,), False), ((network, qemu), False), ((aspeed,), False),
                             ((intel,), True), ((aspeed, nvidia), True), (None, True)):
            with self.subTest(chips=chips), tempfile.TemporaryDirectory() as tmp:
                run = command.replace("\\\n", "").replace("$$", "$").replace("/dev/dri", tmp)
                run = run.replace("/usr/bin/Xvnc", "echo")
                # The driver makes the render node during the first wait.
                lspci = "return 127" if chips is None else f"echo '{chr(10).join(chips)}'"
                tools = f"lspci() {{ {lspci}; }}\nsleep() {{ touch {tmp}/renderD128; }}\n"
                out = subprocess.check_output(["sh", "-c", tools + run], text=True)
                self.assertTrue(out.startswith(":99 "), out[:20])
                self.assertEqual(f"-rendernode {tmp}/renderD128" in out, waits, out)

    def test_the_bar_and_the_windows_mark_the_active_one_with_the_same_colors(self):
        bar = (ROOT / "etc/xdg/t3os/tint2rc").read_text()
        theme = (ROOT / "usr/local/share/themes/t3os/openbox-3/themerc").read_text()
        for key in ("window.active.title.separator.color", "window.active.title.bg.color"):
            color = re.search(rf"^{re.escape(key)}: (#\w{{6}})$", theme, re.M).group(1)
            self.assertIn(f"= {color} 100", bar)

    def test_each_font_has_its_license(self):
        fonts = ROOT / "usr/local/share/fonts/t3os"
        for font in fonts.glob("*.ttf"):
            text = (fonts / f"OFL-{font.stem.split('-')[0]}.txt").read_text()
            self.assertIn("SIL OPEN FONT LICENSE", text)

    def test_a_new_picture_replaces_the_old_one_also_when_its_file_is_older(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, tools = Path(tmp, "home"), Path(tmp, "bin")
            (home / ".config/t3os").mkdir(parents=True)
            tools.mkdir()
            for name in ("xrdb", "feh", "tint2"):
                (tools / name).write_text("#!/bin/sh\n")
            # Stands in for ImageMagick: the copy is the picture, and a log counts the runs.
            (tools / "magick").write_text('#!/bin/sh\nfor last; do :; done\ncp "$1" "${last#png:}"\necho run >>"$HOME/runs"\n'
                                           'if [ -e "$HOME/next" ]; then mv "$HOME/next" "$1"; fi\n')
            for tool in tools.iterdir():
                tool.chmod(0o755)
            picture, copy = home / ".config/t3os/wallpaper.png", home / ".cache/t3os/wallpaper.png"

            def panel():
                env = {"HOME": str(home), "PATH": f"{tools}:{os.environ['PATH']}"}
                subprocess.run(["sh", str(ROOT / "usr/local/lib/t3os/panel"), "agent"], env=env, check=True)
                return copy.read_text(), len((home / "runs").read_text().split())

            picture.write_text("first")
            self.assertEqual(panel(), ("first", 1))
            self.assertEqual(panel(), ("first", 1))  # the copy is kept
            picture.write_text("second")
            os.utime(picture, (1_000_000_000, 1_000_000_000))  # as `mv` and `cp -p` leave an old file
            self.assertEqual(panel(), ("second", 2))
            self.assertEqual(panel(), ("second", 2))
            (home / "next").write_text("third")  # the picture changes while magick works
            picture.write_text("second again")
            os.utime(home / "next", (1_000_000_100, 1_000_000_100))
            self.assertEqual(panel(), ("second again", 3))
            self.assertEqual(panel(), ("third", 4))
            self.assertEqual((panel(), sorted(os.listdir(copy.parent))), (("third", 4), ["wallpaper.png"]))

    @unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
    def test_hold_closes_the_connection_on_enter_eof_and_interrupt(self):
        space = load_space()
        for end, code in (("", None), (EOFError(), "t3os-space hold: standard input closed"),
                          (KeyboardInterrupt(), 130)):
            with self.subTest(end=end), mock.patch.object(sys, "argv", ["t3os-space", "hold"]), \
                    mock.patch.object(space, "connect") as connect, \
                    mock.patch.object(space, "request", return_value={"n": 1}), \
                    mock.patch("builtins.input", side_effect=[end]), redirect_stdout(io.StringIO()):
                if code is None:
                    space.main()
                else:
                    with self.assertRaises(SystemExit) as stopped:
                        space.main()
                    self.assertEqual(stopped.exception.code, code)
                connect.return_value.__exit__.assert_called_once()

    @unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
    def test_hold_stops_when_the_daemon_cannot_create_a_space(self):
        space = load_space()
        with mock.patch.object(sys, "argv", ["t3os-space", "hold"]), \
                mock.patch.object(space, "connect") as connect, \
                mock.patch.object(space, "request", return_value={"error": "all 40 spaces are in use"}), \
                mock.patch("builtins.input") as wait, self.assertRaises(SystemExit) as stopped:
            space.main()
        self.assertEqual(stopped.exception.code, "all 40 spaces are in use")
        wait.assert_not_called()
        connect.return_value.__exit__.assert_called_once()

    @unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
    def test_the_menu_lists_the_screens_and_works_without_the_daemon(self):
        space = load_space()
        for live, first in (({"1": "Claude · a&b_c"}, "1  Claude · a&b__c"), (OSError(), "None right now")):
            with self.subTest(first=first), io.StringIO() as out, redirect_stdout(out), \
                    mock.patch.object(sys, "argv", ["t3os-space", "menu"]), \
                    mock.patch.object(space, "live", side_effect=[live]):
                space.main()
                labels = [i.get("label") for i in ET.fromstring(out.getvalue()).iter("item")]
                self.assertEqual(labels, [first, "Browser", "Terminal"])

    @unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
    def test_the_menu_works_without_the_folder_of_the_screens(self):
        space = load_space()
        with tempfile.TemporaryDirectory() as tmp, io.StringIO() as out, redirect_stdout(out), \
                mock.patch.object(sys, "argv", ["t3os-space", "menu"]), \
                mock.patch.object(space, "DIR", f"{tmp}/t3os-spaces"):
            space.main()  # own_dir stops with SystemExit, not OSError
            labels = [i.get("label") for i in ET.fromstring(out.getvalue()).iter("item")]
        self.assertEqual(labels, ["None right now", "Browser", "Terminal"])

    def test_chrome_fills_the_screen_unless_the_caller_sets_a_size(self):
        script = (ROOT / "usr/local/bin/google-chrome").read_text().replace("exec /usr/bin/google-chrome-stable", "echo")
        def run(*args, display=":101"):
            env = {"PATH": "/usr/bin:/bin", **({"DISPLAY": display} if display else {})}
            return subprocess.run(["sh", "-c", script, "google-chrome", *args], env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()
        self.assertEqual(run("http://a/"), "--start-maximized http://a/")
        for args in (["--window-size=860,770", "x"], ["--headless=new", "x"], ["--kiosk"], ["--start-fullscreen"]):
            self.assertEqual(run(*args), " ".join(args))
        self.assertEqual(run("x", display=None), "x")

    def test_only_provisioning_enables_screen_services(self):
        sbin = ROOT / "usr/local/sbin"
        setup = (sbin / "t3os-desktop-setup").read_text().replace("/etc/", "./etc/") \
            .replace("/usr/local/lib/t3os/packages.sh", "./packages.sh")
        firstboot = (sbin / "t3os-firstboot").read_text()
        desktop = firstboot.split("\ndesktop() {", 1)[1].split("}", 1)[0]
        mocks = r"""
apt-get() { :; }
usermod() { :; }
glib-compile-schemas() { :; }
google-chrome-stable() { :; }
systemctl() {
    echo "$*"
    return "$status"
}
"""
        units = [f"t3os-{name}.service" for name in ("display", "wm", "panel", "spaced")]

        def run(root, command, status=0):
            return subprocess.run(["bash", "-ec", 'one_apt() { "$@"; }\n' + command], cwd=root,
                                  capture_output=True, text=True, env={
                                      "PATH": "/usr/bin:/bin", "T3OS_USER": "tester", "status": str(status)})

        # None is first boot. Existing installations need no new marker, even with all units off.
        for off in (None, [], *([unit] for unit in units), units, units[2:]):
            with self.subTest(off=off), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for folder in ("etc/xdg/openbox", "etc/xdg/t3os", "etc/t3os"):
                    (root / folder).mkdir(parents=True)
                (root / "etc/xdg/openbox/rc.xml").touch()
                (root / "etc/t3os/settings").touch()
                (root / "etc/t3os/AGENTS.md").write_text("notes \U0001F6A8", encoding="utf-8")
                shutil.copy(ROOT / "usr/local/lib/t3os/packages.sh", root)
                (root / "setup").write_text(mocks + setup)
                user = root / "etc/systemd/user"
                wants = user / "default.target.wants"
                wants.mkdir(parents=True)
                for unit in units:
                    shutil.copy(ROOT / "etc/systemd/user" / unit, user)

                if off is None:
                    provision = desktop.replace("/usr/local/sbin/t3os-desktop-setup", "bash ./setup")
                    result = run(root, provision)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.split(), ["--global", "enable", *units])
                    self.assertEqual(run(root, provision, status=42).returncode, 42)
                    continue

                enabled = set(units) - set(off)
                for unit in enabled:
                    (wants / unit).symlink_to(user / unit)
                if off == units[2:]:
                    (user / units[-1]).unlink()
                    (user / units[-1]).symlink_to("/dev/null")
                result = run(root, "bash ./setup")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual({link.name for link in wants.iterdir()}, enabled)
                if off == units[2:]:
                    self.assertEqual(os.readlink(user / units[-1]), "/dev/null")
                self.assertIn("notes \U0001F6A8", (root / "etc/codex/managed_config.toml").read_text(encoding="utf-8"))

    def test_setup_does_not_take_our_chrome_wrapper_for_chrome(self):
        setup = (ROOT / "usr/local/sbin/t3os-desktop-setup").read_text()
        self.assertNotRegex(setup, r"command -v google-chrome\b(?!-stable)")

    def test_openbox_has_no_keys_for_programs_that_t3os_does_not_install(self):
        setup = (ROOT / "usr/local/sbin/t3os-desktop-setup").read_text()
        command = re.search(r"^sed -e .*?(?= /etc/xdg/openbox/rc\.xml >)", setup, re.M | re.S).group()
        keys = {"A-F4": "", "A-Print": "scrot -s", "A-Tab": "", "W-e": "kfmclient openProfile", "Print": "scrot"}
        ubuntu = "".join(f'<keybind key="{key}">\n<action name="Execute"><command>{program}</command></action>\n</keybind>\n'
                         for key, program in keys.items())
        config = subprocess.run(["bash", "-c", command], check=True, capture_output=True, text=True,
                                input=f"<openbox_config>\n<keyboard>\n{ubuntu}</keyboard>\n</openbox_config>\n").stdout
        self.assertEqual([key.get("key") for key in ET.fromstring(config).iter("keybind")], ["A-F4", "A-Tab", "W-a"])

    def test_openbox_does_not_bind_its_shortcuts_again_when_text_changes_the_keyboard(self):
        setup = (ROOT / "usr/local/sbin/t3os-desktop-setup").read_text()
        command = re.search(r"^sed -e .*?(?= /etc/xdg/openbox/rc\.xml >)", setup, re.M | re.S).group()
        config = subprocess.run(["bash", "-c", command], check=True, capture_output=True, text=True,
                                input="<openbox_config>\n<keyboard>\n</keyboard>\n</openbox_config>\n").stdout
        self.assertEqual(ET.fromstring(config).findtext("keyboard/rebindOnMappingNotify"), "no")

    def test_the_login_screen_has_plain_lines_for_programs(self):
        script = (ROOT / "usr/local/lib/t3os/console").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            script = script.replace("/etc/issue.d", f"{tmp}/issue.d") \
                .replace("/usr/local/lib/t3os/release", "echo 'Alpha Release 0.0.1 (abcdef0)'")
            subprocess.run(["bash", "-c", script, "console", "ready: ssh a@b", "installing x"], check=True)
            issue = Path(tmp, "issue.d/t3os.issue").read_text()
            bars = {}
            for status in ("installing x", "waiting for internet (Wi-Fi or Ethernet)", r"codex failed, retrying in 20 s: a\nb",
                           "waiting for internet: no network card found.", "dev tools incomplete (see x): ssh a@b"):
                subprocess.run(["bash", "-c", script, "console", status, "one", "two"], check=True)
                shown = Path(tmp, "issue.d/t3os.issue").read_text()
                bars[status] = re.search(r"\x1b\[\d+;(\d+)m  (\S.*?) +\x1b", shown).groups()
                self.assertIn("  t3os: " + status.replace("\\", "\\\\") + "\n", shown)  # agetty reads \n
            subprocess.run(["bash", "-c", script, "console", "installing x: y", *"123456789"], check=True,
                           env={**os.environ, "minutes": "12"})
            self.assertIn("  SETTING UP: STEP 10 OF 10, 12 MIN  ", Path(tmp, "issue.d/t3os.issue").read_text())
        self.assertEqual(re.findall(r"^t3os .*$", issue, re.M), ["t3os Alpha Release 0.0.1 (abcdef0)"])
        self.assertEqual(re.findall(r"^  t3os: .*$", issue, re.M), ["  t3os: ready: ssh a@b"])
        self.assertIn("Ubuntu 26.04 \\n (\\l)\n", issue)
        self.assertIn("■ installing x", issue)
        self.assertRegex(issue, r"\x1b\[30;42m  READY ")  # green
        self.assertEqual(list(bars.values()), [
            ("45", "SETTING UP: STEP 3 OF 10"), ("43", "NO INTERNET YET"), ("43", "A STEP FAILED. IT TRIES AGAIN BY ITSELF"),
            ("43", "NO NETWORK CARD FOUND"), ("43", "READY, BUT SOMETHING IS MISSING")])
        firstboot = (ROOT / "usr/local/sbin/t3os-firstboot").read_text()
        self.assertEqual(len(re.findall(r"^ *(?:try_)?step \w+ \"", firstboot, re.M)), 10)  # `steps` in the script
        # The console font of the box has these two and no half blocks.
        self.assertEqual({c for c in issue if ord(c) > 126}, {"█", "■"})

    def test_links_from_programs_open_in_our_chrome(self):
        apps = ROOT / "usr/local/share/applications"
        ours, menu = ((apps / f"{name}.desktop").read_text() for name in ("com.google.Chrome", "t3os-chrome"))
        command = re.compile(r"^Exec=google-chrome .*--no-first-run.*", re.M)
        self.assertEqual(command.findall(ours), command.findall(menu))
        self.assertEqual(len(command.findall(ours)), 1)
        self.assertNotIn("MimeType", ours)  # it would put Chrome before the other browsers


@unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
class SpaceDaemonTests(unittest.TestCase):
    """The bookkeeping of the daemon, with no systemd, X server or process scan."""

    def setUp(self):
        self.space = space = load_space()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.space.x_socket = lambda n: f"{tmp.name}/X{100 + n}"
        self.by_key = self.home / "by-key"
        mocks = mock.patch.multiple(space, DIR=tmp.name, SOCK=f"{tmp.name}/ctl.sock", BY_KEY=str(self.by_key),
                                    HOME=tmp.name, sweep=mock.DEFAULT, in_space=mock.DEFAULT, subprocess=mock.DEFAULT,
                                    time=mock.DEFAULT, keep_awake=mock.DEFAULT, on_display=mock.DEFAULT)
        self.mocks = mocks.start()
        self.mocks["on_display"].return_value = {}
        self.mocks["subprocess"].run.return_value = mock.Mock(stdout="", returncode=0)
        self.mocks["subprocess"].TimeoutExpired = subprocess.TimeoutExpired
        self.addCleanup(mocks.stop)

    def only(self, numbers: int) -> None:
        """Leaves this many screen numbers. The real screens of the PC that runs the test do not count."""
        self.space.MAX = numbers
        self.space.listens = lambda n: False

    def test_a_folder_in_tmp_from_another_account_is_refused(self):
        self.space.own_dir()
        with mock.patch("os.getuid", return_value=os.getuid() + 1), self.assertRaises(SystemExit):
            self.space.own_dir()
        # Another account can also link the name to a folder of this user.
        (self.home / "link").symlink_to(self.home)
        with mock.patch.object(self.space, "DIR", str(self.home / "link")), self.assertRaises(SystemExit):
            self.space.own_dir()

    def test_a_screen_that_fails_to_start_frees_its_number(self):
        spaces = self.space.Spaces()
        self.mocks["in_space"].side_effect = [None, OSError("systemd is busy")] * (self.space.MAX + 1)
        for _ in range(self.space.MAX + 1):
            with self.assertRaisesRegex(OSError, "busy"):
                spaces.create("Claude", "session")
        self.assertEqual(spaces.live, {})

    def test_the_socket_file_of_a_killed_x_server_does_not_block_its_number(self):
        self.only(1)
        path = Path(self.space.x_socket(1))
        with socket.socket(socket.AF_UNIX) as x:
            x.bind(str(path))
            x.listen()
            self.assertTrue(self.space.taken(1))
        with mock.patch("os.getuid", return_value=os.getuid() + 1):  # another account's
            self.assertTrue(self.space.taken(1))
        with mock.patch.object(self.space.os, "remove", side_effect=PermissionError):
            self.assertTrue(self.space.taken(1))
        self.assertTrue(path.exists())
        self.assertFalse(self.space.taken(1))
        self.assertFalse(path.exists())

    def test_only_a_socket_file_is_removed_for_a_new_screen(self):
        self.only(1)
        path = Path(self.space.x_socket(1))
        path.write_text("a file")
        self.assertTrue(self.space.taken(1))
        self.assertEqual(path.read_text(), "a file")
        path.unlink()
        path.symlink_to(self.home / "gone")
        self.assertTrue(self.space.taken(1))
        self.assertTrue(path.is_symlink())

    @unittest.skipUnless(sys.platform == "linux", "abstract sockets")
    def test_an_x_server_cannot_start_while_its_old_socket_file_is_removed(self):
        self.only(1)
        path = self.space.x_socket(1)
        with socket.socket(socket.AF_UNIX) as x:
            x.bind(path)

        def remove(file):
            with socket.socket(socket.AF_UNIX) as x, self.assertRaises(OSError):
                x.bind("\0" + path)  # what each X server does first
            os.unlink(file)
        with mock.patch.object(self.space.os, "remove", side_effect=remove) as removed:
            self.assertFalse(self.space.taken(1))
        removed.assert_called_once()

    def test_a_viewer_cannot_resize_the_screen_of_an_agent(self):
        self.space.Spaces().create("Claude")
        self.assertIn("-AcceptSetDesktopSize=0", self.mocks["in_space"].call_args_list[0][0])

    def test_chrome_uses_the_open_url_profile_only_while_the_screen_is_live(self):
        script = (ROOT / "usr/local/bin/google-chrome").read_text() \
            .replace("exec /usr/bin/google-chrome-stable", "printf '%s\\n'") \
            .replace("/usr/local/bin/t3os-space list", f"cat '{self.home}/list'")

        def run(display, *args, **env):
            (self.home / "list").write_text("".join(f"{n}\t{self.space.display(n)}\n" for n in spaces.live))
            return subprocess.check_output(
                ["sh", "-c", script, "google-chrome", *args, "http://a/"], text=True,
                env={"HOME": str(self.home), "DISPLAY": display, **env}).splitlines()

        spaces = self.space.Spaces()
        a, b = spaces.create("Claude"), spaces.create("Codex")
        first, second = self.space.display(a), self.space.display(b)
        default = ["--start-maximized", "http://a/"]
        for n, display in ((a, first), (b, second + ".0")):
            self.assertEqual(run(display), [
                f"--user-data-dir={self.home}/.cache/t3os/spaces/{n}/chrome", "--no-first-run",
                "--no-default-browser-check", "--password-store=basic", *default])
        self.assertEqual(run(":99"), default)
        custom = "--user-data-dir=/my profile"
        self.assertEqual(run(first, custom), ["--start-maximized", custom, "http://a/"])
        self.assertEqual(run(first, CHROME_USER_DATA_DIR="/mine"), default)
        self.assertEqual(run(first, "--headless=new"), ["--headless=new", "http://a/"])
        with mock.patch.object(self.space.shutil, "rmtree"):  # the folder stays
            spaces.destroy(a)
        self.assertEqual(run(first), default)  # xvfb-run can use the number now

    def test_the_number_of_a_closed_screen_is_given_out_last(self):
        self.only(3)
        spaces = self.space.Spaces()
        a, b = spaces.create("a"), spaces.create("b")
        spaces.destroy(b)
        spaces.destroy(a)
        self.assertNotIn(spaces.create("c"), (a, b))  # unused first
        self.assertEqual(spaces.create("d"), b)  # then the one free longest
        self.assertEqual(spaces.create("e"), a)
        with self.assertRaisesRegex(RuntimeError, "all 3 spaces"):
            spaces.create("f")

    def test_two_screens_never_save_downloads_in_the_same_folder(self):
        spaces, folders = self.space.Spaces(), set()
        for n in (spaces.create("Claude"), spaces.create("Codex")):
            preferences = self.home / f".cache/t3os/spaces/{n}/chrome/Default/Preferences"
            folders.add(json.loads(preferences.read_text())["download"]["default_directory"])
            self.assertEqual(preferences.parents[2].stat().st_mode & 0o777, 0o700)
        self.assertEqual(folders, {f"{self.home}/Downloads/screen-{n}" for n in (1, 2)})

    def test_a_new_screen_never_gets_the_files_of_an_old_one(self):
        self.only(1)  # so the next screen must get the old number
        spaces = self.space.Spaces()
        n = spaces.create("Claude")
        folder = self.home / f".cache/t3os/spaces/{n}"
        (folder / "chrome/old").touch()
        with mock.patch.object(self.space.shutil, "rmtree"):  # as when a file cannot be deleted
            spaces.destroy(n)
            with self.assertRaises(RuntimeError):
                spaces.create("Codex")
        self.assertEqual(spaces.create("Codex"), n)
        self.assertFalse((folder / "chrome/old").exists())

    def test_closing_an_old_screen_keeps_the_new_one_of_the_same_session(self):
        spaces = self.space.Spaces()
        old, new = spaces.create("Claude", "session"), spaces.create("Claude", "session")
        spaces.destroy(old)
        self.assertEqual((self.by_key / "session").read_text(), f":{100 + new}\n")
        spaces.destroy(new)
        self.assertEqual(list(self.by_key.iterdir()), [])

    def test_closing_the_newest_screen_does_not_leave_its_number_to_the_session(self):
        spaces = self.space.Spaces()
        spaces.create("Claude", "session")
        spaces.destroy(spaces.create("Claude", "session"))
        self.assertEqual(list(self.by_key.iterdir()), [])

    def test_an_app_goes_on_after_the_command_that_started_it_ends(self):
        in_space, run = load_space().in_space, self.mocks["subprocess"].run
        in_space.__globals__["subprocess"] = self.mocks["subprocess"]
        in_space(1, "bash", "-lc", "code .", unit="t3os-space-1-app.service")
        in_space(1, "openbox")
        app, own = (call.args[0] for call in run.call_args_list)
        self.assertIn("--property=ExitType=cgroup", app[:app.index("--")])
        self.assertNotIn("--property=ExitType=cgroup", own)

    def test_the_window_manager_and_the_bar_stop_before_the_x_server(self):
        in_space, run = load_space().in_space, self.mocks["subprocess"].run
        in_space.__globals__["subprocess"] = self.mocks["subprocess"]
        self.mocks["in_space"].side_effect = in_space
        n = self.space.Spaces().create("Claude")
        options = {}
        for call in run.call_args_list:
            argv = call.args[0]
            if argv[0] == "systemd-run":
                end = argv.index("--")
                options[os.path.basename(argv[end + 1])] = argv[:end]
        self.assertEqual(set(options), {"Xvnc", "openbox", "panel"})
        x_units = [arg.split("=", 1)[1] for arg in options["Xvnc"] if arg.startswith("--unit=")]
        self.assertEqual(len(x_units), 1)
        self.assertRegex(x_units[0], rf"^t3os-space-{n}-x-[0-9a-f]{{8}}\.service$")
        # systemd stops units in the reverse order of After=.
        for client in ("openbox", "panel"):
            self.assertIn(f"--property=After={x_units[0]}", options[client])

    def test_a_screen_waits_for_its_session_and_for_no_other(self):
        space, spaces, killed, shell = self.space, self.space.SPACES, set(), self.by_key / "login"
        space.x_runs = lambda n: n not in killed
        server = space.Server(space.SOCK, space.Session)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)

        def start(key=""):
            conn = space.connect()
            self.addCleanup(conn.close)
            return space.request(conn, {"op": "create", "key": key})["n"], conn

        def end(conn, live, waiting):
            conn.close()
            deadline = time.monotonic() + 10
            while (set(spaces.live), set(spaces.waiting)) != (live, waiting):
                self.assertLess(time.monotonic(), deadline, (spaces.live, spaces.waiting))
                time.sleep(0.01)

        (login, first), (_, second) = start("login"), start()
        end(second, {login}, set())  # no session can ask for this one
        twin, second = start("login")  # two agents with one session
        end(first, {login, twin}, {login})
        self.assertEqual(shell.read_text(), f":{100 + twin}\n")
        self.assertEqual((self.by_key / f"login.{login}").read_text(), f":{100 + login}\n")  # for daemon() after a crash
        other, third = start("other")
        again, first = start("login")
        self.assertEqual((again, len({login, twin, other})), (login, 3))
        self.assertEqual(shell.read_text(), f":{100 + login}\n")
        end(first, {login, twin, other}, {login})
        # The end of the wait stops what has this DISPLAY, so new shell commands do not get it.
        self.assertFalse(shell.exists())
        killed.add(login)
        new, first = start("login")
        self.assertNotIn(new, (login, twin, other))
        space.KEEP_MAX = 1
        end(second, {new, twin, other}, {twin})  # the dead one closed too
        end(third, {new, other}, {other})  # the oldest goes first
        end(first, {new}, {new})
        space.KEEP = 0
        end(start("login")[1], set(), set())
        self.assertEqual(list(self.by_key.iterdir()), [])

    def test_a_number_that_something_else_uses_is_not_given_out(self):
        self.mocks["on_display"].side_effect = lambda n, kept: {4242: "7"} if n == 2 else {}
        with socket.create_server(("127.0.0.1", 0)) as program:
            ports = {1: program.getsockname()[1]}
            with mock.patch.object(self.space, "port", lambda n: ports.get(n, 0)):  # 0: any free port
                self.assertEqual(self.space.Spaces().create("Claude"), 3)

    @unittest.skipUnless(sys.platform == "linux", "abstract Unix sockets need Linux")
    def test_an_x_server_can_use_a_number_without_a_socket_file(self):
        self.only(2)
        spaces = self.space.Spaces()
        with socket.socket(socket.AF_UNIX) as server:
            server.bind("\0" + self.space.x_socket(1))
            server.listen()
            self.assertEqual(spaces.create("first"), 2)
        self.assertEqual(spaces.create("second"), 1)

    def serve(self, forwards: dict) -> list:
        """A Tailscale with these forwards. Like the real one, it replaces and removes the forwards
        of others too. While the returned list is not empty, no change works. With "NoState" in it,
        Tailscale starts, and says that there are no forwards."""
        broken = []

        def run(cmd, **_):
            out = ""
            if cmd[:2] == ["tailscale", "status"]:
                out = json.dumps({"BackendState": "NoState" if "NoState" in broken else "Running"})
            elif cmd[:3] == ["tailscale", "serve", "status"]:
                out = json.dumps({"TCP": forwards} if forwards and "NoState" not in broken else {})
            elif cmd[0] == "tailscale" and broken:
                raise subprocess.CalledProcessError(1, cmd)
            elif cmd[0] == "tailscale" and cmd[-1] == "off":
                del forwards[cmd[2].removeprefix("--tcp=")]
            elif cmd[0] == "tailscale":
                forwards[cmd[4]] = {"TCPForward": cmd[5].removeprefix("tcp://")}
            return mock.Mock(stdout=out, returncode=0)

        self.mocks["subprocess"].run.side_effect = run
        self.space.listens = lambda n: False
        return broken

    def share(self, spaces, passes: int = 1) -> tuple:
        """Runs the thread that shares. Returns how long it wants to wait at the end, and its log."""
        waits = [False] * (passes - 1) + [KeyboardInterrupt]
        with mock.patch.object(spaces.changed, "wait", side_effect=waits) as wait, \
                mock.patch("sys.stderr", io.StringIO()) as log, self.assertRaises(KeyboardInterrupt):
            spaces.keep_shared()
        return wait.call_args[0][0], log.getvalue()

    def test_the_tailnet_gets_the_open_screens_and_no_others(self):
        forwards = {}
        broken = self.serve(forwards)
        spaces = self.space.Spaces()
        first, second = spaces.create("Claude"), spaces.create("Codex")
        self.share(spaces)
        self.assertEqual(sorted(forwards), [str(self.space.port(n)) for n in (first, second)])
        broken.append(True)
        spaces.destroy(first)
        self.share(spaces)
        broken.clear()
        spaces.destroy(second)
        self.share(spaces)  # also does what failed for the first
        self.assertEqual(forwards, {})
        spaces.create("Claude")
        self.share(spaces)
        self.assertEqual(len(forwards), 1)
        self.share(self.space.Spaces())  # a new daemon, after a crash
        self.assertEqual(forwards, {})

    def test_the_daemon_remembers_its_forwards_while_tailscale_starts(self):
        forwards = {}
        broken = self.serve(forwards)
        spaces = self.space.Spaces()
        spaces.create("Claude")
        self.share(spaces)
        self.assertEqual(len(forwards), 1)
        spaces = self.space.Spaces()  # after a restart of the PC
        broken.append("NoState")
        self.share(spaces)
        broken.clear()
        self.share(spaces)
        self.assertEqual(forwards, {})

    def test_the_record_is_on_the_disk_before_tailscale_makes_the_forward(self):
        forwards = {}
        self.serve(forwards)
        spaces = self.space.Spaces()
        spaces.create("Claude")
        with mock.patch.object(self.space.os, "fsync", side_effect=lambda _: self.assertEqual(forwards, {})) as fsync:
            self.share(spaces)
        fsync.assert_called_once()
        self.assertEqual(len(forwards), 1)

    def test_forwards_that_the_daemon_did_not_make_stay(self):
        users = {"5911": {"TCPForward": "localhost:8080"},
                 "5912": {"TCPForward": "localhost:5912"},  # the same as for a screen
                 "5913": {"TCPForward": "localhost:5913", "TerminateTLS": "box.example.ts.net"},
                 "5914": {"HTTPS": True}, "5999": {"TCPForward": "localhost:5999"}}
        forwards = dict(users)
        self.serve(forwards)
        spaces = self.space.Spaces()
        self.share(spaces)
        self.assertEqual(forwards, users)
        screens = [spaces.create("Claude") for _ in range(5)]
        self.share(spaces)
        self.assertEqual(forwards, {**users, "5915": {"TCPForward": "localhost:5915"}})
        forwards["5915"] = users["5915"] = {"TCPForward": "localhost:3000"}  # the user takes over a port
        for n in screens:
            spaces.destroy(n)
        self.share(spaces)
        self.assertEqual(forwards, users)
        # The daemon forgot that it once used this port.
        forwards["5915"] = {"TCPForward": "localhost:5915"}
        self.share(spaces)
        self.assertIn("5915", forwards)

    def test_a_forward_that_the_user_makes_after_an_error_stays(self):
        run = self.mocks["subprocess"].run
        for error in ("refused", "no process", "disk"):
            forwards = {}
            broken = self.serve(forwards)
            serve = run.side_effect

            def no_process(cmd, **_):
                if "--bg" in cmd:
                    raise BlockingIOError
                return serve(cmd)

            with self.subTest(error=error):
                spaces = self.space.Spaces()
                n = spaces.create("Claude")
                if error == "refused":
                    broken.append(True)
                if error == "no process":
                    run.side_effect = no_process
                with mock.patch.object(self.space.os, "fsync", side_effect=OSError if error == "disk" else None):
                    self.assertEqual(self.share(spaces)[0], 1)
                run.side_effect = serve
                broken.clear()
                forwards["5911"] = {"TCPForward": "localhost:5911"}
                spaces.destroy(n)
                self.share(spaces)
                self.assertIn("5911", forwards)

    def test_a_forward_that_tailscale_made_too_slowly_goes_with_its_screen(self):
        forwards = {}
        self.serve(forwards)
        run = self.mocks["subprocess"].run
        serve = run.side_effect

        def slow(cmd, **_):
            result = serve(cmd)
            if "--bg" in cmd:
                raise subprocess.TimeoutExpired(cmd, 5)
            return result

        run.side_effect = slow
        spaces = self.space.Spaces()
        spaces.create("Claude")
        self.assertEqual(self.share(spaces)[0], 1)
        self.assertEqual(len(forwards), 1)
        spaces.destroy(1)
        self.share(spaces)
        self.assertEqual(forwards, {})

    def test_a_forward_that_the_user_makes_during_the_changes_stays(self):
        forwards, users = {}, {"TCPForward": "localhost:3000"}
        self.serve(forwards)
        run = self.mocks["subprocess"].run
        serve = run.side_effect

        def user(cmd, **_):
            if "5911" in cmd:
                forwards["5912"] = users
            return serve(cmd)

        run.side_effect = user
        spaces = self.space.Spaces()
        spaces.create("Claude")
        spaces.create("Codex")
        self.share(spaces)
        self.assertEqual(forwards, {"5911": {"TCPForward": "localhost:5911"}, "5912": users})

    def test_the_log_says_once_why_tailscale_did_not_share_a_screen(self):
        spaces = self.space.Spaces()
        spaces.create("Claude")
        run = self.mocks["subprocess"].run
        refused = subprocess.CalledProcessError(1, ["tailscale", "status"], stderr="box.example.ts.net")
        denied = subprocess.CalledProcessError(1, ["tailscale", "serve"], stderr="box: Access denied: serve config denied")
        for result, reason in ((refused, "CalledProcessError tailscale status"),
                               (denied, "CalledProcessError tailscale serve "
                                        "(access denied. Run this once: sudo tailscale set --operator=$USER)"),
                               (subprocess.TimeoutExpired(["tailscale"], 5, stderr=b"box"), "TimeoutExpired tailscale"),
                               (UnicodeDecodeError("utf-8", b"box\xff", 3, 4, ""), "UnicodeDecodeError"),
                               ("null", "TypeError"), ("{}", "KeyError"), ("box", "JSONDecodeError"),
                               (FileNotFoundError("tailscale"), None)):
            with self.subTest(reason=reason):
                run.side_effect = [mock.Mock(stdout=result) if isinstance(result, str) else result] * 2
                self.assertEqual(self.share(spaces, passes=2), (
                    (2, f"Tailscale forwards, all: {reason}\n") if reason else (None, "")))
        run.side_effect = [refused, FileNotFoundError("tailscale"), refused]  # and again after a pass that worked
        self.assertEqual(len(self.share(spaces, passes=3)[1].splitlines()), 2)

    def test_a_screen_without_a_record_is_not_shared(self):
        (self.home / ".local").touch()  # so the folder for the records cannot be made
        forwards = {}
        self.serve(forwards)
        spaces = self.space.Spaces()
        spaces.create("Claude")
        self.assertEqual(self.share(spaces)[0], 1)  # it tries again
        self.assertEqual(forwards, {})

    def test_odd_output_does_not_make_a_command_fail(self):
        (self.home / "tailscale").write_text("#!/bin/sh\nprintf '\\377' >&2\necho done\n")
        (self.home / "tailscale").chmod(0o755)
        with mock.patch.object(self.space, "subprocess", subprocess), \
                mock.patch.dict(os.environ, {"PATH": f"{self.home}:{os.environ['PATH']}"}):
            self.assertEqual(self.space.tailscale("serve"), "done\n")

    def test_a_forward_that_failed_is_tried_again(self):
        forwards, pauses = {}, []
        broken = self.serve(forwards)
        spaces = self.space.Spaces()

        def wait(pause):  # nothing opens or closes
            pauses.append(pause)
            if pause is None:  # it would wait for ever
                raise KeyboardInterrupt
            if len(pauses) == 8:
                broken.clear()
            return False

        for change, after in ((lambda: spaces.create("Claude"), {"5911": {"TCPForward": "localhost:5911"}}),
                              (lambda: spaces.destroy(1), {})):
            with self.subTest(after=after), mock.patch.object(spaces.changed, "wait", wait), \
                    mock.patch("sys.stderr", io.StringIO()):
                change()
                broken.append("NoState" if after else True)
                pauses.clear()
                with self.assertRaises(KeyboardInterrupt):
                    spaces.keep_shared()
                self.assertEqual(forwards, after)
                self.assertEqual(pauses, [1, 2, 4, 8, 16, 32, 60, 60, None])

    def test_the_pauses_start_again_with_a_new_screen_and_a_new_error(self):
        broken = self.serve({})
        spaces = self.space.Spaces()
        spaces.create("Claude")
        broken.append(True)
        pauses = []

        def wait(pause):
            pauses.append(pause)
            if len(pauses) == 9:
                raise KeyboardInterrupt
            if len(pauses) == 7:  # another error, and nobody opened a screen
                broken.append("NoState")
            return 2 < len(pauses) < 6  # screens open or close

        with mock.patch.object(spaces.changed, "wait", wait), mock.patch("sys.stderr", io.StringIO()), \
                self.assertRaises(KeyboardInterrupt):
            spaces.keep_shared()
        self.assertEqual(pauses, [1, 2, 4, 1, 1, 1, 2, 1, 2])

    def test_many_screens_do_not_wait_for_each_other(self):
        forwards = {}
        self.serve(forwards)
        run = self.mocks["subprocess"].run
        spaces = self.space.Spaces()

        def commands():
            run.reset_mock()
            pause, log = self.share(spaces)
            return sum(call.args[0][0] == "tailscale" for call in run.call_args_list), pause, log

        for _ in range(10):
            spaces.create("Claude")
        self.share(spaces)
        self.assertEqual(len(forwards), 10)
        spaces.create("Claude")
        self.assertEqual(commands(), (3, None, ""))  # two for the forwards of Tailscale, and one makes the new one
        run.side_effect = subprocess.TimeoutExpired(["tailscale"], 5)
        self.assertEqual(commands(), (1, 1, "Tailscale forwards, all: TimeoutExpired tailscale\n"))

    def test_no_agent_waits_for_tailscale(self):
        forwards, opened = {}, {"5911": {"TCPForward": "localhost:5911"}}
        self.serve(forwards)
        spaces = self.space.Spaces()
        spaces.changed = mock.Mock()
        spaces.changed.wait.side_effect = KeyboardInterrupt  # ends the thread that shares
        for change, before, after in ((lambda: spaces.create("Claude"), {}, opened),
                                      (lambda: spaces.destroy(1), opened, {})):
            change()
            self.assertEqual(forwards, before)
            spaces.changed.set.assert_called_once()
            with self.assertRaises(KeyboardInterrupt):
                spaces.keep_shared()
            self.assertEqual(forwards, after)
            spaces.changed.reset_mock()

    def test_the_daemon_starts_after_a_power_cut_and_forgets_only_its_old_screens(self):
        self.by_key.mkdir()
        (self.by_key / "cut").touch()  # the power went before the text was on the disk
        (self.by_key / "session").write_text(":103\n")
        (self.by_key / "waiting.4").write_text(":104\n")
        chrome = self.home / ".cache/t3os/spaces/3/chrome"
        chrome.mkdir(parents=True)
        shares = threading.Event()
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"), \
                mock.patch.object(self.space.SPACES, "keep_shared", shares.set):
            self.space.daemon()
            self.assertTrue(shares.wait(10))
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        # Not :101 to :140, because tests that run under xvfb-run use those too.
        self.assertCountEqual(self.mocks["sweep"].call_args_list, [mock.call(3, "session"), mock.call(4, "waiting")])
        self.assertEqual(list(self.by_key.iterdir()), [])
        self.assertFalse(chrome.exists())

    def test_a_screen_works_when_tailscale_is_missing_or_stuck(self):
        def run(cmd, **kwargs):
            if cmd[0] == "tailscale":
                if missing:
                    raise FileNotFoundError("tailscale")
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        self.mocks["subprocess"].run.side_effect = run
        spaces = self.space.Spaces()
        for missing in (True, False):
            with self.subTest(missing=missing):
                n = spaces.create("Claude", "session")
                self.share(spaces)
                self.assertEqual((self.by_key / "session").read_text().strip(), self.space.display(n))
                spaces.destroy(n)
                self.share(spaces)
                self.assertEqual(spaces.live, {})


@unittest.skipUnless(sys.platform == "linux" and sys.version_info >= (3, 10), "t3os-space runs only on the box")
class SweepTests(unittest.TestCase):
    def test_finds_the_apps_of_a_screen_but_no_agent_with_its_own_screen(self):
        space = load_space()
        n = 1000 + os.getpid()  # no real screen has this number
        pids = {}
        with tempfile.TemporaryDirectory() as tmp:
            # Real processes: copies of Bash. Each starts the next one, and the last one waits.
            script = Path(tmp, "script")
            script.write_text('echo $$; shift; if [ $# -gt 0 ]; then "${0%/*}/$1" "$0" "$@"; else read -r _; fi; :\n')
            long = "a" + "\N{CJK UNIFIED IDEOGRAPH-684C}" * 6  # Linux cuts it inside a letter
            for name in ("codex", "app", "timeout", "tmux: server", long):
                shutil.copy(shutil.which("bash"), Path(tmp, name))
            for names in (["codex", "app"], ["app", "codex"], ["timeout"], ["tmux: server", "app"], [long]):
                process = subprocess.Popen([Path(tmp, names[0]), script, *names], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, text=True, env={"DISPLAY": space.display(n)})
                self.addCleanup(process.communicate)  # ends them all, because the last one reads
                pids.update({int(process.stdout.readline()): f"{names[0]} > {name}" for name in names})
            found = {pids[pid] for pid in space.on_display(n)}
            self.assertEqual(found, {"app > app", "tmux: server > app", f"{long} > {long}"})
            self.assertEqual(set(space.on_display(n, kept=True)), set(pids))

    def test_finds_session_parent_loops_and_screen_suffixes_without_partial_matches(self):
        space = load_space()
        n = 2000 + os.getpid()
        key = f"session-{os.getpid()}"
        disp = space.display(n)
        with tempfile.TemporaryDirectory() as tmp:
            # Chain: claude (key) -> loop (key) -> timeout (key) -> app (key, DISPLAY=:N.0)
            script = Path(tmp, "chain")
            script.write_text(
                'echo $$; name=$1; shift\n'
                'if [ $# -gt 0 ]; then\n'
                '  if [ "$1" = app ]; then export DISPLAY="$TARGET_DISPLAY"; fi\n'
                '  "${0%/*}/$1" "$0" "$@"\n'
                'else\n'
                '  read -r _\n'
                'fi; :\n'
            )
            for exe in ("claude", "loop", "timeout", "app", "decoy"):
                shutil.copy(shutil.which("bash"), Path(tmp, exe))
            chain = subprocess.Popen(
                [Path(tmp, "claude"), script, "claude", "loop", "timeout", "app"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                env={"CLAUDE_CODE_SESSION_ID": key, "TARGET_DISPLAY": f"{disp}.0"},
            )
            self.addCleanup(chain.communicate)
            roles = {int(chain.stdout.readline()): role for role in ("claude", "loop", "timeout", "app")}
            # Decoys with prefix/suffix traps on DISPLAY must not match.
            for env in ({"FOO_DISPLAY": disp}, {"DISPLAY": f"{disp}0"}, {"DISPLAY": f"{disp}.00"}):
                decoy = subprocess.Popen(
                    [Path(tmp, "decoy"), script, "decoy"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env,
                )
                self.addCleanup(decoy.communicate)
                decoy.stdout.readline()
            found = {roles[pid] for pid in space.on_display(n, key=key)}
            self.assertEqual(found, {"app", "loop"})
            # Without the session key, only the app with DISPLAY is returned.
            self.assertEqual({roles[pid] for pid in space.on_display(n)}, {"app"})


@unittest.skipUnless(sys.platform == "linux" and sys.version_info >= (3, 10), "t3os-space runs only on the box")
class SilentViewerTests(unittest.TestCase):
    """The viewer that keeps a screen at full speed, against a small VNC server."""

    CHALLENGE = b"0123456789abcdef"
    ANSWER = bytes.fromhex("5645abeb5f1e6475e8feb11beb66ea19")  # for the password "password", from openssl

    def setUp(self):
        self.space = load_space()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name, ".config/t3os")
        config.mkdir(parents=True)
        self.password = config / "vncpasswd"
        self.password.write_bytes(bytes.fromhex("dbd83cfd727a1458"))  # vncpasswd -f <<<password
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.server.settimeout(10)
        for patch in (mock.patch.object(self.space, "HOME", tmp.name), mock.patch.object(self.space.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, **options):
        port = self.server.getsockname()[1]
        viewer = threading.Thread(target=self.space.keep_awake, args=(port,), kwargs=options, daemon=True)
        viewer.start()
        return viewer

    def log_in(self, result):
        conn = self.server.accept()[0]
        self.addCleanup(conn.close)
        conn.settimeout(10)
        conn.sendall(b"RFB 003.008\n")
        self.assertEqual(conn.recv(12), b"RFB 003.008\n")
        conn.sendall(b"\x01\x02")
        self.assertEqual(conn.recv(1), b"\x02")
        conn.sendall(self.CHALLENGE)
        self.assertEqual(conn.recv(16), self.ANSWER)
        conn.sendall(result.to_bytes(4, "big"))
        return conn

    def test_it_shares_the_screen_accepts_resizes_and_never_asks_for_a_picture(self):
        viewer = self.start()
        conn = self.log_in(0)
        with conn.makefile("rb") as client:
            self.assertEqual(client.read(1), b"\x01")
            conn.sendall(bytes(24) + b"\x02")  # the size and name of the screen, then a bell
            self.assertEqual(client.read(8), bytes.fromhex("02000001ffffff21"))  # SetEncodings: DesktopSize
            conn.settimeout(0.3)
            with self.assertRaises(TimeoutError):
                client.read(1)
        conn.close()
        viewer.join(10)
        self.assertFalse(viewer.is_alive())

    def test_it_does_not_try_a_wrong_password_again(self):
        # Xvnc would block this address after a few tries, and real viewers with it.
        with redirect_stderr(io.StringIO()) as err:
            viewer = self.start(forever=True)
            self.log_in(1)
            viewer.join(10)
        self.assertFalse(viewer.is_alive())
        self.assertIn("wrong VNC password", err.getvalue())

    def test_it_waits_for_the_password_and_comes_back_when_the_main_screen_restarts(self):
        hidden = self.password.read_bytes()
        self.password.write_bytes(b"")  # as the setup leaves it for a moment
        viewer = self.start(forever=True)
        viewer.join(0.2)
        self.assertTrue(viewer.is_alive())
        self.password.write_bytes(hidden)
        for _ in range(2):
            self.log_in(0).close()


if __name__ == "__main__":
    unittest.main()
