"""The package layer: what build.sh downloads and puts on the ISO, without a real ISO or network."""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

STICK = Path(__file__).resolve().parents[1] / "stick"
ISO, LAYER = b"ubuntu", b"packages"
SOURCES = """sources:
- id: ubuntu-server-minimal
  path: ubuntu-server-minimal.squashfs
- id: ubuntu-server
  path: ubuntu-server-minimal.ubuntu-server.squashfs
  type: fsimage-layered
"""
# $OFFLINE: the download fails. $BROKEN: it gives another file.
CURL = """#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done
echo "$1" >>"$HOME/urls"
[ -z "$OFFLINE" ] || exit 22
printf "${BROKEN:-packages}" >"$out"
"""
XORRISO = """#!/bin/sh
echo "$*" >>"$HOME/xorriso"
while [ $# -gt 1 ]; do
  case $1 in -extract) cp "$HOME/sources" "$3" ;; -outdev) echo iso >"$2"; [ -z "$FULL" ] || exit 1 ;; esac
  shift
done
"""


class LayerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.stick, self.cache = self.tmp / "stick", self.tmp / "stick/.cache"
        shutil.copytree(STICK, self.stick, ignore=shutil.ignore_patterns(".cache"))
        for name in ("bin", "docs", "README.md", "UPDATING.md"):
            (self.tmp / name).symlink_to(STICK.parent / name)
        (self.tmp / "VERSION").write_text(f"version=1.2.3\nstage=alpha\ncommit={'a' * 40}\n")
        build = self.stick / "build.sh"
        build.write_text(re.sub("(?m)^iso_sha256=.*", f"iso_sha256={hashlib.sha256(ISO).hexdigest()}", build.read_text()))
        self.cache.mkdir()
        (self.cache / "ubuntu-26.04-live-server-amd64.iso").write_bytes(ISO)
        (self.tmp / "sources").write_text(SOURCES)
        (self.tmp / "id.pub").write_text("ssh-ed25519 AAAA test\n")
        (self.tmp / "path").mkdir()
        for name, text in {"curl": CURL, "xorriso": XORRISO, "sleep": "#!/bin/sh\n"}.items():
            (self.tmp / "path" / name).write_text(text)
            (self.tmp / "path" / name).chmod(0o755)
        self.file = self.cache / "t3os-packages.squashfs"

    def release(self):
        (self.stick / "layer.sha256").write_text(f"{hashlib.sha256(LAYER).hexdigest()}  t3os-packages.squashfs")  # no newline

    def build(self, *args, **env):
        return subprocess.run([self.stick / "build.sh", *args], capture_output=True, text=True, env={
            "PATH": f"{self.tmp}/path:{os.environ['PATH']}", "HOME": str(self.tmp), "T3OS_USER": "tester",
            "T3OS_TIMEZONE": "UTC", "SSH_KEYS_FILE": str(self.tmp / "id.pub"), **env})

    def urls(self):
        log = self.tmp / "urls"
        return log.read_text().split() if log.exists() else []

    def test_a_release_downloads_its_own_layer_once(self):
        self.release()
        for _ in range(2):
            result = self.build("fetch")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"{self.file} is ready", result.stdout)
        self.assertEqual(self.file.read_bytes(), LAYER)
        self.assertEqual(self.urls(), ["https://github.com/pingdotgg/t3os/releases/download/v1.2.3/t3os-packages.squashfs"])

    def test_a_wrong_file_stops_the_build(self):
        self.release()
        result = self.build("fetch", BROKEN="other")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wrong checksum", result.stderr)
        self.assertEqual(list(self.cache.glob("t3os-packages*")), [])

    def test_no_layer_without_a_download(self):
        self.assertEqual(self.build("fetch").returncode, 0)  # a clone
        self.release()
        self.assertEqual(self.build("fetch", T3OS_LAYER="none").returncode, 0)
        self.assertEqual(self.urls(), [])
        result = self.build("fetch", OFFLINE="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not download the package layer", result.stderr)
        self.assertNotIn("squashfs is ready", result.stdout)
        self.assertEqual(len(self.urls()), 10)

    def serve(self, cuts, ranges=True):
        """A server that drops the first `cuts` connections in the middle. The real curl gets the layer from it."""
        starts, body = [], LAYER * 5000

        class Server(BaseHTTPRequestHandler):
            def do_GET(self):
                start = int(re.sub(r"\D", "", self.headers.get("Range", "0"))) if ranges else 0
                starts.append(start)
                if start >= len(body):
                    return self.send_error(416)
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body) - start))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
                self.end_headers()
                self.wfile.write(body[start:start + 10000] if len(starts) <= cuts else body[start:])

            def log_message(self, *_):
                pass

        with mock.patch("socket.getfqdn"):  # the name of 127.0.0.1 can take a Mac 35 s
            server = HTTPServer(("127.0.0.1", 0), Server)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (self.tmp / "path/curl").write_text(
            f'#!/bin/bash\nexec {shutil.which("curl")} -q --noproxy "*" "${{@:1:$#-1}}" http://127.0.0.1:{server.server_port}/\n')
        digest = hashlib.sha256(body).hexdigest()
        (self.stick / "layer.sha256").write_text(f"{digest}  t3os-packages.squashfs\n")
        return starts, body, self.cache / f"t3os-packages.squashfs.{digest[:8]}.part"

    def test_a_dropped_connection_goes_on_where_it_stopped(self):
        starts, body, _ = self.serve(cuts=2)
        result = self.build("fetch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.file.read_bytes(), body)
        self.assertEqual(starts, [0, 10000, 20000])
        self.assertEqual(list(self.cache.glob("*.part")), [])

    def test_a_server_that_cannot_go_on_starts_again(self):
        starts, body, _ = self.serve(cuts=1, ranges=False)
        result = self.build("fetch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.file.read_bytes(), body)
        self.assertEqual(len(starts), 3)  # cut, refused by curl, from the start

    def test_a_complete_file_that_was_not_checked_yet(self):
        starts, body, part = self.serve(cuts=0)
        for content, good in ((body, True), (b"x" * len(body), False)):
            with self.subTest(good=good):
                self.file.unlink(missing_ok=True)
                part.write_bytes(content)
                result = self.build("fetch")
                self.assertEqual((result.returncode == 0, self.file.exists(), part.exists()), (good, good, False), result.stderr)
        self.assertEqual(starts, [len(body)] * 2)

    def test_a_symlinked_layer_is_resolved_before_the_iso_gets_it(self):
        layer = self.tmp / "real layer"
        layer.write_bytes(LAYER)
        link = self.tmp / "link layer"
        link.symlink_to(layer)
        result = self.build(T3OS_LAYER=str(link))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"-map {layer} /casper/ubuntu-server-minimal.ubuntu-server.t3os.squashfs ",
                      (self.tmp / "xorriso").read_text())

    def test_a_symlinked_cached_layer_is_resolved_before_the_iso_gets_it(self):
        layer = self.tmp / "real cache layer"
        layer.write_bytes(LAYER)
        self.file.symlink_to(layer)
        self.release()
        (self.tmp / "xorriso").unlink(missing_ok=True)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"-map {layer} /casper/ubuntu-server-minimal.ubuntu-server.t3os.squashfs ",
                      (self.tmp / "xorriso").read_text())

    def test_the_iso_gets_the_layer_and_no_kernel(self):
        layer = self.tmp / "my layer"
        layer.write_bytes(LAYER)
        config = self.tmp / "build.env"
        config.write_text('T3OS_LAYER="~/my layer"\n')
        for env in ({"T3OS_LAYER": str(layer)}, {"T3OS_CONFIG": str(config)}):
            with self.subTest(env=env):
                (self.tmp / "xorriso").unlink(missing_ok=True)
                result = self.build(**env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.cache / "stage/t3os/debs").exists())  # late.sh looks for this folder
                self.assertIn(f"-map {layer} /casper/ubuntu-server-minimal.ubuntu-server.t3os.squashfs ", (self.tmp / "xorriso").read_text())
                self.assertEqual((self.cache / "stage/install-sources.yaml").read_text(),
                                 SOURCES.replace("ubuntu-server.squashfs", "ubuntu-server.t3os.squashfs"))
        self.assertEqual(self.urls(), [])

    def test_the_settings_file_can_stop_the_download(self):
        self.release()
        (self.tmp / "build.env").write_text("T3OS_LAYER=none\n")
        self.assertEqual(self.build("fetch", T3OS_CONFIG=str(self.tmp / "build.env")).returncode, 0)
        self.assertEqual(self.urls(), [])

    def test_bad_input_stops_the_build(self):
        for path in ("/missing", str(self.tmp)):
            self.assertIn(f"there is no file {path}", self.build(T3OS_LAYER=path).stderr)
        (self.stick / "layer.sha256").write_text("no newline")
        self.assertIn("no SHA-256", self.build("fetch").stderr)
        (self.tmp / "sources").write_text("sources: []\n")
        result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not have the layers", result.stderr)

    def test_wifi_password_uses_yaml_compatible_unicode(self):
        password = self.tmp / "password"
        # Netplan rejects surrogate pairs and folds a literal U+0085 into a space.
        for value, quoted in (("example🦊home", "example🦊home"), ("line\u0085break", r"line\u0085break")):
            with self.subTest(value=value):
                password.write_text(value + "\n")
                result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"), WIFI_SSID="Home", WIFI_PASS_FILE=str(password))
                self.assertEqual(result.returncode, 0, result.stderr)
                wifi = (self.cache / "stage/t3os/wifi.yaml").read_text()
                self.assertIn(f'password: "{quoted}"', wifi)

    def test_a_turkish_computer_can_build(self):
        # In this locale of glibc, [a-z] does not match an i. macOS does not have the files to make it.
        env = {"LC_ALL": "tr_TR.UTF-8", "LOCPATH": str(self.tmp)}
        try:
            subprocess.run(["localedef", "-i", "tr_TR", "-f", "UTF-8", str(self.tmp / "tr_TR.UTF-8")], capture_output=True)
        except FileNotFoundError:
            pass
        if subprocess.run(["bash", "-c", "[[ i =~ ^[a-z]$ ]]"], env={**os.environ, **env}, capture_output=True).returncode == 0:
            self.skipTest("no Turkish locale")
        result = self.build(**env, T3OS_LAYER=str(self.tmp / "id.pub"), T3OS_USER="ali",
                            T3OS_HOSTNAME="izmir", T3OS_TIMEZONE="Europe/Istanbul", T3OS_NAME="İpek")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Europe/Istanbul", (self.cache / "stage/autoinstall.yaml").read_text(encoding="utf-8"))
        result = subprocess.run(["bash", str(STICK / "secret.sh"), "wifi"], input="example\n", text=True, capture_output=True,
                                env={**os.environ, **env, "T3OS_HOME": str(self.tmp / "keys")})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.tmp / "keys/secrets/wifi").read_text(), "example")

    def test_settings_that_the_pc_would_refuse_stop_the_build(self):
        layer = {"T3OS_LAYER": str(self.tmp / "id.pub")}
        for password, good in (("1234567", False), ("12345678", True), ("éééé", True), ("a" * 63, True),
                               ("a" * 64, True), ("z" * 64, False), ("a" * 65, False)):
            with self.subTest(password=password):
                result = self.build(**layer, WIFI_SSID="Home", WIFI_PASS=password)
                self.assertEqual(result.returncode == 0, good, result.stderr)
                self.assertEqual("Wi-Fi password must have" in result.stderr, not good)
        # Ubuntu's installer has no old names. macOS still uses some.
        for zone, name in (("Asia/Calcutta", "Asia/Kolkata"), ("Europe/Amsterdam", "Europe/Amsterdam"), ("UTC", "Etc/UTC")):
            with self.subTest(zone=zone):
                self.assertEqual(self.build(**layer, T3OS_TIMEZONE=zone).returncode, 0)
                self.assertIn(f"\ntimezone: {name}\n", (self.cache / "stage/autoinstall.yaml").read_text())
        for zone in ("Mars/Base", "europe/berlin", "Asia"):
            with self.subTest(zone=zone):
                self.assertIn("there is no time zone", self.build(**layer, T3OS_TIMEZONE=zone).stderr)

    def test_a_login_name_that_yaml_reads_as_another_type_stays_a_string(self):
        for user in ("tester", "null", "true", "no", "y"):
            with self.subTest(user=user):
                self.assertEqual(self.build(T3OS_LAYER=str(self.tmp / "id.pub"), T3OS_USER=user).returncode, 0)
                text = (self.cache / "stage/autoinstall.yaml").read_text()
                self.assertIn(f'\n  username: "{user}"\n', text)

    def test_a_full_name_with_an_emoji_stays_readable_for_the_installer(self):
        config = self.tmp / "build.env"
        # YAML rejects a literal U+0080 and folds a literal U+0085 into a space.
        for name, quoted in (("Ana 🎉", "Ana 🎉"), ("Ana\u0080\u0085B", r"Ana\u0080\u0085B")):
            config.write_text(f'T3OS_NAME="{name}"\n', encoding="utf-8")
            for env in ({"T3OS_NAME": name}, {"T3OS_CONFIG": str(config)}):
                with self.subTest(name=name, env=env):
                    result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"), PYTHONIOENCODING="latin-1", **env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    text = (self.cache / "stage/autoinstall.yaml").read_text(encoding="utf-8")
                    self.assertIn(f'\n  realname: "{quoted}"\n', text)

    def test_a_full_name_that_useradd_refuses_stops_the_build(self):
        for name, good in (("Sam :)", False), ("Sam\tB", False), ("Sam\r", False), ("Sam\nB", False),
                           ("Sam\x1b", False), ("Sam\x7f", False), ("O'Brien, Sam", True), ("José\u0080 🎉", True), ("", True)):
            with self.subTest(name=name):
                result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"), T3OS_NAME=name)
                self.assertEqual(result.returncode == 0, good, result.stderr)
                self.assertEqual("cannot have a colon or a control character" in result.stderr, not good)

    def test_names_survive_a_computer_without_utf8(self):
        config = self.tmp / "build.env"
        config.write_text('T3OS_NAME="Zoë 🎉"\nWIFI_SSID="Zoë\'s iPhone"\nWIFI_PASS="correct horse"\n', encoding="utf-8")
        # The second one stands in for a computer with a Latin-1 locale.
        for env in ({"PYTHONIOENCODING": "latin-1"}, {"LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"}):
            with self.subTest(env=env):
                result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"), T3OS_CONFIG=str(config), **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                for file, text in (("autoinstall.yaml", 'realname: "Zoë 🎉"'), ("t3os/wifi.yaml", '"Zoë’s iPhone":')):
                    self.assertIn(text, (self.cache / "stage" / file).read_text(encoding="utf-8"))

    def test_says_which_ssh_keys_it_skips(self):
        keys = self.tmp / "keys"
        keys.write_text('# mine\n\nssh-ed25519 AAAA test\nfrom="10.0.0.0/8" ssh-ed25519 BBBB\n')
        for file, warns in ((keys, True), (self.tmp / "id.pub", False)):
            result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"), SSH_KEYS_FILE=str(file))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual("skipped 1 lines" in result.stderr, warns)

    def test_a_failed_build_leaves_no_iso(self):
        layer = {"T3OS_LAYER": str(self.tmp / "id.pub")}
        result = self.build(**layer, FULL="1")
        self.assertIn("could not write the ISO", result.stderr)
        self.assertEqual(list(self.cache.glob("t3os-*.iso*")), [])
        self.assertEqual(self.build(**layer).returncode, 0)
        self.assertEqual(len(list(self.cache.glob("t3os-*.iso"))), 1)

    def test_the_layer_and_first_boot_install_the_same_packages(self):
        lists = re.findall(r"^(\w+)=", (STICK / "root/usr/local/lib/t3os/packages.sh").read_text(), re.M)
        layer = (STICK / "layer.sh").read_text()
        box = "".join((STICK / "root/usr/local/sbin" / name).read_text() for name in ("t3os-firstboot", "t3os-desktop-setup"))
        self.assertGreater(len(lists), 5)
        for name in lists:
            self.assertRegex(layer, rf"\$\{{?{name}\b")
            if name != "browser_packages":  # the browsers ask for these themselves
                self.assertRegex(box, rf"\$\{{?{name}\b")

    def test_a_failed_download_keeps_the_key_of_github(self):
        apt = self.tmp / "apt"
        (apt / "sources.list.d").mkdir(parents=True)
        key, source = apt / "keyrings/githubcli-archive-keyring.gpg", apt / "sources.list.d/github-cli.list"
        text = (STICK / "root/usr/local/lib/t3os/packages.sh").read_text().replace("/etc/apt", str(apt))
        curl = 'curl() ( [ "$2" != -o ] || exec >"$3"; printf "$BODY"; exit "$STATUS" )'

        def add(body, status):
            subprocess.run(["bash", "-euo", "pipefail", "-c", f"{curl}\n{text}\nadd_github_source"], check=True,
                           env={"PATH": "/usr/bin:/bin", "BODY": body, "STATUS": str(status)})
            self.assertEqual(list(key.parent.iterdir()), [key])
            return key.read_text(), source.exists()
        self.assertEqual(add("first key", 0), ("first key", True))
        self.assertEqual(add("half", 18), ("first key", True))
        self.assertEqual(add("", 0), ("first key", True))
        self.assertEqual(add("second key", 0), ("second key", True))


if __name__ == "__main__":
    unittest.main()
