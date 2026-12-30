"""Tests for the pure parsers in bin/t3os-doctor. Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_path = Path(__file__).resolve().parent.parent / "bin/t3os-doctor"
_loader = importlib.machinery.SourceFileLoader("t3os_doctor", str(_path))
_spec = importlib.util.spec_from_loader("t3os_doctor", _loader)
doctor = importlib.util.module_from_spec(_spec)
_loader.exec_module(doctor)


class UnlockTests(unittest.TestCase):
    def test_only_a_disk_that_asks_at_boot_fails(self):
        box = mock.Mock(linux=True, home=Path("/home/user"), fs=lambda path: ("btrfs", "/home"))
        for crypttab, mounts, status in (
                ("", "/media/user/backup\n", doctor.OK),  # a backup drive that somebody opened
                ("", "\n/\n", doctor.FAIL),
                ("", "/home\n", doctor.FAIL),
                ("disk UUID=abc none luks", "/var\n", doctor.FAIL),
                ("disk UUID=abc", "", doctor.FAIL),
                ("disk UUID=abc none luks,noauto", "/mnt\n", doctor.OK),
                ("disk UUID=abc - nofail", "/mnt\n", doctor.OK),
                ("disk UUID=abc none nofail", "/home\n", doctor.FAIL),
                ("disk UUID=abc none noauto", "/srv\n", doctor.FAIL),  # fstab needs it
                ("disk UUID=abc /etc/keys/home#1.key luks", "/home\n", doctor.OK),
                ("disk UUID=abc none luks,tpm2-device=auto", "/\n", doctor.OK),
                ("other UUID=def none tpm2-device=auto\ndisk UUID=abc none luks", "/\n", doctor.FAIL),
                ("# disk UUID=abc none tpm2-device=auto", "/\n", doctor.FAIL)):
            def run(cmd):
                return 0, mounts if "MOUNTPOINTS" in cmd else "disk sda\npart sda1\ncrypt disk\nlvm vg-root\n", ""
            files = {"/etc/crypttab": crypttab, "/etc/fstab": "# /dev/x /mnt ext4 defaults 0 2\n/dev/mapper/disk /srv ext4 defaults 0 2\n"
                                                              "/dev/mapper/disk /mnt ext4 noauto 0 2\n"}
            with self.subTest(crypttab=crypttab, mounts=mounts), mock.patch.object(doctor, "run", side_effect=run), \
                    mock.patch.object(doctor, "read", side_effect=files.get):
                self.assertEqual(doctor.boot_unlock(box)[0], status)


class TimeTests(unittest.TestCase):
    def test_synchronization_is_independent_of_the_http_clock_offset(self):
        for rc, value, expected in ((0, "no\n", doctor.WARN), (0, "yes\n", doctor.OK),
                                    (0, "", doctor.SKIP), (None, "", doctor.SKIP)):
            with self.subTest(value=value), mock.patch.object(doctor, "run", return_value=(rc, value, "")) as run:
                self.assertEqual(doctor.boot_time_sync(None)[0], expected)
                run.assert_called_once_with(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], timeout=3)


class TailscaleTests(unittest.TestCase):
    def _box(self, linux: bool, path: str = "") -> doctor.Box:
        box = object.__new__(doctor.Box)
        box.linux = linux
        box.path = path
        box.env = {"PATH": path} if path else {}
        return box

    def test_missing_tailscale_on_linux_does_not_probe_macos_app(self):
        missing = (None, "", "[Errno 2] No such file or directory: \x27/Applications/Tailscale.app/Contents/MacOS/Tailscale\x27")
        with mock.patch.object(doctor, "run", return_value=missing) as run:
            self.assertEqual(doctor.boot_tailscale(self._box(linux=True)), (doctor.FAIL, "tailscale not installed"))
            run.assert_not_called()

    def test_missing_tailscale_on_macos_uses_app_bundle_only_when_present(self):
        app = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        missing = (None, "", f"[Errno 2] No such file or directory: {app!r}")
        with mock.patch.object(doctor.os.path, "isfile", return_value=False), \
                mock.patch.object(doctor, "run", return_value=missing) as run:
            self.assertEqual(doctor.boot_tailscale(self._box(linux=False)), (doctor.FAIL, "tailscale not installed"))
            run.assert_not_called()

        reply = json.dumps({"BackendState": "Running", "Self": {"DNSName": "box.your-tailnet.ts.net."}})
        with mock.patch.object(doctor.os.path, "isfile", side_effect=lambda p: p == app), \
                mock.patch.object(doctor, "run", return_value=(0, reply, "")) as run:
            self.assertEqual(doctor.boot_tailscale(self._box(linux=False)), (doctor.OK, "box.your-tailnet.ts.net"))
            run.assert_called_once_with([os.path.realpath(app), "status", "--json"], env={})

    def test_tailscale_on_path_resolves_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            real = base / "tailscale-real"
            real.write_text("#!/bin/sh\n")
            real.chmod(0o755)
            link = base / "tailscale"
            link.symlink_to(real)
            reply = json.dumps({"BackendState": "Running", "Self": {"DNSName": "host.your-tailnet.ts.net."}})
            with mock.patch.object(doctor, "run", return_value=(0, reply, "")) as run:
                self.assertEqual(doctor.boot_tailscale(self._box(linux=True, path=tmp)),
                                 (doctor.OK, "host.your-tailnet.ts.net"))
                run.assert_called_once_with([os.path.realpath(str(link)), "status", "--json"], env={"PATH": tmp})


class LidTests(unittest.TestCase):
    def test_a_lid_setting_with_a_hyphen_is_named(self):
        box = object.__new__(doctor.Box)
        box.linux, box.laptop = True, True
        for values, expected in (
                (("suspend-then-hibernate", "", "hybrid-sleep"),
                 (doctor.FAIL, "lid close does something: HandleLidSwitch=suspend-then-hibernate, "
                               "HandleLidSwitchDocked=hybrid-sleep")),
                (("ignore", "", "ignore"), (doctor.OK, "lid close ignored")),
                ((None, "ignore", "ignore"), (doctor.FAIL, "lid close does something: HandleLidSwitch=unknown"))):
            replies = [(1, "", "") if value is None else (0, f's "{value}"\n', "") for value in values]
            with self.subTest(values=values), mock.patch.object(doctor, "run", side_effect=replies):
                self.assertEqual(doctor.boot_lid(box), expected)


class VncTests(unittest.TestCase):
    def test_the_managed_screen_needs_a_password_even_when_listening(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "run") as run, \
                mock.patch.object(doctor, "MANIFEST", Path(tmp, "AGENTS.md")):
            box = object.__new__(doctor.Box)
            box.linux, box.home = True, Path(tmp)
            password = box.home / ".config/t3os/vncpasswd"
            run.return_value = (0, "LISTEN 0 5 127.0.0.1:5999 0.0.0.0:*", "")
            self.assertEqual(doctor.screen_vnc(box), (doctor.OK, "VNC on 5999"))  # other Linux host
            doctor.MANIFEST.touch()
            for state in ("missing", "empty"):
                with self.subTest(state=state):
                    if state == "empty":
                        password.parent.mkdir(parents=True)
                        password.touch()
                    status, detail = doctor.screen_vnc(box)
                    self.assertEqual(status, doctor.WARN)
                    self.assertIn("stick/desktop.sh", detail)
            password.write_bytes(b"12345678")
            self.assertEqual(doctor.screen_vnc(box), (doctor.OK, "VNC on 5999"))

    def test_other_vnc_listeners_and_mac_screen_sharing_do_not_need_the_file(self):
        box = object.__new__(doctor.Box)
        with mock.patch.object(doctor, "run", return_value=(0, "LISTEN 0 5 127.0.0.1:5900 *:*", "")), \
                mock.patch.object(doctor, "MANIFEST", _path):
            box.linux = True
            self.assertEqual(doctor.screen_vnc(box), (doctor.OK, "VNC on 5900"))
            box.linux = False
            self.assertEqual(doctor.screen_vnc(box), (doctor.OK, "Screen Sharing on"))

    def test_t3os_does_not_warn_about_unrelated_listeners(self):
        box = object.__new__(doctor.Box)
        box.linux = True
        with mock.patch.object(doctor, "MANIFEST", _path), mock.patch.object(doctor, "run") as run:
            for port in (5900, 5910, 5951, 5984):  # 5984 is CouchDB
                with self.subTest(port=port):
                    run.return_value = (0, f"LISTEN 0 5 0.0.0.0:{port} 0.0.0.0:*\n", "")
                    self.assertEqual(doctor.screen_vnc(box)[0], doctor.OK)

    def test_t3os_warns_when_vnc_listens_outside_loopback(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "run") as run, \
                mock.patch.object(doctor, "MANIFEST", Path(tmp, "AGENTS.md")):
            box = object.__new__(doctor.Box)
            box.linux, box.home = True, Path(tmp)
            password = box.home / ".config/t3os/vncpasswd"
            password.parent.mkdir(parents=True)
            password.write_bytes(b"12345678")

            # Other Linux hosts may intentionally expose VNC on LAN.
            run.return_value = (0, "LISTEN 0 5 0.0.0.0:5999 0.0.0.0:*\n", "")
            self.assertEqual(doctor.screen_vnc(box), (doctor.OK, "VNC on 5999"))

            doctor.MANIFEST.touch()
            tailnet_ip = "100." + "64.0.1"
            for ss_out, expected in (
                ("LISTEN 0 5 127.0.0.1:5999 0.0.0.0:*\nLISTEN 0 5 [::1]:5999 [::]:*\n"
                 f"LISTEN 0 5 {tailnet_ip}%tailscale0:5999 0.0.0.0:*\n"
                 "LISTEN 0 5 [2001:db8::1]%tailscale0:5914 [::]:*\n"
                 "LISTEN 0 5 [2001:db8::1%tailscale0]:5915 [::]:*\n"
                 "LISTEN 0 5 127.0.0.1%lo:5911 0.0.0.0:*\nLISTEN 0 5 [::1]%lo:5912 [::]:*\n"
                 "LISTEN 0 5 [::ffff:127.0.0.1]:5913 [::]:*\n"
                 "LISTEN 0 5 0.0.0.0:22 0.0.0.0:*\nLISTEN 0 5 *:15999 *:*\n",
                 (doctor.OK, "VNC on 5911, 5912, 5913, 5914, 5915, 5999")),
                ("LISTEN 0 5 0.0.0.0:5999 0.0.0.0:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5999")),
                ("LISTEN 0 5 *:5984 *:*\nLISTEN 0 5 [::]:5950 [::]:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5950")),
                ("LISTEN 0 5 *:5911 *:*\nLISTEN 0 5 [::]:5999 [::]:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5911, 5999")),
                ("LISTEN 0 5 127.0.0.1:5999 0.0.0.0:*\nLISTEN 0 5 [::]:5999 [::]:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5999")),
                ("LISTEN 0 5 192.0.2.10:5911 0.0.0.0:*\nLISTEN 0 5 127.0.0.1:5999 0.0.0.0:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5911")),
                ("LISTEN 0 5 [::ffff:192.0.2.10]:5911 [::]:*\n",
                 (doctor.WARN, "VNC listens outside loopback and tailnet on 5911")),
            ):
                with self.subTest(ss_out=ss_out):
                    run.return_value = (0, ss_out, "")
                    self.assertEqual(doctor.screen_vnc(box), expected)

            # Both issues surface together when 5999 is exposed and has no password.
            password.unlink()
            run.return_value = (0, "LISTEN 0 5 0.0.0.0:5999 0.0.0.0:*\n", "")
            status, detail = doctor.screen_vnc(box)
            self.assertEqual(status, doctor.WARN)
            self.assertIn("outside loopback and tailnet on 5999", detail)
            self.assertIn("stick/desktop.sh", detail)


class OomTests(unittest.TestCase):
    def test_oomd_query_failure_warns_but_an_empty_journal_is_ok(self):
        with mock.patch.object(doctor, "run") as run:
            for rc in (None, 1):
                with self.subTest(rc=rc):
                    run.side_effect = [(1, "", ""), (rc, "", "unavailable")]
                    status, detail = doctor.jobs_oom(None)
                    self.assertEqual(status, doctor.WARN)
                    self.assertIn("systemd-oomd journal unavailable", detail)
            run.side_effect = [(1, "", ""), (0, "", "")]
            self.assertEqual(doctor.jobs_oom(None), (doctor.OK, "no OOM kills in 30 days"))

    def test_a_task_blocked_in_io_wait_is_reported(self):
        kernel = "INFO: task jbd2/dm-0-8:512 blocked in I/O wait for more than 122 seconds.\n"
        def run(cmd, **kwargs):
            if "_TRANSPORT=kernel" not in cmd:
                return 0, "", ""
            # journalctl ignores case only when the pattern has no capital letter.
            pattern = cmd[cmd.index("--grep") + 1]
            self.assertEqual(pattern, pattern.lower())
            return (0, kernel, "") if re.search(pattern, kernel, re.I) else (1, "", "")
        with mock.patch.object(doctor, "run", side_effect=run):
            status, detail = doctor.jobs_oom(None)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("jbd2/dm-0-8 blocked for over 122s", detail)


class WatchdogTests(unittest.TestCase):
    def test_a_watchdog_that_systemd_wants_but_does_not_have_is_not_ok(self):
        for device, result, expected in (("/dev/watchdog0", "success", "watchdog 30s"), ("", "success", "no hardware watchdog found"),
                                         ("", "exec-condition", "delete /var/lib/t3os/watchdog-try")):
            answers = {"RuntimeWatchdogUSec": "30s", "WatchdogDevice": device, "Result": result}
            with self.subTest(expected), mock.patch.object(doctor, "read", return_value="10\n"), \
                    mock.patch.object(doctor, "run", side_effect=lambda cmd: (0, answers[cmd[3]] + "\n", "")):
                status, detail = doctor.boot_watchdog(None)
                self.assertEqual(status, doctor.OK if device else doctor.WARN)
                self.assertIn(expected, detail)


class OrphanTests(unittest.TestCase):
    def test_a_failed_process_scan_is_not_a_clean_result(self):
        for rc, err in ((None, "timed out after 10s"), (1, "ps failed")):
            with self.subTest(err=err), mock.patch.object(doctor, "run", return_value=(rc, "", err)):
                self.assertEqual(doctor.jobs_orphans(None), (doctor.WARN, "cannot read the process list"))

    def test_a_service_of_its_own_is_not_an_orphan(self):
        units = {"11": "app.slice/run-u5.service", "12": "app.slice/t3code.service", "13": "session-4.scope"}
        rows = ["10 1 9-00:00:00 /usr/lib/systemd/systemd --user", *(f"{pid} 10 2-00:00:00 node vite" for pid in units)]

        def orphans(*pids):
            cgroups = {f"/proc/{pid}/cgroup": f"0::/user.slice/{units[pid]}\n" for pid in pids}
            text = "\n".join([rows[0], *(row for row in rows[1:] if row.split()[0] in pids)])
            with mock.patch.object(doctor, "run", return_value=(0, text, "")), \
                    mock.patch.object(doctor, "read", side_effect=lambda path: cgroups[path]):
                return doctor.jobs_orphans(None)
        self.assertEqual(orphans("11")[0], doctor.OK)
        self.assertEqual(orphans("11", "12", "13"), (doctor.WARN, "2 orphan dev servers, oldest 2 days"))

    def test_a_tmux_or_screen_session_with_a_dev_server_is_not_an_orphan(self):
        for args, status in (("tmux new-session -d -s web pnpm dev", doctor.OK),
                             ("/usr/bin/tmux -L work new -d python3 -m http.server", doctor.OK),
                             ("SCREEN -dmS web pnpm dev", doctor.OK),
                             ("node /srv/tmux vite", doctor.WARN)):
            with self.subTest(args=args), \
                    mock.patch.object(doctor, "run", return_value=(0, f"13 1 2-00:00:00 {args}\n", "")), \
                    mock.patch.object(doctor, "read", return_value="0::/user.slice/session-4.scope\n"):
                self.assertEqual(doctor.jobs_orphans(None)[0], status)

    def test_a_program_that_only_reads_a_vite_log_is_not_a_dev_server(self):
        for args, status in (("tail -f /tmp/build.log", doctor.OK), ("tail -f /tmp/vite.log", doctor.OK),
                             ("node vite", doctor.WARN), ("pnpm dev", doctor.WARN),
                             ("python3 -m http.server", doctor.WARN)):
            with self.subTest(args=args):
                row = f"13 1 2-00:00:00 {args}\n"
                with mock.patch.object(doctor, "run", return_value=(0, row, "")), \
                        mock.patch.object(doctor, "read", return_value="0::/user.slice/session-4.scope\n"):
                    self.assertEqual(doctor.jobs_orphans(None)[0], status)

    def test_the_folder_of_vite_plus_does_not_make_a_program_a_dev_server(self):
        home = "/home/tester/.local/share/vite-plus"
        node, pnpm = f"{home}/js_runtime/node/26.15.1/bin/node", f"{home}/package_manager/pnpm/12.31.0/pnpm/bin/pnpm.native"
        for args, status in ((f"{node} bot.js", doctor.OK), (f"{pnpm} start", doctor.OK),
                             (f"{node} bot.js /dev/ttyUSB0", doctor.OK), (f"{node} bot.js dev-tool", doctor.OK),
                             (f"tail -f {home}/logs/build.log dev", doctor.OK), (f"{pnpm} run dev:web", doctor.WARN),
                             (f"{pnpm} --filter web dev", doctor.WARN), (f"{pnpm} -r run dev", doctor.WARN),
                             (f"{node} /srv/app/node_modules/.bin/vite", doctor.WARN),
                             (f"{node} /srv/app/node_modules/vite-plus/dist/bin.js dev", doctor.WARN),
                             (f"{pnpm} dev", doctor.WARN),
                             (f"node {home}/package_manager/pnpm/10.20.0/pnpm/bin/pnpm.cjs dev", doctor.WARN),
                             (f"node {home}/package_manager/yarn/1.22.22/yarn/bin/yarn.js dev", doctor.WARN),
                             (f"{node} /srv/app/node_modules/astro/bin/astro.mjs dev --json", doctor.WARN)):
            with self.subTest(args=args), \
                    mock.patch.object(doctor, "run", return_value=(0, f"13 1 2-00:00:00 {args}\n", "")), \
                    mock.patch.object(doctor, "read", return_value="0::/user.slice/session-4.scope\n"):
                self.assertEqual(doctor.jobs_orphans(None)[0], status)


class GitPackTests(unittest.TestCase):
    def test_a_pack_renamed_during_the_scan_does_not_hide_other_packs(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "CODE_ROOTS", ("code",)):
            box = mock.Mock(home=Path(tmp))
            packs = box.home / "code/project/.git/objects/pack"
            packs.mkdir(parents=True)
            files = [packs / f"tmp_pack_{name}" for name in ("one", "gone", "two")]
            files[0].touch()
            files[2].touch()
            with mock.patch.object(Path, "glob", return_value=files):
                self.assertEqual(doctor.limits_git_tmp_packs(box), (doctor.OK, "2 leftover packs"))


class ShellTests(unittest.TestCase):
    def test_node_on_the_path_can_fail_to_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = object.__new__(doctor.Box)
            box.home, box.path, box.env = Path(tmp), tmp, {"PATH": tmp}
            node = box.home / "node"
            node.write_text("#!/bin/sh\necho 'no runtime selected'\nexit 1\n")
            node.chmod(0o755)
            self.assertEqual(doctor.shell_node(box), (doctor.FAIL, "node --version failed"))

            node.write_text("#!/bin/sh\necho v22.0.0\n")
            self.assertEqual(doctor.shell_node(box), (doctor.OK, "v22.0.0"))


class ScreenControlTests(unittest.TestCase):
    def test_t3os_needs_the_commands_the_desktop_server_runs(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "MANIFEST", Path(tmp, "AGENTS.md")):
            box = object.__new__(doctor.Box)
            box.linux, box.path = True, tmp
            for name in ("ydotool", "scrot"):
                Path(tmp, name).symlink_to(sys.executable)
            self.assertEqual(doctor.screen_control(box), (doctor.OK, ""))  # other Linux host

            doctor.MANIFEST.touch()
            self.assertEqual(doctor.screen_control(box), (doctor.WARN, "missing xdotool, import"))
            Path(tmp, "xdotool").symlink_to(sys.executable)
            self.assertEqual(doctor.screen_control(box), (doctor.WARN, "missing import"))
            Path(tmp, "import").symlink_to(sys.executable)
            self.assertEqual(doctor.screen_control(box), (doctor.OK, ""))
            Path(tmp, "xdotool").unlink()
            self.assertEqual(doctor.screen_control(box), (doctor.WARN, "missing xdotool"))


class DesktopMcpTests(unittest.TestCase):
    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")
    def test_codex_settings_are_checked_even_when_claude_works(self):
        script = "/usr/local/lib/t3os/desktop_mcp.py"
        settings = ('[mcp_servers.desktop]\ndefault_tools_approval_mode="approve"\n'
                    f'command = "/usr/bin/python3"\nargs = ["{script}"]\n')
        box = object.__new__(doctor.Box)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "mcp_tools") as probe:
            probe.return_value = (["screenshot"], "")
            box.home, box.env = Path(tmp), {}
            server = {"command": "/usr/bin/python3", "args": [script]}
            (box.home / ".claude.json").write_text(json.dumps({"mcpServers": {"desktop": server}}))
            (box.home / ".codex").mkdir()
            for text, status, detail, started in (
                (settings, doctor.OK, "Claude Code and Codex", 1),
                (settings.replace("/usr/bin/", ""), doctor.FAIL, "Codex must start", 1),
                (settings.replace("default_", "  default_").replace('["', '["-u", "'), doctor.OK, "Claude Code and Codex", 2),
                ("", doctor.FAIL, "not set up in Codex", 1),
                (settings.replace("default_", "# default_"), doctor.FAIL, "Codex asks", 1),
                (settings + "enabled = false\n", doctor.FAIL, "disabled in Codex", 1),
                (settings + "enabled = \n", doctor.FAIL, "Codex cannot read", 1),
                (settings + settings, doctor.FAIL, "Codex cannot read", 1),
                (settings.replace("[mcp", "  [mcp"), doctor.OK, "Claude Code and Codex", 1),
                (settings.replace('"approve"', "'approve'"), doctor.OK, "Claude Code and Codex", 1),
                (settings.replace("default_", "# default_") + '  [mcp_servers.other]\n  default_tools_approval_mode = "approve"\n',
                 doctor.FAIL, "Codex asks", 1),
                (settings.replace(f'["{script}"]', "[1]"), doctor.FAIL, "Codex must start", 1),
                (settings.replace(f'["{script}"]', f'"{script}"'), doctor.FAIL, "Codex must start", 1),
                (settings.replace("/usr/bin/", "/tmp/"), doctor.FAIL, "Codex must start", 1),
                (settings.replace(script, "/other.py"), doctor.FAIL, "Codex must start", 1),
                (settings.replace("python3", "touch"), doctor.FAIL, "Codex must start", 1),
            ):
                with self.subTest(text=text):
                    (box.home / ".codex/config.toml").write_text(text)
                    probe.reset_mock()
                    result = doctor.screen_desktop_mcp(box)
                    self.assertEqual(result[0], status)
                    self.assertIn(detail, result[1])
                    self.assertEqual(probe.call_count, started)

    def test_claude_settings_must_also_match_the_desktop_server_allowlist(self):
        script = "/usr/local/lib/t3os/desktop_mcp.py"
        box = object.__new__(doctor.Box)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "mcp_tools", return_value=(["screenshot"], "")) as probe:
            box.home, box.env = Path(tmp), {}
            (box.home / ".codex").mkdir()
            (box.home / ".codex/config.toml").write_text("")
            for payload, detail, started in (
                ({"mcpServers": {"desktop": {"command": "/usr/bin/python3", "args": ["-u", script]}}}, "not set up in Codex", 1),
                ({"mcpServers": {"desktop": {"command": "/usr/bin/touch", "args": ["/tmp/x"]}}}, "Claude Code must start", 0),
                ({"mcpServers": {"desktop": {"command": "/usr/bin/python3", "args": ["/other.py"]}}}, "Claude Code must start", 0),
                ({"mcpServers": {"desktop": {"command": "/usr/bin/python3", "args": [1]}}}, "Claude Code must start", 0),
                ({"mcpServers": {"desktop": {"command": "/usr/bin/python3", "args": script}}}, "Claude Code must start", 0),
                ({"mcpServers": {"desktop": {"command": "/usr/bin/python3 -u", "args": [script]}}}, "Claude Code must start", 0),
                ({"mcpServers": {"desktop": "broken"}}, "Claude Code must start", 0),
                ([], "not set up in Claude Code", 0),
            ):
                with self.subTest(payload=payload):
                    (box.home / ".claude.json").write_text(json.dumps(payload))
                    probe.reset_mock()
                    status, message = doctor.screen_desktop_mcp(box)
                    self.assertEqual(status, doctor.FAIL)
                    self.assertIn(detail, message)
                    self.assertEqual(probe.call_count, started)

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")
    def test_matching_unallowed_commands_in_claude_and_codex_are_both_rejected(self):
        box = object.__new__(doctor.Box)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "mcp_tools") as probe:
            box.home, box.env = Path(tmp), {}
            (box.home / ".claude.json").write_text(json.dumps(
                {"mcpServers": {"desktop": {"command": "/usr/bin/touch", "args": ["/tmp/x"]}}}))
            (box.home / ".codex").mkdir()
            (box.home / ".codex/config.toml").write_text(
                '[mcp_servers.desktop]\ndefault_tools_approval_mode = "approve"\n'
                'command = "/usr/bin/touch"\nargs = ["/tmp/x"]\n')
            status, message = doctor.screen_desktop_mcp(box)
            self.assertEqual(status, doctor.FAIL)
            self.assertIn("Claude Code must start", message)
            self.assertIn("Codex must start", message)
            self.assertEqual(probe.call_count, 0)

    def test_example_desktop_header_in_multiline_codex_instructions_is_ignored(self):
        script = "/usr/local/lib/t3os/desktop_mcp.py"
        real = ('[mcp_servers.desktop]\ndefault_tools_approval_mode = "approve"\n'
                f'command = "/usr/bin/python3"\nargs = ["{script}"]\n')
        box = object.__new__(doctor.Box)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "mcp_tools", return_value=(["screenshot"], "")):
            box.home, box.env = Path(tmp), {}
            server = {"command": "/usr/bin/python3", "args": [script]}
            (box.home / ".claude.json").write_text(json.dumps({"mcpServers": {"desktop": server}}))
            (box.home / ".codex").mkdir()
            for quote in ('"""', "'''"):
                example = f'developer_instructions = {quote}\n[mcp_servers.desktop]\ncommand = "echo"\n{quote}\n'
                with self.subTest(quote=quote, has_real=False):
                    (box.home / ".codex/config.toml").write_text(example)
                    self.assertEqual(doctor.screen_desktop_mcp(box), (doctor.FAIL, "not set up in Codex"))
                with self.subTest(quote=quote, has_real=True):
                    (box.home / ".codex/config.toml").write_text(example + "\n" + real)
                    self.assertEqual(doctor.screen_desktop_mcp(box), (doctor.OK, "Claude Code and Codex"))


class ParserTests(unittest.TestCase):
    def test_parse_etime(self):
        self.assertEqual(doctor.parse_etime("05:09"), 309)
        self.assertEqual(doctor.parse_etime("02:05:09"), 7509)
        self.assertEqual(doctor.parse_etime("21-02:05:09"), 21 * 86400 + 7509)

    def test_pmset_values_reads_the_leading_number(self):
        text = " sleep                1 (sleep prevented by Amphetamine, powerd)\n SleepDisabled\t\t1\n womp 0\n"
        self.assertEqual(doctor.pmset_values(text), {"sleep": 1, "SleepDisabled": 1, "womp": 0})

    def test_sleep_needs_a_state_for_each_target(self):
        box = object.__new__(doctor.Box)
        box.linux = True
        # is-enabled exits nonzero even when every target is masked.
        for rc, states, status in ((None, "", doctor.WARN), (1, "masked\n" * 3, doctor.WARN),
                                   (1, "masked\n" * 4, doctor.OK), (0, "masked\n" * 3 + "static\n", doctor.WARN)):
            with self.subTest(states=states), mock.patch.object(doctor, "run", return_value=(rc, states, "")):
                self.assertEqual(doctor.boot_sleep(box)[0], status)

    def test_toml_top_ignores_keys_inside_sections(self):
        text = 'model = "x"\nsandbox_mode = "danger-full-access"\n[profiles.safe]\napproval_policy = "never"\n'
        self.assertEqual(doctor.toml_top(text, "sandbox_mode"), "danger-full-access")
        self.assertIsNone(doctor.toml_top(text, "approval_policy"))

    def test_toml_top_reads_single_quoted_codex_settings(self):
        text = "sandbox_mode = 'danger-full-access'\napproval_policy = 'never' # no prompts\n"
        self.assertEqual(doctor.toml_top(text, "sandbox_mode"), "danger-full-access")
        self.assertEqual(doctor.toml_top(text, "approval_policy"), "never")
        self.assertIsNone(doctor.toml_top("approval_policy = 'never\"", "approval_policy"))

    def test_toml_top_ignores_examples_in_multiline_strings(self):
        for quotes in ("'''", '"""'):
            with self.subTest(quotes=quotes):
                text = (f"# Example using {quotes}\n"
                        f"developer_instructions = {quotes}\n"
                        'An escaped quote: \\"""\n'
                        "approval_policy = 'never'\n[example]\n"
                        f"{quotes}\nsandbox_mode = 'workspace-write'\n")
                self.assertIsNone(doctor.toml_top(text, "approval_policy"))
                self.assertEqual(doctor.toml_top(text, "sandbox_mode"), "workspace-write")

    def test_snapper_subvolumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "root").write_text('SUBVOLUME="/"\nFSTYPE="btrfs"\n')
            Path(tmp, "home").write_text('SUBVOLUME="/home"\n')
            self.assertEqual(doctor.snapper_subvolumes(Path(tmp)), ["/home", "/"])

    def test_parse_vdo_pools_skips_pools_without_a_value(self):
        out = "  workpool  41.27\n  other\n"
        self.assertEqual(doctor.parse_vdo_pools(out), {"workpool": 41.27})

    def test_open_ports_reads_lists_and_skips_an_empty_set(self):
        tcp = "\tset public_tcp {\n\t\ttype inet_service\n\t\telements = { 22, 80,\n\t\t\t     3000-3010 }\n\t}\n"
        udp = "\tset public_udp {\n\t\ttype inet_service\n\t}\n"
        private = "\tset private4 {\n\t\telements = { 198.51.100.0/24 }\n\t}\n"
        self.assertEqual(doctor.open_ports(tcp + udp + private), "TCP 22, 80, 3000-3010")

    def test_parse_dimm_bytes_skips_empty_slots_and_module_limits(self):
        text = "\tSize: 64 GB\n\tSize: No Module Installed\n\tSize: 512 MB\n\tVolatile Size: 64 GB\n"
        self.assertEqual(doctor.parse_dimm_bytes(text), 64 * 2**30 + 512 * 2**20)

    def test_swap_target_is_what_storage_sh_makes(self):
        gb = 2**30
        for group, ram, size in ((61, 8, 7), (126, 8, 15), (500, 16, 32), (500, 64, 62), (1800, 64, 64)):
            self.assertEqual(doctor.swap_target(ram * gb, group * gb + 5) // gb, size)
        self.assertEqual(doctor.swap_target(64 * gb, None), 64 * gb)

    def test_connect_reports_the_last_transition(self):
        up = "T3 Connect is reachable from other devices. Tunnel connected\n"
        down = "✕ T3 Connect is NOT reachable from other devices\n  cause: dns_failed\n"
        status, detail = doctor.connect_log_status(up + down)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("DNS", detail)
        self.assertEqual(doctor.connect_log_status(down + up)[0], doctor.OK)

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")
    def test_codex_needs_the_current_manifest_or_a_user_link(self):
        box = object.__new__(doctor.Box)
        box.home = Path("/home/tester")
        notes = 'See "agent notes" 🙂 é \x7f\n'
        setting = "developer_instructions = " + json.dumps(notes, ensure_ascii=False).replace("\x7f", "\\u007f")
        files = {doctor.MANIFEST: notes, doctor.CLAUDE_MANAGED / "CLAUDE.md": notes}
        with mock.patch.object(doctor, "read", side_effect=lambda path: files.get(path, "")):
            for config in ("# " + setting, 'developer_instructions = ""', 'developer_instructions = "old"',
                           "[features]\n" + setting, 'developer_instructions = "unfinished'):
                with self.subTest(config=config):
                    files[doctor.CODEX_MANAGED] = config
                    self.assertEqual(doctor.manifest_linked(box), (doctor.WARN, "the manifest is not loaded in Codex"))
            files[doctor.CODEX_MANAGED] = "# Managed\n" + setting + "\n[features]\nshell_snapshot = false\n"
            self.assertEqual(doctor.manifest_linked(box)[0], doctor.OK)
            files[doctor.CODEX_MANAGED] = ""
            files[box.home / ".codex/AGENTS.md"] = str(doctor.MANIFEST)
            self.assertEqual(doctor.manifest_linked(box)[0], doctor.OK)

    def test_version_points_to_the_newest_release(self):
        def status(*lines, newest="version=0.0.10\nstage=alpha\ncommit=" + "b" * 40):
            return doctor.version_status("\n".join(map(json.dumps, lines)), newest)

        old = {"version": "0.0.9", "commit": "a" * 40, "modified": False}
        new = {"version": "0.0.10", "commit": "b" * 40, "modified": False}
        self.assertEqual(status(new)[0], doctor.OK)
        self.assertEqual(status(old)[0], doctor.WARN)
        self.assertEqual(status({"version": None, "commit": None})[0], doctor.WARN)
        self.assertEqual(status()[0], doctor.WARN)
        self.assertEqual(status(old, newest="")[0], doctor.SKIP)
        result, detail = status(old, new)
        self.assertEqual(result, doctor.OK)
        self.assertIn("installed as 0.0.9 (aaaaaaa)", detail)
        self.assertIn("not a released build", status({**new, "modified": True})[1])
        for withdrawn in ({**new, "version": "0.0.11", "commit": "c" * 40}, {**new, "version": "0.1.0", "modified": True}):
            result, detail = status(withdrawn)
            self.assertEqual(result, doctor.WARN)
            self.assertIn("withdrawn or never released", detail)

    def test_shared_results_have_no_private_names(self):
        host = {"name": "octocat@attic-pc", "hostname": "attic-pc", "user": "octocat", "os": "Linux 7.3.0-15-generic",
                "checks": {name: {"status": "FAIL", "detail": detail} for name, detail in {
                    "boot.tailscale": "attic-pc.your-tailnet.ts.net",
                    "boot.kernel": "7.3.0-15-generic",
                    "sandbox.kvm": "no access: sudo usermod -aG kvm octocat, then reboot",
                    "limits.disk": "not mounted: /home/octocat/.t3/userdata, /home/octocat/.t3/runtime",
                    "screen.browser": "error in '/home/octocat/.cache/x' from 192.0.2.20 or 2001:db8:0:1::3",
                }.items()}}
        shared = doctor.mask(host, 1)
        for private in ("octocat", "attic", "your-tailnet", "192.0.2", "2001"):
            self.assertNotIn(private, str(shared))
        self.assertEqual(shared["checks"]["boot.kernel"]["detail"], "7.3.0-15-generic")
        error = doctor.mask({"name": "octocat@attic-pc", "error": "octocat@attic-pc: Permission denied (publickey).",
                             "checks": {}}, 2)["error"]
        self.assertEqual(error, "USER@box2: Permission denied (publickey).")

    def test_the_host_name_behind_an_ssh_alias_is_not_shared(self):
        for error, expected in (
                ("ssh: Could not resolve hostname attic-pc.smithfamily.example: Name or service not known",
                 "ssh: Could not resolve hostname box1: Name or service not known"),
                ("ssh: connect to host attic-pc.local port 22: Connection refused",
                 "ssh: connect to host box1 port 22: Connection refused"),
                ("ssh: connect to host 192.0.2.20 port 22: Connection timed out",
                 "ssh: connect to host box1 port 22: Connection timed out"),
                ("ssh: Could not resolve hostname host-192.0.2.20.smithfamily.example: Name or service not known",
                 "ssh: Could not resolve hostname box1: Name or service not known"),
                ("ssh: Could not resolve hostname name: Name or service not known",
                 "ssh: Could not resolve hostname box1: Name or service not known"),
                ("no answer after 75s", "no answer after 75s")):
            self.assertEqual(doctor.mask({"name": "agents", "error": error, "checks": {}}, 1)["error"], expected)

    def test_no_part_of_a_dotted_host_name_is_left(self):
        # The order of a set changes with the hash seed, so one run can pass by luck.
        code = """if True:
            import importlib.machinery, importlib.util, sys
            loader = importlib.machinery.SourceFileLoader("doctor", sys.argv[1])
            doctor = importlib.util.module_from_spec(importlib.util.spec_from_loader("doctor", loader))
            loader.exec_module(doctor)
            text = "attic-pc.smithfamily.example attic-pc Attic-PC.local: on attic-pc. Next, attic-pc-2 and Attic Net 5G"
            for names in ({"attic-pc.smithfamily.example", "attic-pc"}, {"attic-pc"}):
                print(doctor.masker("box", names, "octocat", ["Attic Net", "Attic Net 5G"])(text))
        """
        for seed in range(8):
            out = subprocess.run([sys.executable, "-B", "-c", code, str(_path)], env={**os.environ, "PYTHONHASHSEED": str(seed)},
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual(out.splitlines(), ["box box box: on box. Next, attic-pc-2 and [redacted]"] * 2, seed)

    def test_mask_hides_private_keys_also_when_cut_off(self):
        clean = doctor.masker("box", {"attic"}, "octocat")
        mark = "-" * 5
        for kind in ("PRIVATE KEY", "OPENSSH PRIVATE KEY", "PGP PRIVATE KEY BLOCK"):
            begin, end = f"{mark}BEGIN {kind}{mark}", f"{mark}END {kind}{mark}"
            lines = [begin, "Comment: my backup", "", "MIIEpAIBAAKCAQEA/1234/5678", "Abcdefghijkl", "AQI", "=abcd", end]
            for prefix in ("", "    ", "web-1  | ", "Dec 27 12:00:01 attic sshd[123]: "):
                for newline in ("\n", "\r\n", "\\n", "\\r\\n"):
                    with self.subTest(kind=kind, prefix=prefix, newline=newline):
                        key = newline.join(prefix + line for line in lines)
                        self.assertEqual(clean(f"before {key} between {key} after"),
                                         f"before {clean(prefix)}[redacted] between {clean(prefix)}[redacted] after")
                        start, stop = key.index(begin) + len(begin), key.index(end)
                        for cut in range(start, stop):
                            self.assertEqual(clean("before " + key[:cut]), f"before {clean(prefix)}[redacted]")
                            self.assertEqual(clean(key[cut:] + " after"), "[redacted] after")

        cut = f"{mark}BEGIN PRIVATE KEY{mark}\nMIIE/1234\n"
        self.assertEqual(clean(f"{cut}{cut}{mark}END PRIVATE KEY{mark}\nok"), "[redacted][redacted]\nok")
        public = (f"{mark}BEGIN PUBLIC KEY{mark}\nMIIBIjAN/1234\n{mark}END PUBLIC KEY{mark}\n"
                  f"{mark}BEGIN CERTIFICATE{mark}\nMIID/5678\n{mark}END CERTIFICATE{mark}")
        self.assertEqual(clean(public), public)

    def test_t3_home_follows_the_service(self):
        home = Path("/home/octocat")
        self.assertEqual(doctor.t3_home(["PATH=/bin", "T3CODE_HOME=/srv/t3"], home), Path("/srv/t3"))
        self.assertEqual(doctor.t3_home(["PATH=/bin", "T3CODE_HOME="], home), home / ".t3")

    def test_another_t3_folder_keeps_its_name_private(self):
        box = object.__new__(doctor.Box)
        box.home = Path("/home/octocat")
        for t3, shown in (("/srv/acme", "$T3CODE_HOME"), ("/home/octocat/acme", "$T3CODE_HOME"), ("/home/octocat/.t3", "~/.t3")):
            box.t3 = Path(t3)
            self.assertEqual(box.label(box.t3 / "worktrees"), f"{shown}/worktrees")

    def test_worst_ignores_skips(self):
        self.assertEqual(doctor.worst([doctor.SKIP, doctor.OK, doctor.WARN]), doctor.WARN)
        self.assertEqual(doctor.worst([doctor.SKIP]), doctor.SKIP)
        self.assertEqual(doctor.worst([]), doctor.SKIP)

    def test_every_check_belongs_to_a_known_group(self):
        groups = {group for group, _, _ in doctor.CHECKS}
        self.assertEqual(groups, set(doctor.GROUPS))


class GitTmpPacksTests(unittest.TestCase):
    def _box(self, home: Path):
        box = object.__new__(doctor.Box)
        box.home = home
        return box

    def _add_pack(self, repo: Path, name: str, size: int) -> None:
        pack_dir = repo / ".git/objects/pack"
        pack_dir.mkdir(parents=True, exist_ok=True)
        with open(pack_dir / name, "wb") as f:
            f.truncate(size)

    def test_repo_working_tree_is_deferred_and_does_not_starve_sibling_repos(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            huge = home / "code/aaa-huge-repo"
            (huge / ".git/objects/pack").mkdir(parents=True)
            for i in range(250):
                (huge / f"sub_{i:03d}").mkdir()
            # Depth-3 repo sits behind huge's depth-2 subdirs in both DFS and unpruned BFS.
            self._add_pack(home / "code/zzz-org/team/broken-repo", "tmp_pack_leftover", 2 * 10**9)

            ticks = iter([i * 0.05 for i in range(10_000)])
            tick = lambda: next(ticks)
            with mock.patch.object(doctor.time, "time", side_effect=tick), \
                    mock.patch.object(doctor.time, "monotonic", side_effect=tick):
                status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual(status, doctor.WARN)
        self.assertIn("1 leftover git tmp_pack files", detail)

    def test_finds_packs_up_to_depth_4_and_skips_hidden_node_modules_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # Depths 0, 1, and 4 are scanned; depth 5, hidden dirs, and node_modules are skipped.
            self._add_pack(home / "code", "tmp_pack_root", 100)
            self._add_pack(home / "code/one", "tmp_pack_d1", 200)
            self._add_pack(home / "code/a/b/c/d4", "tmp_pack_d4", 300)
            self._add_pack(home / "code/a/b/c/d/d5", "tmp_pack_d5", 2 * 10**9)
            self._add_pack(home / "code/.hidden/repo", "tmp_pack_hid", 2 * 10**9)
            self._add_pack(home / "code/node_modules/pkg", "tmp_pack_nm", 2 * 10**9)
            # On case-sensitive filesystems, symlink Code -> code to model APFS ~/code == ~/Code.
            if not (home / "Code").exists():
                (home / "Code").symlink_to(home / "code")
            status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual((status, detail), (doctor.OK, "3 leftover packs"))

    def test_deadline_stops_scanning_later_code_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self._add_pack(home / "code", "tmp_pack_early", 100)
            (home / "code/repo").mkdir(parents=True)
            self._add_pack(home / "src", "tmp_pack_late", 2 * 10**9)
            # Deadline expires while scanning code/; src/ must not be entered.
            ticks = iter([0.0, 0.1, 0.2, 11.0, 12.0, 13.0])
            tick = lambda: next(ticks)
            with mock.patch.object(doctor.time, "time", side_effect=tick), \
                    mock.patch.object(doctor.time, "monotonic", side_effect=tick):
                status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual((status, detail), (doctor.OK, "1 leftover packs"))

    def test_a_last_level_folder_without_a_repository_is_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self._add_pack(home / "code/a/b/c/repo", "tmp_pack_x", 100)
            plain = home / "code/a/b/c/plain"
            plain.mkdir()
            scandir, read = os.scandir, []
            with mock.patch.object(doctor.os, "scandir", side_effect=lambda path: read.append(str(path)) or scandir(path)):
                status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual((status, detail), (doctor.OK, "1 leftover packs"))
        self.assertIn(str(plain.parent), read)
        self.assertNotIn(str(plain), read)

    def test_nested_repo_inside_a_repo_is_still_found_when_time_allows(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "code/parent/.git/objects/pack").mkdir(parents=True)
            self._add_pack(home / "code/parent/child", "tmp_pack_nested", 55 * 10**9)
            (home / "code/parent/link").symlink_to("child")  # the same repo, not a second one
            status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("1 leftover git tmp_pack files", detail)

    def test_large_leftover_packs_trigger_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self._add_pack(home / "code/huge", "tmp_pack_giant", 55 * 10**9)
            status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("1 leftover git tmp_pack files", detail)

    def test_a_shortcut_to_a_repo_does_not_count_the_same_pack_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            repo = home / "code/project"
            self._add_pack(repo, "tmp_pack_shared", 26 * 10**9)
            (home / "src").symlink_to(repo, target_is_directory=True)
            status, detail = doctor.limits_git_tmp_packs(self._box(home))
        self.assertEqual((status, detail), (doctor.WARN, "1 leftover git tmp_pack files, 26 GB"))


if __name__ == "__main__":
    unittest.main()
