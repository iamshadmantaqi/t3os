"""Run setup scripts with simulated disks, network and services."""
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"


class FlashTests(unittest.TestCase):
    def flash(self, scenario, expected="USB 16G", built=False, system="Linux"):
        # No system binaries in PATH. The fake block device is an ordinary file.
        script = (STICK / "flash.sh").read_text().replace("-b /dev/$disk", "-f $disk")
        disk = "disk999" if system == "Darwin" else "test"
        mocks = r"""
dirname() { echo .; }
date() { :; }
mkdir() { :; }
uname() { echo "$system"; }
grep() { /usr/bin/grep "$@"; }
sed() { /usr/bin/sed "$@"; }
tr() { /usr/bin/tr "$@"; }
diskutil() {
    case "$1" in
      info) printf '   %s\n' "Device / Media Name:  USB" "Protocol:  USB" "Device Location:  External" \
                "Disk Size:  16G (10 Bytes)" ;;
      eject) [[ $scenario != eject ]] ;;
    esac
}
stat() { echo 10; }
tee() { read -r line; echo "$line" >"$1"; }
lsblk() {
    case "$2" in
      TRAN,TYPE*)
        if [[ $scenario == changed && -z $mounted ]]; then echo "usb disk Other 16G"
        else echo "usb disk USB 16G"; fi ;;
      SIZE) if [[ $scenario == small ]]; then echo 9; else echo 10; fi ;;
      MODEL,SIZE) echo "USB          16G" ;;
      NAME,SIZE,LABEL*) echo "test 16G PHOTOS" ;;
      NAME,TYPE,MOUNTPOINTS)
        echo "/dev/test disk"
        if [[ $scenario == probe ]]; then return 1; fi
        if [[ $scenario == root ]]; then echo "/dev/test1 part /"; return; fi
        if [[ $scenario == holder ]]; then echo "/dev/dm-0 crypt"; return; fi
        echo "/dev/test1 part ${mounted:-}"
        ;;
      *) return 1 ;;
    esac
}
sudo() {
    echo "$1"
    if [[ $1 == umount ]]; then
        [[ $scenario != busy ]] || return 1
        if [[ $scenario != remounted ]]; then mounted=; fi
    elif [[ $1 == bash || $1 == python3 ]]; then
        case "$scenario" in
          INT|HUP|TERM)
            printf '4 bytes\r'
            until [[ $(<.cache/flash.status) == writing* ]]; do :; done
            kill -s "$scenario" 0 ;; # like a terminal, to the script and all it started
        esac
    elif [[ $1 == eject ]]; then
        [[ $scenario != eject ]]
    fi
}
mounted=/media/usb
PATH=/nonexistent
"""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".cache").mkdir()
            Path(tmp, "test").touch()
            Path(tmp, ".cache/t3os-0.0.1-alpha-67b8cca.iso" if built else "image").write_bytes(b"iso")
            args = [expected] if expected else []
            # Non-interactive bash cannot trap signals that were ignored on entry
            # (such as SIGHUP under nohup or agent runners), so restore default
            # handlers before execing bash without fork/preexec_fn.
            bash = shutil.which("bash") or "bash"
            cmd = [
                sys.executable, "-S", "-c",
                "import os, signal, sys;"
                " [signal.signal(s, signal.SIG_DFL) for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)];"
                " os.execvp(sys.argv[1], sys.argv[1:])",
                bash, "-c", mocks + script, "flash", disk, *args,
            ]
            result = subprocess.run(cmd,
                                    cwd=tmp, env={"scenario": scenario, "system": system, "ISO": "" if built else "image"},
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                    start_new_session=True)
            status = Path(tmp, ".cache/flash.status").read_text()
            self.assertTrue(status.startswith("wrote and verified" if result.returncode == 0 else "failed:"))
            return result

    def test_write_only_after_verified_unmount(self):
        result = self.flash("ok")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("umount\npython3", result.stdout)
        for case in ("busy", "remounted", "probe", "root", "holder", "changed", "small"):
            with self.subTest(case=case):
                result = self.flash(case)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("python3", result.stdout)

    def test_the_status_file_follows_the_write_and_the_check(self):
        text = (STICK / "flash.sh").read_text()
        progress = text[text.index("progress() {"):text.index("\n}\n", text.index("progress() {")) + 3]
        # What dd prints on Linux and on macOS, with half of 4.1 GB done, and then all of it.
        linux = "\r2050000000 bytes (2.1 GB, 1.9 GiB) copied, 1 s, 41 MB/s", "\n19+1 records in\n4100000000 bytes (4.1 GB) copied, 2 s"
        macos = "  2050000000 bytes (2.1 GB, 1.9 GiB) transferred 1.0s, 41 MB/s\r", "\n19+1 records out\n4100000000 bytes transferred in 2.0 secs"
        for half, full in (linux, macos):
            for said, last in ((half, "writing: 50% of 4.1 GB"), (half + full, "writing: 100% of 4.1 GB"),
                               (half + full + "\nt3os: checking\n" + half, "checking: 50% of 4.1 GB")):
                with self.subTest(said=said), tempfile.TemporaryDirectory() as tmp:
                    subprocess.run(["bash", "-c", f"set -euo pipefail\nstatus={tmp}/status\n{progress}progress 4100000000"],
                                   input=said, text=True, check=True, capture_output=True)
                    self.assertEqual(Path(tmp, "status").read_text(), last + "\n")

    def test_a_stopped_write_ends_the_status_file(self):  # flash() reads the file
        for system in ("Linux", "Darwin"):
            for case in ("INT", "HUP", "TERM"):
                with self.subTest(system=system, case=case):
                    self.assertNotEqual(self.flash(case, system=system).returncode, 0)

    def test_a_hup_stop_works_when_the_runner_ignores_sighup(self):
        previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            for system in ("Linux", "Darwin"):
                with self.subTest(system=system):
                    self.assertNotEqual(self.flash("HUP", system=system).returncode, 0)
        finally:
            signal.signal(signal.SIGHUP, previous)

    def test_a_closed_terminal_stops_the_write(self):  # even when dd gets no signal
        text = (STICK / "flash.sh").read_text()
        progress = text[text.index("progress() {"):text.index("\n}\n", text.index("progress() {")) + 3]
        write = "for _ in 1 2 3 4 5; do printf '4 bytes\\r'; sleep 0.1; done; echo >finished"
        with tempfile.TemporaryDirectory() as tmp:
            terminal, stdout = os.openpty()
            os.close(terminal)
            try:
                result = subprocess.run(["bash", "-c", f"set -o pipefail\nstatus=status\n{progress}{{ {write}; }} | progress 10"],
                                        cwd=tmp, stdout=stdout, stderr=subprocess.DEVNULL)
            finally:
                os.close(stdout)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(Path(tmp, "finished").exists())

    def test_a_failed_eject_does_not_fail_a_verified_drive(self):
        for system in ("Linux", "Darwin"):
            with self.subTest(system=system):
                self.assertEqual(self.flash("eject", system=system).returncode, 0)

    def test_the_check_drops_the_copy_in_memory_first(self):
        code = (STICK / "flash.sh").read_text().split("<<'PYTHON'", 1)[1].split("\n", 1)[1].split("\nPYTHON\n", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            for tool in ("dd", "blockdev", "cmp"):
                Path(tmp, tool).write_text(f'#!/bin/sh\necho "{tool} $*" >>{tmp}/log\n')
                Path(tmp, tool).chmod(0o755)
            Path(tmp, "drive").touch()
            result = subprocess.run([sys.executable, "-c", code, "iso", f"{tmp}/drive", "1"],
                                    env={"PATH": f"{tmp}:/usr/bin:/bin"}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = Path(tmp, "log").read_text()
        self.assertRegex(log, r"(?s)^dd .*blockdev --flushbufs \S+/drive\n.*cmp ")

    def test_finds_the_iso_that_build_made(self):
        result = self.flash("ok", built=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_write_without_a_yes_to_this_disk(self):
        for expected in ("", "Backup Plus 8T"):
            with self.subTest(expected=expected):
                result = self.flash("ok", expected)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("test 16G PHOTOS", result.stdout)
                self.assertNotIn("umount", result.stdout)
                self.assertNotIn("python3", result.stdout)


class NetworkTests(unittest.TestCase):
    def test_bad_wifi_never_reaches_netplan_at_boot(self):
        script = (STICK / "root/usr/local/sbin/t3os-wifi").read_text()
        script = script.replace("/sys/class/", "./").replace("/etc/t3os/", "./")
        script = script.replace("file=/etc/netplan/", "file=./")
        mocks = r"""
udevadm() { :; }
netplan() {
    echo "$1"
    if [ "$1" = generate ]; then
        [ "$2" = --root-dir ] && grep -q 'long enough' "$3/etc/netplan/61-t3os-wifi.yaml"
    elif [ "$1" = apply ]; then
        # Netplan requests 0640 for root:systemd-network files, subject to the caller's umask.
        python3 -c 'import os; os.close(os.open("lan.network", os.O_CREAT | os.O_WRONLY, 0o640))'
    fi
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            def boot(password, success=True):
                Path(tmp, "wifi.yaml").write_text(
                    f'      access-points:\n        "Home":\n          password: "{password}"\n')
                result = subprocess.run(["sh", "-c", mocks + script], cwd=tmp, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stdout.splitlines()

            Path(tmp, "net/wlan0").mkdir(parents=True)
            live = Path(tmp, "61-t3os-wifi.yaml")
            self.assertEqual(boot("short77", False), ["generate"])
            self.assertFalse(live.exists())
            self.assertEqual(boot("long enough"), ["generate", "apply"])
            self.assertEqual(live.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(tmp, "lan.network").stat().st_mode & 0o777, 0o640)
            good = live.read_text()
            self.assertEqual(boot("long enough"), [])
            self.assertEqual(boot("short77", False), ["generate"])
            self.assertEqual(live.read_text(), good)

    def test_filtered_ping_and_prolonged_outage(self):
        script = (STICK / "root/usr/local/sbin/net-watchdog").read_text()
        script = script.replace("/run/net-watchdog.count", "count")
        mocks = r"""
ip() { echo 'default via 192.0.2.1'; }
ping() { return 1; }
curl() { test "$https" = up; }
timeout() { shift; "$@"; }
tailscale() { echo "{\"BackendState\": \"${state:-Running}\"}"; }
logger() { :; }
systemctl() { if [ "$1" = -q ]; then [ -z "$disabled" ]; else echo "$*"; fi; }
netplan() { echo "$*"; }
"""
        with tempfile.TemporaryDirectory() as tmp:
            def check(https, state="Running", disabled=""):
                return subprocess.check_output(["sh", "-c", mocks + script], cwd=tmp,
                                               env={"https": https, "state": state, "disabled": disabled}, text=True)
            Path(tmp, "count").write_text("1")
            self.assertEqual(check("up"), "")
            self.assertEqual(Path(tmp, "count").read_text().strip(), "0")
            for state in ("NeedsLogin", "NeedsMachineAuth", "Stopped"):  # `tailscale down` is Stopped
                self.assertEqual(check("up", state), "", state)
            self.assertEqual(check("up", "NoState"), "restart tailscaled\n")
            self.assertEqual(check("up", "NoState", disabled="yes"), "")
            off = "".join(check("down", disabled="yes") for _ in range(8))
            self.assertEqual(off.count("apply"), 3)
            self.assertNotIn("tailscaled", off)
            Path(tmp, "count").write_text("0")
            actions = "".join(check("down") for _ in range(10))
            self.assertEqual(actions.count("apply"), 4)
            self.assertNotIn("reboot", actions)

    def test_a_tailscaled_that_hangs_is_restarted(self):
        script = (STICK / "root/usr/local/sbin/net-watchdog").read_text()
        script = script.replace("/run/net-watchdog.count", "count")
        mocks = r"""
ip() { echo 'default via 192.0.2.1'; }
ping() { :; }
timeout() { return 124; }
tailscale() { sleep 60; }
systemctl() { [ "$1" = -q ] || echo "$*"; }
"""
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.check_output(["sh", "-c", mocks + script], cwd=tmp, text=True, timeout=10)
        self.assertEqual(out, "restart tailscaled\n")

    def test_wifi_that_is_soft_blocked_gets_unblocked_at_every_boot(self):
        script = (STICK / "root/usr/local/sbin/t3os-wifi").read_text()
        for path in ("/sys/class", "/etc/t3os", "file=/etc"):
            script = script.replace(path, path.replace("/", "./", 1))
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("sys/class/net/wlp2s0", "etc/t3os", "etc/netplan"):
                Path(tmp, folder).mkdir(parents=True)
            Path(tmp, "etc/t3os/wifi.yaml").write_text("      access-points: {}\n")
            radios = {"rfkill0": "wlan", "rfkill1": "wlan", "rfkill2": "bluetooth"}
            for applied in ("generate\napply\n", ""):  # the second boot changes no file
                for radio, kind in radios.items():
                    folder = Path(tmp, "sys/class/rfkill", radio)
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / "type").write_text(kind + "\n")
                    (folder / "soft").write_text("1\n")
                out = subprocess.check_output(["sh", "-c", 'udevadm() { :; }\nnetplan() { echo "$1"; }\n' + script], cwd=tmp, text=True)
                self.assertEqual(out, applied)
                soft = [Path(tmp, "sys/class/rfkill", radio, "soft").read_text().strip() for radio in radios]
                self.assertEqual(soft, ["0", "0", "1"])


class HardwareWatchdogTests(unittest.TestCase):
    def test_a_watchdog_that_restarts_the_pc_is_not_loaded_again(self):
        unit = (STICK / "root/etc/systemd/system/hw-watchdog-load.service").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            def commands(name):
                return "".join(f"{line} || exit\n" for line in re.findall(rf"^{name}=-?(.*)$", unit, re.M))
            script = commands("ExecCondition") + commands("ExecStartPre") + commands("ExecStart")
            stop = commands("ExecStop").replace("/var/lib/t3os", tmp)
            for name, code in (("modprobe", "echo loaded"), ("sleep", ":"), ("sync", ":")):
                Path(tmp, name).write_text(f"#!/bin/sh\n{code}\n")
                Path(tmp, name).chmod(0o755)

            def start():
                return subprocess.run(["sh", "-c", script.replace("/var/lib/t3os", tmp)], text=True, stdout=subprocess.PIPE,
                                      env={"PATH": f"{tmp}:{os.environ['PATH']}"}).stdout
            self.assertEqual(start(), "loaded\n")
            self.assertEqual(start(), "")  # the PC restarted before ExecStop
            note = Path(tmp, "watchdog-try")
            os.utime(note, (note.stat().st_mtime + 400 * 86400,) * 2)  # written with a wrong clock
            self.assertEqual(start(), "")
            os.utime(note, (note.stat().st_mtime - 432 * 86400,) * 2)
            self.assertEqual(start(), "loaded\n")
            subprocess.run(["sh", "-c", stop], check=True)
            self.assertEqual(start(), "loaded\n")


class KernelCheckTests(unittest.TestCase):
    def test_finds_a_crash_of_the_running_kernel_with_any_flags(self):
        for flags, found in (("Not tainted 7.3.0-15-generic", True),
                             ("Tainted: G        W           7.3.0-15-generic", True),
                             ("Tainted: P           OE      7.3.0-15-generic", True),
                             ("Tainted: G        W           7.3.0-9-generic", False)):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp, "var/lib/systemd/pstore/1766200000/000/dmesg.txt")
                log.parent.mkdir(parents=True)
                log.write_text(f"<1>BUG: kernel NULL pointer dereference\n<4>CPU: 3 PID: 9 Comm: sh {flags} #15-Ubuntu\n")
                subprocess.run(["bash", STICK / "root/usr/local/sbin/t3os-kernel-check", tmp, "7.3.0-15-generic"],
                               capture_output=True)
                self.assertEqual(Path(tmp, "run/t3os-kernel-error").exists(), found)


class ConfigTests(unittest.TestCase):
    def test_settings_are_literal_and_environment_wins(self):
        # Stop before fetching or preparing the ISO.
        script, stop, _ = (STICK / "build.sh").read_text().partition("\nfetch_iso\n")
        self.assertTrue(stop)
        script += '\nprintf "%s\\n" "$WIFI_SSID" "$user" "$T3OS_NAME"'
        name = """Joe's "PC" #1"""
        with tempfile.TemporaryDirectory() as tmp:
            # With `bash -c`, the script takes the current folder for stick/.
            for name in ("bin", "docs", "README.md", "UPDATING.md"):
                Path(tmp, name).symlink_to(STICK.parent / name)
            Path(tmp, "VERSION").write_text(f"version=0.0.1\nstage=alpha\ncommit={'a' * 40}\n")
            stick = Path(tmp, "stick")
            stick.mkdir()
            Path(stick, "build.env").write_text(
                'WIFI_SSID="Café $5 $(touch executed)"\nT3OS_USER=other\n'
                f'T3OS_NAME={shlex.quote(name)} # comment')
            result = subprocess.check_output(
                ["bash", "-c", script], cwd=stick, text=True,
                env={"HOME": tmp, "T3OS_CONFIG": "build.env", "T3OS_USER": "example",
                     "T3OS_TIMEZONE": "UTC"})
            self.assertEqual(result.splitlines(), ["Café $5 $(touch executed)", "example", name])
            self.assertFalse(Path(stick, "executed").exists())

            script = script.rpartition("\n")[0] + '\necho "${!1:-},${!2:-}"'
            pairs = (("SSH_KEYS_FILE", "GITHUB_USER"), ("T3OS_HOSTNAME", "T3OS_HOSTNAME_PREFIX"),
                     ("WIFI_PASS_FILE", "WIFI_PASS"), ("TS_AUTHKEY_FILE", "TS_AUTHKEY"))
            for key, other in (*pairs, *(pair[::-1] for pair in pairs)):
                value, winner = ("/dev/null" if name.endswith("_FILE") else "example" for name in (key, other))
                Path(stick, "build.env").write_text(f"{key}={value}\n")
                for env, expected in (({other: winner}, f",{winner}"), ({other: ""}, f"{value},")):
                    with self.subTest(key=key, env=env):
                        result = subprocess.check_output(
                            ["bash", "-c", script, "build.sh", key, other], cwd=stick, text=True,
                            env={"HOME": tmp, "T3OS_CONFIG": "build.env", "T3OS_USER": "example",
                                 "T3OS_TIMEZONE": "UTC", **env})
                        self.assertEqual(result.strip(), expected)


    def test_no_wifi_name_is_longer_than_32_bytes(self):
        code = (STICK / "build.sh").read_text().split("wifi.yaml\" <<'PY'\n")[1].split("\nPY\n")[0]

        def names(ssid):
            result = subprocess.run(["bash", "-c", 'python3 -c "$0" "$1" 3<<<password', code, ssid],
                                    text=True, capture_output=True)
            return re.findall(r'^        "(.*)":$', result.stdout, re.M)

        self.assertEqual(names("Sam's Wi-Fi"), ["Sam's Wi-Fi", "Sam’s Wi-Fi"])
        self.assertEqual(names("Grandma and Grandpa's House 2.4G"), ["Grandma and Grandpa's House 2.4G"])
        self.assertEqual(names("x" * 33), [])


class SecretTests(unittest.TestCase):
    def test_a_mistyped_account_email_is_not_saved(self):
        # Whoever owns the address can control the PC.
        good = "sam@example.com"
        for typed, saved in ((f"{good}\n{good}\n", good), (f"{good}\nsma@example.com\n", None),
                             ("sam\nsam\n", None), ("\n\n", None)):
            with self.subTest(typed=typed), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(["bash", str(STICK / "secret.sh"), "t3-email"], input=typed, text=True,
                                        capture_output=True, env={"PATH": "/usr/bin:/bin", "HOME": tmp})
                file = Path(tmp, ".config/t3os/secrets/t3-email")
                self.assertEqual(file.read_text() if file.exists() else None, saved)
                self.assertEqual(result.returncode == 0, saved is not None)
                self.assertNotIn("example.com", result.stdout + result.stderr)


class WaitTests(unittest.TestCase):
    """One answer per try, and optionally a second PC that always gives the same answer."""

    def wait(self, *answers, args=("box", "-i", "key"), second=""):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "second").write_text(second)
            for number, answer in enumerate(answers):
                (tmp / f"answer{number}").write_text(answer)
            mocks = """
cd "$TMP"
dirname() { echo "$TMP"; }
sleep() { ((SECONDS += 200)); }
"""
            (tmp / "ssh").write_text("""#!/bin/bash
[[ " $* " == *" -i key "* || $NO_KEY ]] || exit 1
address=${*: -2:1}
if [[ -s second && $address == "sam@$(sed -n 1p second)" ]]; then sed 1d second; exit; fi
n=$(cat n 2>/dev/null || echo 0)
[[ -s answer$n ]] || { echo $((n + 1)) >n; exit 255; }
[[ $address == "sam@$(sed -n 1p "answer$n")" ]] || exit 255
echo $((n + 1)) >n
sed 1d "answer$n"
""")
            (tmp / "ssh").chmod(0o755)
            (tmp / "find.sh").write_text('#!/bin/bash\nsed -n "1s/$/ lan/p" "$TMP/answer$(cat "$TMP/n" 2>/dev/null || echo 0)"\n'
                                         'sed -n "1s/$/ lan/p" "$TMP/second"\n')
            (tmp / "find.sh").chmod(0o755)
            script = mocks + (STICK / "wait.sh").read_text()
            return subprocess.run(["bash", "-c", script, "wait", "sam", "build-1", *args],
                                  env={"NO_KEY": "" if "key" in args else "1", "TMP": str(tmp), "HOME": str(tmp), "PATH": f"{tmp}:{os.environ['PATH']}"}, capture_output=True, text=True)

    def test_it_follows_the_steps_and_a_new_address_until_the_last_restart(self):
        result = self.wait("192.0.2.5\nbuild-1\nt3os\nfirst boot pending\n", "192.0.2.5\nbuild-1\nbox\ninstalling packages\n",
                           "192.0.2.5\nbuild-1\nbox\nready: ssh sam@box\n", "", "", "",
                           "192.0.2.9\nbuild-1\nbox\nready: ssh sam@box\n", "192.0.2.9\nbuild-1\nbox\nready: ssh sam@box\nrestarted\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        said = [line.split("min  ")[-1] for line in result.stdout.splitlines()]
        for text in ("first boot pending", "installing packages", "ready: ssh sam@box"):
            self.assertEqual(said.count(text), 1, said)
        self.assertEqual(said[-1], "ready: 192.0.2.9")

    def test_it_says_when_something_is_missing(self):
        for step, code in (("ready: ssh sam@box (no Tailscale key on the stick: local network only)", 0),
                           ("ready: ssh sam@box (Tailscale not joined: invalid key)", 2), ("", 2),
                           ("dev tools incomplete (see tools.log): ssh sam@box", 2), ("installing Codex", 2)):
            with self.subTest(step=step):
                answer = f"192.0.2.5\nbuild-1\nbox\n{step}\nrestarted\n"
                result = self.wait(answer)
                self.assertEqual(result.returncode, code, result.stdout)
                self.assertIn(step, result.stdout.splitlines()[-2])
                self.assertEqual(result.stdout.splitlines()[-1], "ready: 192.0.2.5")

    def test_a_pc_can_be_called_t3os(self):
        answer = "192.0.2.5\nbuild-1\nt3os\nready: x\nrestarted\n"
        self.assertEqual(self.wait(answer, answer, args=("t3os", "-i", "key")).returncode, 0)

    def test_a_pc_still_called_t3os_does_not_hide_the_named_pc(self):
        pending = "192.0.2.5\nbuild-1\nt3os\nfirst boot pending\n"
        ready = "192.0.2.9\nbuild-1\nbox\nready: ssh sam@box\nrestarted\n"
        result = self.wait(*[pending] * 30, second=ready)
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.9"), result.stdout)

    def test_an_already_ready_pc_after_a_temporary_name_is_still_skipped(self):
        new = "192.0.2.5\nbuild-1\nt3os\nfirst boot pending\n"
        ready = "192.0.2.5\nbuild-1\nbox\nready: ssh sam@box\nrestarted\n"
        old = "192.0.2.9\nbuild-1\nother\nready: ssh sam@other\nearlier\nrestarted\n"
        silent = "192.0.2.5\n"  # Still discovered, but no reply until it has a name.
        result = self.wait(new, *[silent] * 4, ready, second=old, args=())
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.5"), result.stdout)

    def test_the_name_and_the_ssh_options_can_be_left_out(self):
        for args in ((), ("box",), ("-i", "key"), ("", "-i", "key")):
            with self.subTest(args=args):
                result = self.wait("192.0.2.5\nbuild-1\nbox\ninstalling\n", *["192.0.2.5\nbuild-1\nbox\nready: x\nrestarted\n"] * 2, args=args)
                self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.5"), result.stdout + result.stderr)

    def test_without_a_name_it_does_not_take_a_pc_that_was_ready_before(self):
        silent = "192.0.2.5\n"  # found, but too busy to answer
        old = "192.0.2.5\nbuild-1\nbox-1\nready: x\nearlier\nrestarted\n"
        new = "192.0.2.9\nbuild-1\nbox-2\nready: x\nrestarted\n"
        for answers in ((old, old, new.replace("restarted\n", ""), new), (silent, old, new), (silent, silent, old, old, new)):
            with self.subTest(answers=answers):
                result = self.wait(*answers, args=("-i", "key"))
                self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.9"), result.stdout)
                self.assertIn("skipping box-1 (already ready)", result.stdout)
        # One that restarts while we wait is ours, also when it was silent until then. A name always counts.
        for answers, args in (((silent, silent, new.replace(".9", ".5")), ()), ((silent, old), ("box-1",))):
            with self.subTest(answers=answers, args=args):
                result = self.wait(*answers, args=args)
                self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.5"), result.stdout)

    def test_the_pc_says_when_its_last_restart_was(self):
        ask = (STICK / "wait.sh").read_text().split('"$user@$address" \'\n', 1)[1].split("' </dev/null", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in {"etc/t3os/build-id": "build-1\n", "etc/issue": "Ubuntu\n  t3os: ready: x\n",
                               "var/lib/t3os/done": "", "proc/uptime": "300.25 1200.50\n"}.items():
                Path(tmp, name).parent.mkdir(parents=True, exist_ok=True)
                Path(tmp, name).write_text(text)
            for waited, condition, end in ((269, "no", "earlier\nrestarted\n"), (270, "no", "restarted\n"), (269, "yes", "")):
                with self.subTest(waited=waited, condition=condition):
                    code = re.sub(r"/(etc|var|proc)/", rf"{tmp}/\1/", ask.replace("""'"$((SECONDS + 30))"'""", str(waited + 30)))
                    result = subprocess.run(["bash", "-c", f"systemctl() {{ echo {condition}; }}; hostname() {{ echo box; }}\n{code}"],
                                            capture_output=True, text=True)
                    self.assertEqual(result.stdout, "build-1\nbox\nready: x\n" + end, result.stderr)

    def test_it_leaves_a_pc_that_gets_another_name(self):
        # Two PCs from one stick. The first one found is not the one that we wait for.
        first, second = "192.0.2.5\nbuild-1\n", "192.0.2.9\nbuild-1\nbox\nready: x\nrestarted\n"
        # Without a name, it stays with the first one that it sees, also when another PC gets the address.
        result = self.wait(first + "box\ninstalling\n", first + "box\ninstalling\n", *[first + "other\nready\nrestarted\n"] * 4,
                           second, second, args=("-i", "key"))
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.9"), result.stdout)
        result = self.wait(first + "t3os\nfirst boot pending\n", *[first + "other\nready\nrestarted\n"] * 4, second, second)
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (0, "ready: 192.0.2.9"), result.stdout)

    def test_it_does_not_take_another_pc(self):
        for answer in ("192.0.2.5\nbuild-0\nbox\nready: x\nrestarted\n", "192.0.2.5\nbuild-1\nother\nready\nrestarted\n",
                       "192.0.2.5\nbuild-1\nt3os\nready: x\nrestarted\n"):
            with self.subTest(answer=answer):
                result = self.wait(*[answer] * 40)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("192.0.2.5", result.stdout)


class DesktopTests(unittest.TestCase):
    def test_failed_screen_probe_never_permits_restart(self):
        # Stop at the first file transfer. Only run the remote idle check.
        mocks = r"""
ssh() {
    case "${!#}" in
        hostname) echo box ;;
        *t3os-space\ list*) bash -c "${!#}" ;;
        *) echo "started update"; return 1 ;;
    esac
}
systemctl() { if [[ $screens == fresh ]]; then echo inactive; else echo active; fi; }
t3os-space() {
    case "$screens" in
        live) echo "1 :101" ;;
        unknown) return 1 ;;
    esac
}
export -f systemctl t3os-space
tar() { :; }
"""
        script = mocks + (STICK / "desktop.sh").read_text()
        for screens in ("fresh", "idle", "live", "unknown"):
            with self.subTest(screens=screens):
                result = subprocess.run(["bash", "-c", script, "desktop", "box"],
                                        env={"screens": screens}, text=True, capture_output=True)
                self.assertEqual("started update" in result.stdout, screens in ("fresh", "idle"), result.stderr)

    def test_the_main_screen_does_not_replace_a_forward_of_the_user(self):
        share = (STICK / "desktop.sh").read_text().split("restart t3os-wm t3os-panel t3os-spaced'\n", 1)[1] \
            .split("\n# Re-added every run", 1)[0]
        mocks = """
r() { bash -c "$1"; }
tailscale() { if [[ $* == "serve status --json" ]]; then echo "$forwards"; else echo "$*" >&2; fi; }
export -f tailscale
"""
        for forward, command, message in ((None, "serve --bg --tcp 5999 tcp://localhost:5999\n", ""),
                                          ("localhost:5999", "", ""),
                                          ("localhost:8080", "", "VNC not shared: this box already forwards port 5999")):
            other = {"TCPForward": "localhost:5999"}  # the main screen on another port
            forwards = {"TCP": {"5914": other, "5999": {"TCPForward": forward}, "6000": other}} if forward else {}
            with self.subTest(forward=forward):
                result = subprocess.run(["bash", "-c", mocks + share], text=True, capture_output=True, check=True,
                                        env={"forwards": json.dumps(forwards, indent=2), "PATH": os.environ["PATH"]})
                self.assertEqual(result.stderr, command)
                self.assertTrue(result.stdout.startswith(message) and bool(result.stdout) == bool(message), result.stdout)

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib, which the PC has")
    def test_codex_keeps_one_desktop_table(self):
        import tomllib
        writer = (STICK / "desktop.sh").read_text().split("r 'python3 -' <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        old, new = 'command = "/opt/t3os/desktop-mcp/bin/python"\n', 'command = "/usr/bin/python3"\n'
        key = 'default_tools_approval_mode = "approve"'
        for header in ("", "[mcp_servers.desktop]\n", "[mcp_servers.desktop] # desktop\n", "  [mcp_servers.desktop]\n",
                       '[mcp_servers.desktop] # was command = "/opt/t3os/desktop-mcp/bin/python"\n',
                       '[mcp_servers."desktop"]\n', "[mcp_servers . desktop]\n", """ [ "mcp_servers"\t.'desktop' ] # desktop\n"""):
            with self.subTest(header=header), tempfile.TemporaryDirectory() as home:
                config = Path(home) / ".codex/config.toml"
                config.parent.mkdir()
                config.write_text(header and header + "  " + old)
                for _ in range(2):
                    subprocess.run([sys.executable, "-c", writer], env={"HOME": home}, check=True)
                text = config.read_text()
                self.assertEqual(text.count("[mcp_servers.desktop]"), 1, text)
                self.assertEqual(text.count(key), 1, text)
                self.assertIn(header.partition("#")[2], text)
                self.assertIn(("\n  " if header else "\n") + new, text)
                self.assertEqual(tomllib.loads(text)["mcp_servers"]["desktop"]["command"], "/usr/bin/python3")
                # The setting of another server does not count.
                config.write_text(f"[mcp_servers.desktop]\n  [mcp_servers.x]\n  {key}\n")
                subprocess.run([sys.executable, "-c", writer], env={"HOME": home}, check=True)
                self.assertEqual(config.read_text().count(key), 2)
        # Only the desktop server gets the setting, also after a comment with its name, and at the end of the file.
        for text in (f'[mcp_servers.x]\n{key.replace("approve", "ask")}\n# [mcp_servers.desktop]\n[mcp_servers."desktop"]\ncommand = "y"\n',
                     '[mcp_servers.x]\n# [mcp_servers.desktop]\n', 'model = "m"\n[mcp_servers.desktop.env]\nA = "1"\n[mcp_servers.desktop]'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as home:
                config = Path(home) / ".codex/config.toml"
                config.parent.mkdir()
                config.write_text(text)
                subprocess.run([sys.executable, "-c", writer], env={"HOME": home}, check=True)
                before, after = tomllib.loads(text), tomllib.loads(config.read_text())
                self.assertEqual(after["mcp_servers"].pop("desktop")["default_tools_approval_mode"], "approve")
                before["mcp_servers"].pop("desktop", None)
                self.assertEqual(after, before)
        # Codex could not read these after the change, so they stay as they are.
        for text in ('[mcp_servers]\ndesktop = { command = "x" }\n', '[mcp_servers.desktop]\n[mcp_servers."desktop"]\n',
                     'instructions = """\n[mcp_servers.desktop]\n"""\n',
                     'instructions = """\n[mcp_servers.desktop]\n"""\n[mcp_servers.desktop]\ncommand = "x"\n',
                     'instructions = """\n[mcp_servers."desktop"]\n"""\n[mcp_servers.desktop]\n' + key + "\n"):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as home:
                config = Path(home) / ".codex/config.toml"
                config.parent.mkdir()
                config.write_text(text)
                self.assertNotEqual(subprocess.run([sys.executable, "-c", writer], env={"HOME": home}, capture_output=True).returncode, 0)
                self.assertEqual(config.read_text(), text)

    def test_desktop_restores_the_main_screen_after_each_viewer_resize(self):
        setup = re.search(r"r '(systemctl --user daemon-reload[^']+)'", (STICK / "desktop.sh").read_text())[1]
        # As Xvnc does after a viewer changed the size: the name 1440x900 is in use, but not on VNC-0.
        # A mode of our own stays, and a second --addmode works.
        mocks = r"""
systemctl() { if [[ $2 == restart ]]; then echo restarted; fi; }
xdpyinfo() { echo "  dimensions:    $size pixels (264x174 millimeters)"; }
xrandr() {
    case "$1" in
        --newmode) [[ $2 != 1440x900 && $2 != "$ours" ]] && ours=$2 ;;
        --addmode) [[ $2 == VNC-0 && $3 == "$ours" ]] ;;
        --output) [[ $2 == VNC-0 && $4 == "$ours" ]] && echo restored ;;
    esac
}
"""
        for size, output in (("1000x660", ["restored", "restarted"] * 2), ("1440x900", ["restarted"] * 2)):
            with self.subTest(size=size):
                result = subprocess.run(["bash", "-c", mocks + setup + " &&\n" + setup], env={"size": size},
                                        text=True, capture_output=True)
                self.assertEqual((result.returncode, result.stdout.splitlines()), (0, output), result.stderr)


class GitHubSetupTests(unittest.TestCase):
    def test_final_checks_fail_without_a_login_or_the_authentication_message(self):
        # Run the final remote command with simulated replies from GitHub.
        mocks = r"""
gh() { :; }
ssh() {
    case "${!#}" in
        hostname) echo box ;;
        *known_hosts*) cat >/dev/null ;;
        *"gh api user"*) bash -c '
            gh() { [[ $gh_code == 0 ]] && echo octocat || { echo "gh: Bad credentials (HTTP 401)" >&2; return 1; }; }
            git() { :; }
            ssh() { echo "$ssh_reply" >&2; return "$ssh_code"; }
        '"${!#}" ;;
    esac
}
"""
        script = mocks + (STICK / "github.sh").read_text()
        greeting = "Hi octocat! You've successfully authenticated, but GitHub does not provide shell access."
        for gh_code, ssh_code, ssh_reply, error in ((0, 1, greeting, None),
                                                    (0, 255, "Permission denied (publickey).", "Permission denied (publickey)."),
                                                    (1, 1, greeting, "gh: Bad credentials (HTTP 401)")):
            with self.subTest(gh_code=gh_code, ssh_code=ssh_code):
                env = {"GIT_NAME": "Tester", "GIT_EMAIL": "tester@example.org", "gh_code": str(gh_code),
                       "ssh_reply": ssh_reply, "ssh_code": str(ssh_code)}
                result = subprocess.run(["bash", "-c", script, "github", "box"], env=env, text=True, capture_output=True)
                if error:
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(error, result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("successfully authenticated", result.stdout)

    def test_existing_signing_key_is_not_readded_under_pipefail(self):
        # When `gh api user/ssh_signing_keys` emits more than a pipe buffer, `grep -qF`
        # closes the pipe after matching the first line and `gh` exits with SIGPIPE (141).
        # Under `set -o pipefail`, piping directly to `grep -qF` would treat that as a miss.
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp, "bin")
            bin_dir.mkdir()
            added = Path(tmp, "added")
            key_body = "AAAAC3NzaC1lZDI1NTE5AAAAITestSigningKeyBody"
            (bin_dir / "ssh").write_text(
                "#!/usr/bin/env bash\n"
                'cmd=${!#}\n'
                'case "$cmd" in\n'
                '  hostname) echo box ;;\n'
                '  *known_hosts*) cat >/dev/null ;;\n'  # an early exit gives `gh api meta` a SIGPIPE
                '  *"cat ~/.ssh/id_ed25519.pub"*) echo "ssh-ed25519 ' + key_body + ' box@test" ;;\n'
                '  *"git config --global gpg.format"*) echo "gh: octocat"; echo "successfully authenticated"; echo "signing: ssh key, commits true" ;;\n'
                '  *) exit 0 ;;\n'
                'esac\n'
            )
            (bin_dir / "gh").write_text(
                "#!/usr/bin/env bash\n"
                'case "$1 $2" in\n'
                '  "auth token") echo token ;;\n'
                '  "api meta") echo "github.com ssh-ed25519 AAAA" ;;\n'
                '  "api user/ssh_signing_keys")\n'
                '    printf "ssh-ed25519 ' + key_body + '\\n"\n'
                '    python3 -c \'import signal; signal.signal(signal.SIGPIPE, signal.SIG_DFL); print(("ssh-ed25519 " + "A"*100 + "\\n") * 2000)\'\n'
                '    ;;\n'
                '  "ssh-key add")\n'
                '    echo "$*" >> "' + str(added) + '"\n'
                '    exit 1\n'
                '    ;;\n'
                'esac\n'
            )
            (bin_dir / "ssh").chmod(0o755)
            (bin_dir / "gh").chmod(0o755)
            env = {
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "GIT_NAME": "Octo Cat",
                "GIT_EMAIL": "octo@example.com",
                "SIGN": "1",
            }
            result = subprocess.run(["bash", str(STICK / "github.sh"), "box"], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(added.exists(), "existing signing key should not be added again")

    def test_missing_signing_key_is_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp, "bin")
            bin_dir.mkdir()
            added = Path(tmp, "added")
            key_body = "AAAAC3NzaC1lZDI1NTE5AAAAIMissingSigningKeyBody"
            (bin_dir / "ssh").write_text(
                "#!/usr/bin/env bash\n"
                'cmd=${!#}\n'
                'case "$cmd" in\n'
                '  hostname) echo box ;;\n'
                '  *known_hosts*) cat >/dev/null ;;\n'  # an early exit gives `gh api meta` a SIGPIPE
                '  *"cat ~/.ssh/id_ed25519.pub"*) echo "ssh-ed25519 ' + key_body + ' box@test" ;;\n'
                '  *"git config --global gpg.format"*) echo "gh: octocat"; echo "successfully authenticated"; echo "signing: ssh key, commits true" ;;\n'
                '  *) exit 0 ;;\n'
                'esac\n'
            )
            (bin_dir / "gh").write_text(
                "#!/usr/bin/env bash\n"
                'case "$1 $2" in\n'
                '  "auth token") echo token ;;\n'
                '  "api meta") echo "github.com ssh-ed25519 AAAA" ;;\n'
                '  "api user/ssh_signing_keys") echo "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherKey" ;;\n'
                '  "ssh-key add") echo "$*" >> "' + str(added) + '" ;;\n'
                'esac\n'
            )
            (bin_dir / "ssh").chmod(0o755)
            (bin_dir / "gh").chmod(0o755)
            env = {
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "GIT_NAME": "Octo Cat",
                "GIT_EMAIL": "octo@example.com",
                "SIGN": "1",
            }
            result = subprocess.run(["bash", str(STICK / "github.sh"), "box"], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--type signing", added.read_text())

    def test_github_checks_ignore_forwarded_keys(self):
        # Ask ssh for the effective options of both GitHub probes without connecting.
        mocks = r"""
gh() { :; }
ssh() {
    case "${!#}" in
        hostname) echo box ;;
        *known_hosts*) cat >/dev/null ;;
        *"-T git@github.com"*) command ssh -G -F "$config" "$@" | grep -E '^(forwardagent|controlpath) ' ;;
    esac
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp, "ssh_config")
            config.write_text("Host *\n  ForwardAgent yes\n  ControlMaster auto\n  ControlPath /tmp/box-shared\n")
            env = {"config": str(config), "GIT_NAME": "Tester", "GIT_EMAIL": "tester@example.org"}
            script = mocks + (STICK / "github.sh").read_text()
            result = subprocess.run(["bash", "-c", script, "github", "box"], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.count("forwardagent no"), 2, result.stdout)
            self.assertNotIn("/tmp/box-shared", result.stdout)
