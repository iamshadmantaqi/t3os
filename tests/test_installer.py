"""Exercise installer disk checks and allocation with simulated devices."""

import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"
GUARD = (STICK / "early.sh").read_text().replace("/proc/cmdline", "/dev/stdin") \
    .replace("/autoinstall.yaml", '"$answers"').replace("/sys/block", "$sys").replace("/sys/dev/block", "$sys/dev/block") \
    .replace("sh /cdrom/t3os/screen.sh", ":").replace("/run/t3os/disk", "$sys/disk")
# $full is the disk with data, and $layout says what is on it.
PROBES = r"""
udevadm() { :; }
findmnt() { [ "$2 $3" = "MAJ:MIN /cdrom" ] && echo "  $boot"; }
lsblk() {
    case "$1 $2" in
        "-dno SIZE,MODEL") echo "  1T Disk" ;;
        "-dbnro NAME,TYPE,SIZE,ROTA,TRAN") echo "$disks" ;;
        "-nro NAME") echo "${3#/dev/}"; if [ "$3 $layout" = "/dev/$full partitions" ]; then echo "${full}1"; fi ;;
        *) exit 2 ;;
    esac
}
stat() { echo "${room:-1000 1000000}"; }  # total and free bytes of the firmware
mountpoint() { [ -n "$room" ]; }
mount() { [ "$*" = "-o remount,ro /sys/firmware/efi/efivars" ] && [ "$room" != "262044 1" ] && : >"$sys/read-only"; }
wipefs() {
    case "$5 $layout" in
        "/dev/$full unreadable") return 1 ;;
        "/dev/$full filesystem") echo xfs ;;
    esac
}
"""
STICK_DISK = "sda disk 8000000000 1 usb"
NVME = "nvme0n1 disk 512000000000 0 nvme"
SSD = "sdb disk 1000000000000 0 sata"
HARD_DISK = "sdc disk 4000000000000 1 sata"
USB_SSD = "sdd disk 2000000000000 0 usb"


class DiskGuardTests(unittest.TestCase):
    def install(self, *disks, flag="t3os.auto", full="", layout="partitions", boot="8:1", stick=STICK_DISK, room=""):
        """The disk that early.sh gives to the installer, or its message when it stops."""
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp, "autoinstall.yaml")
            shutil.copy(STICK / "autoinstall.yaml", config)
            card = Path(tmp, "mmcblk1/device")
            card.mkdir(parents=True)
            (card / "type").write_text("SD\n")
            # sysfs: 8:1 is sda1, 8:0 is sda, and 252:0 is what Ventoy puts on top of sda1.
            sda, ventoy = Path(tmp, "devices/sda"), Path(tmp, "devices/dm-0")
            for folder in (sda / "sda1", ventoy / "slaves", Path(tmp, "dev/block")):
                folder.mkdir(parents=True)
            (sda / "sda1/partition").write_text("1\n")
            (ventoy / "slaves/sda1").symlink_to(sda / "sda1")
            for number, device in (("8:0", sda), ("8:1", sda / "sda1"), ("252:0", ventoy)):
                Path(tmp, "dev/block", number).symlink_to(device)
            Path(tmp, "sda").symlink_to(sda)
            result = subprocess.run(
                ["sh", "-c", PROBES + GUARD], input=f"autoinstall {flag} ---\n", text=True, capture_output=True,
                env={"disks": "\n".join((stick, *disks)), "full": full, "layout": layout, "boot": boot,
                     "answers": str(config), "sys": tmp, "room": room, "PATH": os.environ["PATH"]})
            before, after = (path.read_text() for path in (STICK / "autoinstall.yaml", config))
            if result.returncode:
                self.assertEqual(after, before, "stopped, but the installer has a disk")
                return result.stderr
            disk = result.stdout.split("installing on /dev/")[1].split()[0]
            self.assertEqual(after.replace("nvram: false", "nvram: true"), before.replace("@DISK@", f"/dev/{disk}"))
            self.assertEqual("update_nvram: false" in after, Path(tmp, "read-only").exists())
            return disk + " without a boot entry" * ("update_nvram: true" not in after)

    def test_a_full_firmware_does_not_stop_the_install_after_the_erase(self):
        for room in ("262044 196328", "262044 4096", "0 0"):  # the last one does not say what is free
            self.assertEqual(self.install(NVME, room=room), "nvme0n1")
        for room in ("262044 4095", "131072 0"):
            self.assertEqual(self.install(NVME, room=room), "nvme0n1 without a boot entry")
        self.assertIn("NO-BOOT-ENTRY", self.install(NVME, room="262044 1"))  # cannot be read-only

    def test_unattended_install_requires_blank_disks(self):
        self.assertEqual(self.install(NVME), "nvme0n1")
        for layout in ("partitions", "filesystem", "unreadable"):
            for full in ("nvme0n1", "sdc"):  # also a disk that the install would not use
                with self.subTest(layout=layout, full=full):
                    self.assertNotIn(self.install(NVME, HARD_DISK, full=full, layout=layout), ("nvme0n1", "sdc"))

    def test_never_takes_the_drive_that_it_runs_from(self):
        # Not every stick says that it is USB. Here it is also the largest SSD.
        stick = "sda disk 2000000000000 0 sata"
        for boot in ("8:0", "8:1", "252:0", "8:1\n  8:1"):  # a whole disk, a partition, Ventoy, and mounted twice
            for flag in ("t3os.auto", "t3os.erase"):
                with self.subTest(boot=boot, flag=flag):
                    self.assertEqual(self.install(NVME, flag=flag, boot=boot, stick=stick), "nvme0n1")
        for boot in ("", "0:35", "8:1\n252:9"):  # no mount, a copy in memory, two different mounts
            for flag in ("t3os.auto", "t3os.erase"):
                with self.subTest(boot=boot, flag=flag):
                    self.assertIn("BOOT-DRIVE-UNKNOWN: ", self.install(flag=flag, boot=boot, stick=stick))

    def test_only_erase_entry_bypasses_the_guard(self):
        commands = [line for line in (STICK / "grub.cfg").read_text().splitlines()
                    if line.strip().startswith("linux ")]
        self.assertEqual([self.install(NVME, full="nvme0n1", flag=cmd) == "nvme0n1" for cmd in commands], [False, True])
        self.assertNotEqual(self.install(NVME, full="nvme0n1", flag=""), "nvme0n1")

    def test_a_stop_says_what_to_do(self):
        message = self.install(NVME, full="nvme0n1")
        self.assertIn("DISK-NOT-EMPTY: /dev/nvme0n1 (1T Disk) is not empty. Nothing was erased.", message)
        self.assertIn("remove the USB drive", message)
        self.assertIn("pick ERASE", message)

    def test_erase_stops_and_names_the_disks_when_there_is_more_than_one(self):
        for flag in ("t3os.auto", "t3os.erase"):
            message = self.install(NVME, HARD_DISK, USB_SSD, full="sdc", flag=flag)
            self.assertIn({"t3os.auto": "DISKS-NOT-EMPTY: ", "t3os.erase": "SEVERAL-DISKS: "}[flag], message)
            self.assertIn("/dev/nvme0n1 (1T Disk)\n/dev/sdc (1T Disk)", message)
            self.assertIn("disconnect each disk that you want to keep", message)
            self.assertNotIn("sdd", message)  # a USB drive is not in the way
        self.assertEqual(self.install(NVME, USB_SSD, full="nvme0n1", flag="t3os.erase"), "nvme0n1")

    def test_takes_the_largest_internal_ssd_or_else_the_largest_disk(self):
        card, emmc = "mmcblk1 disk 256000000000 0 mmc", "mmcblk0 disk 62000000000 0 mmc"
        tiny = ("fd0 disk 4096 1", "sde disk 0 1", "mmcblk0boot0 disk 4194304 0 mmc")
        cache, small = "sdf disk 32000000000 0 sata", "sdg disk 16000000000 0 sata"
        for disks, pick in (((NVME, SSD, HARD_DISK, USB_SSD), "sdb"), ((HARD_DISK, USB_SSD, card), "sdc"),
                            ((emmc, card, *tiny), "mmcblk0"), ((cache, HARD_DISK), "sdc"), ((small, cache), "sdf")):
            with self.subTest(pick=pick):
                self.assertEqual(self.install(*disks), pick)
        for flag in ("t3os.auto", "t3os.erase"):
            self.assertIn("NO-DISK: ", self.install(USB_SSD, card, *tiny, flag=flag))
            self.assertIn("/dev/sdg (1T Disk) is too small.", self.install(USB_SSD, small, flag=flag))

    def test_data_on_a_usb_drive_does_not_stop_the_install(self):
        self.assertEqual(self.install(NVME, USB_SSD, full="sdd"), "nvme0n1")


class ScreenTests(unittest.TestCase):
    """What screen.sh shows. It draws on a file here."""

    def draw(self, *calls, log="", disk="/dev/nvme0n1 (1T Disk)", **more):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "log").write_text(log)
            (tmp / "disk").write_text(disk + "\n")
            env = {"PATH": os.environ["PATH"], "TERMINAL": str(tmp / "tty"), "STATE": str(tmp), "LOG": str(tmp / "log"), **more}
            for call in calls:
                subprocess.run(["sh", str(STICK / "screen.sh"), *call], env=env, check=True)
            return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", (tmp / "tty").read_text())

    def test_a_stop_says_what_happened_what_is_safe_and_what_to_do(self):
        text = self.draw(("step", "1"), ("stop", "NO-DISK", "NO DISK", "It sees no disk.", "Do this.", "Then that.", "If not: stop."))
        order = ["NO DISK", "It sees no disk.", "Nothing was erased.", "What to do", "1. Do this.", "2. Then that.",
                 "-  If not: stop.", "photo", "Code NO-DISK."]
        self.assertEqual(sorted(order, key=text.index), order)

    def test_a_failure_shows_the_error_and_not_the_noise_around_it(self):
        log = """+ cp /cdrom/pool/a.deb /target
cp: cannot stat '/cdrom/pool/a.deb': No such file or directory
curtin.util.ProcessExecutionError: Unexpected error while running command.
Exit code: 1
Stderr: ''
finish: subiquity/Late/run: Command returned non-zero exit status 1.
  running sh /cdrom/t3os/screen.sh failed
"""
        early, ubuntu, t3os = (self.draw(("step", at), ("failed",), log=log) for at in "123")
        for text, code in ((early, "CHECK-FAILED"), (ubuntu, "UBUNTU-FAILED"), (t3os, "T3OS-FAILED")):
            self.assertIn(f"Code {code}.", text)
            self.assertIn("last error was:\n\n  cp: cannot stat '/cdrom/pool/a.deb': No such file", re.sub(r" +\n", "\n", text))
        self.assertIn("Nothing was erased.", early)
        for text in (ubuntu, t3os):  # never promise this after the install began
            self.assertNotIn("Nothing was erased", text)
            self.assertIn("Treat its old data as gone.", " ".join(text.split()))

    def test_a_failure_shows_an_error_that_is_only_in_the_events(self):
        events = """subiquity/Install/install:
 subiquity/Install/install/curtin_install: installing missing packages
{}
subiquity/Error/run:
 subiquity/Error/run/command_0: sh /cdrom/t3os/screen.sh failed
"""
        with tempfile.TemporaryDirectory() as tmp:
            journalctl = Path(tmp, "journalctl")  # -F lists the tags, and -t picks one
            journalctl.write_text("""#!/bin/sh
case "$*" in
*-F*) printf '%s\\n' subiquity_echo.7 subiquity_event.7 kernel ;;
*) for tag; do [ ! -e "$JOURNAL/$tag" ] || cat "$JOURNAL/$tag"; done ;;
esac
""")
            journalctl.chmod(0o755)
            env = {"LOG": "", "JOURNAL": tmp, "PATH": f"{tmp}:{os.environ['PATH']}"}
            Path(tmp, "subiquity_echo.7").write_text("policy-rc.d returned 101, not running 'restart ssh.socket'\n"
                                                   "install: No such file or directory\n  running sh /cdrom/t3os/screen.sh failed\n")
            for event, shown in (
                ("subiquity/Install/install: Failed to use fsimage: 'a.squashfs'", "Failed to use fsimage: 'a.squashfs'"),
                # Our script says more than the event about it.
                ("subiquity/Install/install: Command execution failure: ['late.sh']", "install: No such file or directory"),
                # A command of the installer. The last line of mount does not say what is wrong.
                ("subiquity/Install/install: Unexpected error while running command.\nCommand: ['mount', 'a.squashfs']\n"
                 "Exit code: 32\nStderr: mount: /tmp/a: bad superblock on /dev/loop7, or other error.\n"
                 "       dmesg(1) may have more information after failed mount system call.\n        ",
                 "mount: /tmp/a: bad superblock on /dev/loop7, or other error."),
            ):
                with self.subTest(event=event):
                    Path(tmp, "subiquity_event.7").write_text(events.format(event))
                    text = self.draw(("step", "2"), ("failed",), **env)
                    self.assertIn(f"last error was:\n\n  {shown}\n", re.sub(r" +\n", "\n", text))

    def test_a_failure_keeps_the_screen_of_a_stop(self):
        self.assertIn("NO DISK", self.draw(("step", "1"), ("stop", "NO-DISK", "NO DISK", "None."), ("failed",)))

    def test_the_ubuntu_step_says_what_it_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, size in (("", 1200), (".ubuntu-server", 160), (".ubuntu-server.installer", 900)):
                with open(tmp / f"ubuntu-server-minimal{name}.squashfs", "wb") as file:
                    file.truncate(size * 10**6)
            env = {"PATH": f"{tmp}:{os.environ['PATH']}", "STATE": str(tmp), "CASPER": str(tmp), "MOUNTS": str(tmp / "mounts")}

            def detail(mounts, rsync, used=0):
                (tmp / "mounts").write_text(mounts)
                for name, script in (("pgrep", f"exit {0 if rsync else 1}"), ("df", f"echo; echo /dev/x 9 {used * 10**6 // 1024} 9 1% /target")):
                    (tmp / name).write_text(f"#!/bin/sh\n{script}\n")
                    (tmp / name).chmod(0o755)
                return subprocess.run(["sh", str(STICK / "screen.sh"), "detail"], env=env, check=True, capture_output=True, text=True).stdout
            target = "/dev/mapper/a /target ext4 rw 0 0\n"
            before = detail("", False)
            self.assertEqual(detail(target, False), before)
            self.assertIn("1.7 of about 2.7 GB", detail(target, True, 1700))  # not the files of the installer itself
            self.assertIn("5.0 of about 5.0 GB", detail(target, True, 5000))
            self.assertNotEqual(detail(target, False), before)

    def test_every_line_fits_on_a_screen_of_80_columns(self):
        long = "word " * 60
        for calls in ([("step", str(n))] for n in range(1, 5)), ([("step", "1"), ("stop", "A", "T", long, long, "If " + long)],):
            for call in calls:
                self.assertLessEqual(max(map(len, self.draw(*call).splitlines())), 80)
        # The cut must not leave half of a letter, wherever it falls.
        for model in ("Example NVMe SSD 1TB with Heat Sink", "é" * 60, "x" + "é" * 60):
            for step in "234":
                text = self.draw(("step", step), disk=f"/dev/nvme0n1 (931.5G {model})")
                self.assertLessEqual(max(map(len, text.splitlines())), 80)
                self.assertIn("Install Ubuntu on /dev/nvme0n1 (931.5G ", text)
        self.assertIn("1TB with He...\n", self.draw(("step", "2"), disk="/dev/nvme0n1 (931.5G Example NVMe SSD 1TB with Heat Sink)"))


class StageTests(unittest.TestCase):
    def test_private_umask_keeps_system_files_public_and_credentials_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stick, bin_dir = tmp / "stick", tmp / "path"
            shutil.copytree(STICK, stick, ignore=shutil.ignore_patterns(".cache"))
            (tmp / "VERSION").write_text(f"version=0.0.1\nstage=alpha\ncommit={'a' * 40}\n")
            for name in ("bin", "docs", "README.md", "UPDATING.md"):
                (tmp / name).symlink_to(STICK.parent / name)
            (tmp / "id.pub").write_text("ssh-ed25519 AAAA test\n")
            # The first download comes after staging. Stop the build there.
            bin_dir.mkdir()
            (bin_dir / "curl").write_text("#!/bin/sh\nexit 1\n")
            (bin_dir / "curl").chmod(0o755)
            env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp), "BASE_ISO": "unused",
                   "T3OS_USER": "tester", "T3OS_HOME": str(tmp / "keys"), "SSH_KEYS_FILE": str(tmp / "id.pub")}
            subprocess.run(["bash", "-c", 'umask 077; chmod -R go= "$1/root"; exec "$1/build.sh"', "stage", stick],
                           env=env, capture_output=True)
            stage = stick / ".cache/stage/t3os"
            self.assertTrue((stage / "debs").is_dir(), "the build stopped before the downloads")
            mode = lambda path: path.stat().st_mode & 0o777
            guide = stage / "root/usr/local/share/t3os/guide"
            for path in [stage / "root", *(stage / "root").rglob("*")]:
                source = stick / "root" / path.relative_to(stage / "root")
                if not source.exists():  # build.sh adds these from outside root/
                    source = next(s for s in (STICK / path.name, STICK.parent / "bin" / path.name,
                                              STICK.parent / path.relative_to(guide) if guide in path.parents else path)
                                  if s.exists())
                runs = path.is_dir() or mode(source) & 0o100
                self.assertEqual(mode(path), 0o755 if runs else 0o644, path)
            self.assertTrue(mode(stage / "root/usr/local/bin/t3os-doctor") & 0o100)
            self.assertTrue((guide / "README.md").is_file())
            self.assertIn("a" * 40, (guide / "VERSION").read_text())
            self.assertEqual(mode(stage / "ssh_host_ed25519_key"), 0o600)
            self.assertEqual(mode(stick / ".cache"), 0o700)


class StorageTests(unittest.TestCase):
    """Exercise first-boot allocation with a simulated volume group after swap."""

    def allocate(self, free, existing="", in_root=0):
        script = r"""
set -euo pipefail
. "$1"
PATH=/nonexistent  # Never run a real disk tool, even if the installer changes.
vg=ubuntu-vg-1  # storage() looks it up
vg_gib() { echo "$remaining"; }
lvs() { [[ $1 == "$vg/$existing" ]]; }
lvcreate() {
    echo "$@"
    if [[ $3 == t3 ]]; then
        remaining=$((remaining - ${5%g}))
        existing=t3
    fi
}
make_data_volumes
"""
        result = subprocess.run(
            ["bash", "-c", script, "storage", STICK / "root/usr/local/lib/t3os/storage.sh"],
            env={"remaining": str(free), "existing": existing, "in_root": str(in_root)}, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    HOME = "-y -n home -l 100%FREE ubuntu-vg-1"

    def test_t3_gets_a_quarter_of_the_space_within_limits(self):
        for free, size in ((64, 32), (256, 64), (1700, 128)):
            self.assertEqual(self.allocate(free), [f"-y -n t3 -L {size}g ubuntu-vg-1", self.HOME])

    def test_retry_after_reserving_t3_only_adds_home(self):
        self.assertEqual(self.allocate(192, existing="t3"), [self.HOME])
        self.assertEqual(self.allocate(0, existing="home"), [])

    def test_small_disk_has_one_volume(self):
        self.assertEqual(self.allocate(63), [self.HOME])

    def test_a_swap_file_does_not_change_which_disks_get_a_volume_for_t3(self):
        self.assertEqual(self.allocate(84, in_root=20), ["-y -n t3 -L 32g ubuntu-vg-1", self.HOME])
        self.assertEqual(self.allocate(83, in_root=20), [self.HOME])

    def test_swap_is_at_most_an_eighth_of_the_disk_and_on_a_small_one_a_file(self):
        script = r"""
. "$1"
PATH=/nonexistent
vg=ubuntu-vg-1
vg_gib() { echo "$group_gib"; }
root_gib() { echo "$((group_gib < 200 ? group_gib / 2 : 100))"; }
awk() { echo "$ram_gib"; }
lvs() { return 1; }
lvcreate() { echo "$@"; }
blkid() { [[ $* == *swap.img ]] || echo swap; }
fallocate() { echo "$@"; }
chmod() { :; }
mkswap() { :; }
make_swap
echo "$swap"
"""
        for disk, ram, size, file in ((61, 8, 7, False), (126, 8, 15, True), (235, 64, 29, True), (500, 16, 32, False),
                                      (500, 64, 62, False), (1800, 64, 64, False)):
            with self.subTest(disk=disk, ram=ram):
                result = subprocess.run(
                    ["bash", "-c", script, "storage", STICK / "root/usr/local/lib/t3os/storage.sh"],
                    env={"group_gib": str(disk), "ram_gib": str(ram)}, text=True, capture_output=True)
                self.assertEqual(result.stdout, f"-l {size}g /swap.img\n/swap.img\n" if file else
                                 f"-y -n swap -L {size}g ubuntu-vg-1\n/dev/ubuntu-vg-1/swap\n", result.stderr)


class FirstBootTests(unittest.TestCase):
    def test_every_pc_gets_a_name(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        name = "name() {" + text.split("\nname() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
        script = "set -euo pipefail\nhostnamectl() { echo $2; }\nsed() { :; }\nsystemctl() { :; }\n" + name.replace("/sys/class/net", "$PWD/net") \
            .replace("/etc/machine-id", "machine-id").replace("/etc/hosts", "hosts") + "name"
        for cards, host in ((("enp1s0", "wlp2s0", "enx00aa"), "t3os-0001"), (("wlp2s0", "enx00aa"), "t3os-0002"),
                            (("eth0", "enx00aa"), "t3os-0003"), (("enx00aa", "lo"), "t3os-0004"), (("lo",), "t3os-cdef")):
            with self.subTest(cards=cards), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "machine-id").write_text("0123456789abcdef\n")
                Path(tmp, "net").mkdir()
                for number, card in enumerate(("enp1s0", "wlp2s0", "eth0", "enx00aa", "lo"), 1):
                    if card in cards:
                        Path(tmp, "net", card).mkdir()
                        Path(tmp, "net", card, "address").write_text(f"02:00:00:00:00:{number:02}\n")
                result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True, env={
                    "T3OS_HOSTNAME": "", "T3OS_HOSTNAME_PREFIX": "t3os", "T3OS_LOCK_PASSWORD": "0", "PATH": os.environ["PATH"]})
                self.assertEqual(result.stdout.strip(), host, result.stderr)

    def test_a_blocked_website_stops_only_its_own_step(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        steps = text.split("\nfinished=()", 1)[1].split("\n# Use the same tools", 1)[0]
        script = "set -Eeuo pipefail\nstate=$PWD\nagetty() { :; }\nfinished=()" + \
            steps.replace("/usr/local/lib/t3os/console", ":") + r"""
good() { echo fine; }
blocked() { echo "curl: (6) Could not resolve host: example.com" >&2; false; echo "after the error"; }
sync() { [[ -e good.done ]] || touch good.synced; }  # before the stamp, for a power cut
finished=(start)  # the Bash of macOS cannot expand an empty array
try_step blocked "installing a (slow)"
try_step good "installing b (slow)"
echo "finished: ${finished[*]}"
echo "failed: ${failed[*]}: $(last_line "${failed[0]}")"
step blocked "installing a"
echo "after the error"
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True)
            self.assertTrue(Path(tmp, "good.done").exists())
            self.assertTrue(Path(tmp, "good.synced").exists())
            self.assertFalse(Path(tmp, "blocked.done").exists())
        reason = "curl: (6) Could not resolve host: example.com"
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("after the error", result.stdout)
        self.assertIn(f"finished: start installing b\nfailed: blocked: {reason}\n", result.stdout, result.stderr)
        self.assertTrue(result.stdout.endswith(f"t3os: blocked failed, retrying in 20 s: {reason}\n"), result.stdout)

    def test_the_dev_tools_install_next_to_the_other_steps(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        steps = text.split("\nfinished=()", 1)[1].split("\n# Use the same tools", 1)[0]
        lanes = "\n(\n  status()" + text.split("\n(\n  status()", 1)[1].split("\n# Try the failed steps", 1)[0]
        script = "set -Eeuo pipefail\nstate=$PWD\nagetty() { :; }\nfinished=()" + \
            steps.replace("/usr/local/lib/t3os/console", "show") + r"""
sync() { :; }
show() { [[ $1 != *"dev tools"* ]] || { echo "$minutes min: $1" >>screen; touch "shown.${1##* }"; }; }
sleep() { command sleep 0.01; }
wait_for() { until [[ -e $1 ]]; do sleep 0.01; done; }
tools() {
  echo ran >>tools.runs; touch tools.up; wait_for desktop.up
  [[ ! -e online ]] || return 0
  # The screen names the tool only after all the other steps.
  echo "==> Installing Go"; wait_for shown.Go
  echo "from https://go.dev"; echo "==> Installing Chromium (170 MB)"; wait_for shown.Chromium
  echo blocked; false; echo "after the error"
}
desktop() { echo ran >>desktop.runs; touch desktop.up; wait_for tools.up; }
claude() { [[ -e online ]] || { echo no claude; false; }; }
codex() { :; }
t3code() { until grep -q Go tools.log; do sleep 0.01; done; }
finished=(start)  # the Bash of macOS cannot expand an empty array
""" + lanes + r"""
echo "finished: ${finished[*]}"
echo "failed: ${failed[*]-}"
"""
        with tempfile.TemporaryDirectory() as tmp:
            def boot():
                result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                lines = result.stdout.splitlines()
                return [line for line in lines if line.startswith("t3os: ")], lines[-2:]
            screen, end = boot()
            self.assertEqual(screen, [f"t3os: installing {what}" for what in (
                "the agent screen", "Claude Code", "Codex", "T3 Code", "dev tools (slow): Go", "dev tools (slow): Chromium")])
            self.assertEqual(Path(tmp, "screen").read_text().splitlines(), [
                "0 min: installing dev tools (slow): Go", "0 min: installing dev tools (slow): Chromium"])
            self.assertEqual(end, ["finished: start installing the agent screen installing Codex installing T3 Code",
                                   "failed: claude tools"])
            self.assertTrue(Path(tmp, "tools.log").read_text().endswith("(170 MB)\nblocked\n"))
            self.assertFalse(Path(tmp, "tools.done").exists())
            # The next try runs only the two steps that failed.
            Path(tmp, "online").touch()
            screen, end = boot()
            self.assertEqual(screen[0], "t3os: installing Claude Code")
            self.assertEqual(end, ["finished: start installing the agent screen installing Claude Code installing Codex "
                                   "installing T3 Code installing dev tools", "failed: "])
            self.assertEqual(Path(tmp, "tools.runs").read_text(), "ran\nran\n")
            self.assertEqual(Path(tmp, "desktop.runs").read_text(), "ran\n")

    def test_the_installers_stay_in_the_service(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        code = re.sub(r"^\s*#.*$", "", text, flags=re.M)
        self.assertIn("runuser -u", code)
        self.assertNotRegex(code, r"runuser (-l|--login|-) ")

    def test_go_install_and_cargo_install_are_on_path(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        line = re.search(r"^tool_path='([^']+)'$", text, re.M).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            for folder, name in (("go/bin", "gohi"), (".cargo/bin", "rshi")):
                f = Path(tmp, folder, name)
                f.parent.mkdir(parents=True)
                f.write_text("#!/bin/sh\n")
                f.chmod(0o755)
            r = subprocess.run(["bash", "-c", f'HOME={tmp}; {line}; command -v gohi; command -v rshi'],
                               capture_output=True, text=True, env={"HOME": tmp, "PATH": "/usr/bin:/bin"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual([Path(p).name for p in r.stdout.split()], ["gohi", "rshi"])

    @unittest.skipUnless(shutil.which("flock"), "needs flock")
    def test_two_steps_never_use_apt_at_the_same_time(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        steps = "one_apt() {" + text.split("\none_apt() {", 1)[1].split("\n# A power cut during", 1)[0]
        script = "set -Eeuo pipefail\n" + steps.replace("/run/t3os-firstboot", "$PWD") \
            .replace("/usr/local/sbin/t3os-desktop-setup", "setup") + r"""
use_apt() { echo "$1 starts" >>apt; sleep 0.3; echo "$1 ends" >>apt; }
setup() { use_apt desktop; false; echo "after the error"; }
as_user() { case $1 in *install-deps*) use_apt playwright ;; esac; }
desktop & one=$!
tools & two=$!
wait $two
! wait $one
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("failed", result.stdout)
            turns = Path(tmp, "apt").read_text().splitlines()
        self.assertCountEqual(turns, ["desktop starts", "desktop ends", "playwright starts", "playwright ends"])
        self.assertEqual(turns[0].split()[0], turns[1].split()[0])

    def test_failed_steps_are_tried_again_for_10_minutes(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        start = "\n[[ -e $state/retry ]]"
        block = start + text.split(start, 1)[1].split("\nfinished=()", 1)[0]
        script = "set -euo pipefail\nstate=$PWD\nstatus() { echo $1; }\nlast_line() { :; }\nfailed=($names)\n" + block
        for names, minutes, done in (("claude", 0, False), ("claude", 9, False), ("claude", 11, True), ("", 0, True)):
            with self.subTest(names=names, minutes=minutes), tempfile.TemporaryDirectory() as tmp:
                if minutes:
                    Path(tmp, "retry").touch()
                    os.utime(Path(tmp, "retry"), (time.time() - minutes * 60,) * 2)
                result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True,
                                        env={"names": names, "PATH": os.environ["PATH"]})
                self.assertEqual((result.returncode, Path(tmp, "done").exists(), Path(tmp, "retry").exists()),
                                 (0, True, False) if done else (1, False, True), result.stderr)

    def test_a_name_with_the_word_incomplete_does_not_make_the_ready_screen_yellow(self):
        console = (STICK / "root/usr/local/lib/t3os/console").read_text() \
            .replace("/etc/issue.d", "issue.d").replace("/usr/local/lib/t3os/release", "echo test")
        rest = "ssh sam@incomplete-box (no Tailscale key on the stick: local network only)"
        for status, title in (
                (f"ready: {rest}", "42m  READY "),
                ("ready: ssh sam@box (Tailscale not joined: invalid key)", "43m  READY, BUT SOMETHING IS MISSING "),
                (f"incomplete, desktop failed (see /var/lib/t3os/desktop.log): {rest}", "43m  READY, BUT SOMETHING IS MISSING "),
                (f"dev tools incomplete (see /var/lib/t3os/tools.log): {rest}", "43m  READY, BUT SOMETHING IS MISSING ")):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                subprocess.run(["bash", "-c", console, "console", status], cwd=tmp, check=True)
                self.assertIn(title, Path(tmp, "issue.d/t3os.issue").read_text())

    def test_the_ping_says_only_that_an_install_finished(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        ping = "count_install() {" + text.split("\ncount_install() {", 1)[1].split("\nEOF\n}\n", 1)[0] + "\nEOF\n}\n"
        script = "set -Eeuo pipefail\nstate=$PWD\ntrap 'echo trapped' ERR\n" \
            'curl() { echo "${@: -1}" >>urls; cat >body; return 6; }\n' + ping + "count_install\ncount_install\necho rebooting"
        for on in ("1", "0", None):  # None: settings from before the ping
            with self.subTest(on=on), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True,
                                        env={"PATH": os.environ["PATH"]} | ({"T3OS_INSTALL_PING": on} if on else {}))
                # A failed ping does not stop first boot.
                self.assertEqual((result.returncode, result.stdout), (0, "rebooting\n"), result.stderr)
                self.assertEqual(Path(tmp, "body").exists(), on == "1")
                if on != "1":
                    continue
                # Running first boot again does not send it again.
                self.assertEqual(Path(tmp, "urls").read_text(), "https://ingest.t3.codes/v2/events\n")
                body = json.loads(Path(tmp, "body").read_text())
                (event,) = body.pop("events")
                self.assertEqual(body, {"schemaVersion": 2, "tier": "minimal", "installId": None})
                self.assertRegex(event.pop("uuid"), r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-8[0-9a-f]{3}-[0-9a-f]{12}$")
                self.assertRegex(event.pop("timestamp"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
                self.assertEqual(event, {"event": "t3os.install_completed", "properties": {}})


class DevToolsTests(unittest.TestCase):
    def test_a_tool_from_github_needs_a_release_tag(self):
        tools = {  # its newest tag, the file of that release, and where the program is in it
            "delta": ("0.1", "delta-0.1-x86_64-unknown-linux-musl.tar.gz", "delta-0.1-x86_64-unknown-linux-musl/delta"),
            "lazygit": ("v0.2", "lazygit_0.2_Linux_x86_64.tar.gz", "lazygit"),
            "fd": ("v0.3", "fd-v0.3-x86_64-unknown-linux-musl.tar.gz", "fd-v0.3-x86_64-unknown-linux-musl/fd"),
            "rg": ("0.4", "ripgrep-0.4-x86_64-unknown-linux-musl.tar.gz", "ripgrep-0.4-x86_64-unknown-linux-musl/rg"),
            "just": ("0.5", "just-0.5-x86_64-unknown-linux-musl.tar.gz", "just"),
            "cloc": ("v0.6", "cloc-0.6.pl", None),
            "hyperfine": ("v0.7", "hyperfine-v0.7-x86_64-unknown-linux-musl.tar.gz", "hyperfine-v0.7-x86_64-unknown-linux-musl/hyperfine")}
        stubs = dict.fromkeys("git gh tig jq btop tmux fnm ffmpeg yt-dlp tokei go bun vp pnpm opencode ccusage npx".split(), "") | {
            "uname": '[ "$1" = -s ] && echo Linux || echo x86_64',
            # A lookup answers $ANSWER with the project and its tag. A download is a real file.
            "curl": """for url; do :; done
                case $url in
                */releases/latest) p=${url#https://github.com/} p=${p%/releases/latest}
                    printf "$ANSWER" "$p" "$(cat "$HOME/tags/${p#*/}")"; exit $STATUS ;;
                esac
                echo "$url" >>"$HOME/downloads"; cp "$HOME/files/${url##*/}" $3"""}
        for status, answer, works in (("0", "https://github.com/%s/releases/tag/%s", True), ("0", "https://github.com/%s/releases", False),
                                      ("35", "", False), ("56", "https://github.com/%s/releases/tag/%s", False)):
            with self.subTest(curl=status, answer=answer), tempfile.TemporaryDirectory() as tmp:
                for name, text in stubs.items():
                    Path(tmp, name).write_text(f"#!/bin/bash\n{text}\n")
                    Path(tmp, name).chmod(0o755)
                for name in ("bash", "cat", "chmod", "cp", "install", "mkdir", "mktemp", "rm", "tar"):
                    Path(tmp, name).symlink_to(shutil.which(name))
                Path(tmp, "tags").mkdir()
                Path(tmp, "files").mkdir()
                Path(tmp, "downloads").touch()
                for tool, (tag, file, inner) in tools.items():
                    Path(tmp, "tags", {"rg": "ripgrep"}.get(tool, tool)).write_text(tag)
                    Path(tmp, "program").write_text(f"This is {tool}")
                    if inner:
                        with tarfile.open(Path(tmp, "files", file), "w") as archive:
                            archive.add(Path(tmp, "program"), inner)
                    else:
                        shutil.copy(Path(tmp, "program"), Path(tmp, "files", file))
                result = subprocess.run(["bash", str(STICK / "install-linux-user.sh")], text=True, capture_output=True,
                                        env={"HOME": tmp, "PATH": tmp, "STATUS": status, "ANSWER": answer})
                installed = {path.name: path.read_text() for path in Path(tmp, ".local/bin").iterdir()}
                self.assertEqual(installed, {tool: f"This is {tool}" for tool in tools} if works else {}, result.stderr)
                self.assertEqual(len(Path(tmp, "downloads").read_text().split()), len(tools) if works else 0)

    def test_a_blocked_website_costs_only_its_own_tool(self):
        stubs = dict.fromkeys("git gh delta lazygit tig rg fd jq btop tmux ffmpeg cloc tokei just hyperfine go vp pnpm npx".split(), "") | {
            "uname": '[ "$1" = -s ] && echo Linux || echo x86_64',
            "bun": "mkdir -p ~/.bun/bin; cp $0 ~/.bun/bin/ccusage",
            "curl": """case "$*" in
                *fnm*) exit 6 ;;
                *yt-dlp*) echo half >"$3"; exit 18 ;;
                *opencode*) echo 'mkdir -p ~/.opencode/bin; echo >~/.opencode/bin/opencode; chmod +x ~/.opencode/bin/opencode' ;;
            esac"""}
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in stubs.items():
                Path(tmp, name).write_text(f"#!/bin/sh\n{text}\n")
                Path(tmp, name).chmod(0o755)
            for name in ("bash", "cat", "chmod", "cp", "install", "mkdir", "mktemp", "rm"):
                Path(tmp, name).symlink_to(shutil.which(name))
            result = subprocess.run(["bash", str(STICK / "install-linux-user.sh")], text=True, capture_output=True,
                                    env={"HOME": tmp, "PATH": tmp})
        self.assertEqual(result.returncode, 1)
        missing = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("  MISS")]
        self.assertEqual(missing, ["fnm", "yt-dlp"], result.stdout + result.stderr)

    def test_half_of_an_installer_does_not_run(self):
        stubs = dict.fromkeys("git gh delta lazygit tig rg fd jq btop tmux ffmpeg yt-dlp cloc tokei just hyperfine go npx ccusage".split(), "") | {
            "uname": '[ "$1" = -s ] && echo Linux || echo x86_64',
            # The first half of each installer already puts the program in its place.
            "curl": """case "$*" in *fnm*) t=fnm ;; *bun*) t=bun ;; *vite*) t=vp ;; *pnpm*) t=pnpm ;; *) t=opencode ;; esac
                echo "echo $t \\$* >>~/ran; echo >~/.local/bin/$t; chmod +x ~/.local/bin/$t"
                exit $STATUS"""}
        for status, code, ran in (("18", 1, ""), ("0", 0, "fnm --install-dir {}/.local/bin --skip-shell\nbun\nvp\npnpm\nopencode\n")):
            with self.subTest(curl=status), tempfile.TemporaryDirectory() as tmp:
                for name, text in stubs.items():
                    Path(tmp, name).write_text(f"#!/bin/sh\n{text}\n")
                    Path(tmp, name).chmod(0o755)
                for name in ("bash", "cat", "chmod", "env", "mkdir", "mktemp", "rm", "sh"):
                    Path(tmp, name).symlink_to(shutil.which(name))
                Path(tmp, "ran").touch()
                result = subprocess.run(["bash", str(STICK / "install-linux-user.sh")], text=True, capture_output=True,
                                        env={"HOME": tmp, "PATH": tmp, "STATUS": status})
                self.assertEqual(Path(tmp, "ran").read_text(), ran.format(tmp), result.stdout + result.stderr)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def test_half_of_an_installer_does_not_run_in_first_boot(self):
        text = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()
        tools = "try_tool_install() {" + text.split("\ntry_tool_install() {", 1)[1].split("\n# The agent screen:", 1)[0]
        # as_user runs its commands in the same way, but as the user.
        script = """as_user() { bash -c "set -o pipefail; $1"; }\none_apt() { :; }\nsleep() { :; }\n""" + tools + "\ntools"
        for status, ran in (("18", ""), ("0", "https://vite.plus\nhttps://astral.sh/uv/install.sh\n")):
            with self.subTest(curl=status), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "curl").write_text('#!/bin/sh\necho "echo $2 >>ran"\nexit $STATUS\n')
                Path(tmp, "curl").chmod(0o755)
                for name in ("bash", "sh"):
                    Path(tmp, name).symlink_to(shutil.which(name))
                Path(tmp, "ran").touch()
                subprocess.run(["bash", "-c", script], cwd=tmp, env={"PATH": tmp, "STATUS": status}, capture_output=True)
                self.assertEqual(Path(tmp, "ran").read_text(), ran)

    def test_a_failed_playwright_chromium_download_fails_verification(self):
        stubs = dict.fromkeys("git gh delta lazygit tig rg fd jq btop tmux fnm ffmpeg yt-dlp cloc tokei just curl hyperfine go vp pnpm opencode".split(), "") | {
            "uname": '[ "$1" = -s ] && echo Linux || echo x86_64',
            "bun": "mkdir -p ~/.bun/bin; cp $0 ~/.bun/bin/ccusage",
            "npx": "exit 1",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in stubs.items():
                Path(tmp, name).write_text(f"#!/bin/sh\n{text}\n")
                Path(tmp, name).chmod(0o755)
            for name in ("bash", "cat", "chmod", "cp", "install", "mkdir", "mktemp", "rm"):
                Path(tmp, name).symlink_to(shutil.which(name))
            result = subprocess.run(["bash", str(STICK / "install-linux-user.sh")], text=True, capture_output=True,
                                    env={"HOME": tmp, "PATH": tmp})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        missing = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("  MISS")]
        self.assertEqual(missing, ["playwright-chromium"], result.stdout + result.stderr)
        self.assertNotIn("All common tools present.", result.stdout)


class AgentUpdateTests(unittest.TestCase):
    def update(self, *tools, codex=".codex/packages/standalone/releases/1/bin/codex",
               removed=False):
        """Runs the hourly job with stand-ins for these tools. Returns its result and their calls."""
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir, log = Path(tmp, ".local/bin"), Path(tmp, "log")
            bin_dir.mkdir(parents=True)
            for name in (*tools, "curl"):
                script = f'#!/bin/sh\necho "{name} $*" >>{log}\n'
                if name == "curl":
                    script += f"echo 'echo installer $CODEX_NON_INTERACTIVE >>{log}'\n"
                file = Path(tmp, codex) if name == "codex" else Path(bin_dir, name)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(script)
                file.chmod(0o755)
                if name == "codex":
                    Path(bin_dir, name).symlink_to(file)
                    if removed:
                        file.unlink()
            result = subprocess.run(["bash", str(STICK / "root/usr/local/bin/t3os-update-agents")],
                                    env={"HOME": tmp}, text=True, capture_output=True)
            return result, log.read_text().splitlines()

    def test_the_hourly_update_leaves_the_codex_server_alone(self):
        result, calls = self.update("codex", "claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["curl -fsSL https://chatgpt.com/codex/install.sh", "installer 1",
                                 "claude install latest", "codex --version", "claude --version"])

    def test_a_codex_from_npm_updates_itself(self):
        result, calls = self.update("codex", "claude", codex=".local/lib/node_modules/@openai/codex/bin/codex.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["codex update", "claude install latest", "codex --version", "claude --version"])

    def test_the_hourly_update_does_not_bring_back_a_removed_codex(self):
        result, calls = self.update("claude")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls, ["claude install latest", "claude --version"])

    def test_the_hourly_update_does_not_bring_back_a_codex_whose_link_is_left(self):
        result, calls = self.update("codex", "claude", removed=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls, ["claude install latest", "claude --version"])
