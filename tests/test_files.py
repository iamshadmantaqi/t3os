"""Syntax checks for the files that only a real install would load.
Run: python3 -m unittest discover tests"""

import json
import os
import pwd
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"
ROOT = STICK / "root"

try:
    import yaml
except ImportError:
    yaml = None


class FileTests(unittest.TestCase):
    def test_json_and_xml_parse(self):
        json.loads((ROOT / "etc/claude-code/managed-settings.json").read_text())
        ET.parse(ROOT / "etc/xdg/t3os/openbox-menu.xml")

    @unittest.skipUnless(yaml, "needs PyYAML")
    def test_yaml_parses_and_every_placeholder_is_filled_in(self):
        text = (STICK / "autoinstall.yaml").read_text()
        filled = set(re.findall(r'"(@[A-Z_]+@)"', (STICK / "build.sh").read_text()))
        filled |= set(re.findall(r"@[A-Z_]+@", (STICK / "early.sh").read_text()))
        self.assertLessEqual(set(re.findall(r"@[A-Z_]+@", text)), filled)
        config = yaml.safe_load(re.sub(r"@[A-Z_]+@", "x", text))
        self.assertEqual(config["version"], 1)
        yaml.safe_load((ROOT / "etc/cloud/cloud.cfg.d/99-t3os.cfg").read_text())

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_accepts_the_units(self):
        for scope in ("system", "user"):
            with self.subTest(scope=scope), tempfile.TemporaryDirectory() as tmp:
                # /bin/true stands in for programs that only a box has.
                for unit in (ROOT / "etc/systemd" / scope).glob("*.*"):
                    if unit.is_file():
                        Path(tmp, unit.name).write_text(re.sub(
                            r"^(Exec\w+=-?)/usr/(local/s?bin|local/lib/t3os|s?bin)/\S+", r"\1/bin/true", unit.read_text(), flags=re.M))
                units = sorted(map(str, Path(tmp).iterdir()))
                result = subprocess.run(["systemd-analyze", f"--{scope}", "verify", "--man=no", *units],
                                        capture_output=True, text=True)
                ours = [line for line in result.stderr.splitlines() if tmp in line or
                        any(line.startswith(Path(u).name + ":") for u in units)]
                self.assertEqual(ours, [])

    def test_only_a_vm_turns_off_with_the_power_key(self):
        """A host stops a VM with this key (#96). On a PC, a short press must do nothing."""
        name, folder = "t3os-vm-power-key.service", "/run/systemd/logind.conf.d"
        unit = (ROOT / "etc/systemd/system" / name).read_text()
        self.assertRegex(unit, r"(?m)^ConditionVirtualization=vm$")
        self.assertRegex(unit, r"(?m)^Before=systemd-logind\.service$")
        self.assertRegex((STICK / "late.sh").read_text(), rf"systemctl enable (?:[^\n]*\\\n)*[^\n]*{re.escape(name)}")
        [script] = re.findall(r"^ExecStart=/bin/sh -c '(.*)'$", unit, flags=re.M)
        self.assertIn(folder, script)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["sh", "-c", script.replace(folder, f"{tmp}/run")], check=True)
            [vm] = Path(tmp, "run").iterdir()
            self.assertEqual(vm.read_text(), "[Login]\nHandlePowerKey=poweroff\n")
        [base] = (ROOT / "etc/systemd/logind.conf.d").iterdir()
        [condition] = re.findall(r"^ExecCondition=/bin/sh -c '(.*)'$", unit, flags=re.M)
        for more, runs in (("", True), ("HandlePowerKey=reboot\n", False), (" HandlePowerKey\t= reboot\n", False),
                           ("#HandlePowerKey=reboot\n", True)):
            shell = condition.replace("systemd-analyze cat-config systemd/logind.conf", "cat")
            done = subprocess.run(["sh", "-c", shell], input=base.read_text() + more, text=True)
            self.assertEqual(done.returncode == 0, runs, more)  # a changed value stays
        self.assertLess(base.name, vm.name)  # logind sorts by name, in /etc and /run together. The last one wins.

    def test_the_login_screen_leaves_the_file_of_ubuntu_alone(self):
        """/etc/issue is a config file of base-files. When we change it, its next version stops apt with a question."""
        ours = [path for path in [STICK / "late.sh", *ROOT.rglob("*")] if path.is_file() and
                re.search(r"[>|] */etc/issue(?!\.d/)|sed -i.* /etc/issue(?!\.d/)", path.read_text(errors="ignore"))]
        self.assertEqual(ours, [])

    def test_the_screen_services_run_only_in_the_account_of_t3os(self):
        me = pwd.getpwuid(os.getuid()).pw_name
        other = next(user.pw_name for user in pwd.getpwall() if user.pw_name != me)
        for unit in ("display", "wm", "panel", "spaced"):
            text = (ROOT / f"etc/systemd/user/t3os-{unit}.service").read_text()
            [script] = re.findall(r"^ExecCondition=/bin/sh -c '(.*)'$", text, re.M)
            for owner, runs in ((f"T3OS_USER={me}\n", True), (f"T3OS_USER={other}\n", False),
                                ("T3OS_USER=no-such-user\n", True), (None, True)):  # a renamed account, an old server
                with self.subTest(unit=unit, owner=owner), tempfile.TemporaryDirectory() as tmp:
                    if owner:
                        Path(tmp, "settings").write_text(owner)
                    command = script.replace("$$", "$").replace("%u", me).replace("/etc/t3os", tmp)
                    done = subprocess.run(["sh", "-c", command], capture_output=True)
                    self.assertEqual(done.returncode == 0, runs)

    def test_programs_are_executable_in_git(self):
        """late.sh sets the modes at the install, but an update takes them from Git (UPDATING.md)."""
        for folder in ("usr/local/bin", "usr/local/sbin", "etc/networkd-dispatcher/routable.d", "etc/update-motd.d"):
            for path in (ROOT / folder).iterdir():
                self.assertTrue(path.stat().st_mode & 0o100, path)

    @unittest.skipUnless(shutil.which("systemd-tmpfiles"), "needs systemd")
    def test_the_folder_of_the_screens_goes_only_at_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "tmp/t3os-spaces")
            Path(folder, "by-key").mkdir(parents=True)
            for boot, stays in (([], True), (["--boot"], False)):
                subprocess.run(["systemd-tmpfiles", f"--root={tmp}", "--create", "--remove", *boot,
                                ROOT / "etc/tmpfiles.d/t3os-spaces.conf"], check=True)
                self.assertEqual(folder.exists(), stays)

    @unittest.skipUnless(shutil.which("systemd-tmpfiles"), "needs systemd")
    def test_ssh_from_ghostty_and_kitty_finds_the_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["systemd-tmpfiles", f"--root={tmp}", "--create", ROOT / "etc/tmpfiles.d/t3os-terminals.conf"], check=True)
            links = {path.name: str(path.readlink()) for path in Path(tmp, "usr/share/terminfo/x").iterdir()}
        self.assertEqual(links, {"xterm-ghostty": "/usr/share/terminfo/g/ghostty", "xterm-kitty": "/usr/share/terminfo/k/kitty"})

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_a_job_in_tmux_does_not_get_the_agent_that_started_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            person = {"PATH": os.environ["PATH"], "HOME": tmp, "TMUX_TMPDIR": tmp, "SHELL": "/bin/sh"}
            agent = dict.fromkeys(("T3OS_AGENT", "T3OS_SCREEN", "T3OS_DISPLAY",
                                   "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"), "/dev/null")
            agent["BASH_ENV"] = "/usr/local/lib/t3os/agent-shell.sh"
            tmux = ["tmux", "-f", str(ROOT / "etc/tmux.conf")]
            # The last one has a server of its own, and a BASH_ENV that is not from t3os.
            try:
                for name, server, env, kept in (("agent", "shared", person | agent, {"T3OS_SCREEN"}),
                                                ("person", "shared", person, set()),
                                                ("own", "own", person | {"BASH_ENV": "/dev/null"}, {"BASH_ENV"})):
                    call = [*tmux, "-L", server]
                    subprocess.run([*call, "new-session", "-d", "-s", name, f"env >'{tmp}/{name}'; tmux wait-for -S {name}; sleep 60"],
                                   env=env, check=True, timeout=10)
                    subprocess.run([*call, "wait-for", name], env=person, check=True, timeout=10)
                    found = {line.split("=", 1)[0] for line in Path(tmp, name).read_text().splitlines()}
                    self.assertIn("HOME", found)
                    self.assertEqual(found & set(agent), kept)
            finally:
                for server in ("shared", "own"):
                    subprocess.run([*tmux, "-L", server, "kill-server"], env=person, capture_output=True)

    def test_background_job_command_keeps_shell_variables(self):
        # Without the option, systemd empties ${VAR} before the shell of the job sees it.
        commands = re.findall(r"`(systemd-run [^`]*)`", (ROOT / "etc/t3os/AGENTS.md").read_text())
        self.assertTrue(commands)
        for command in commands:
            self.assertIn("--expand-environment=no", command.split())

    @unittest.skipUnless(shutil.which("apt-get"), "needs apt")
    def test_apt_get_waits_for_another_agent_to_finish_installing(self):
        import fcntl
        import os
        import select
        import time

        with tempfile.TemporaryDirectory() as tmp:
            # A private package database with one installed package. Nothing to download or install.
            for folder in ("var/lib/dpkg/updates", "var/lib/apt/lists/partial", "var/cache/apt/archives/partial"):
                Path(tmp, folder).mkdir(parents=True)
            dpkg = Path(tmp, "var/lib/dpkg")
            (dpkg / "status").write_text("Package: t3os-test\nStatus: install ok installed\n"
                                         "Architecture: all\nVersion: 1\n\n")
            conf = Path(tmp, "apt.conf")
            conf.write_text(f'Dir "{tmp}";\nDir::Etc::parts "{ROOT}/etc/apt/apt.conf.d";\n'
                            f'Dir::State::status "{dpkg}/status";\nDir::Bin::dpkg "/bin/false";\n')
            with (dpkg / "lock-frontend").open("w") as lock:
                fcntl.lockf(lock, fcntl.LOCK_EX)
                proc = subprocess.Popen(
                    ["apt-get", "install", "-y", "t3os-test"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "APT_CONFIG": str(conf)})
                self.addCleanup(proc.communicate)
                self.addCleanup(proc.kill)
                # apt-get prints the lock path on stdout while waiting, without a newline.
                deadline = time.monotonic() + 5
                progress = b""
                while os.fsencode(lock.name) not in progress:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                        self.fail("apt-get did not report waiting for the lock within 5 seconds")
                    chunk = proc.stdout.read1(4096)
                    self.assertTrue(chunk, "apt-get exited without reporting a lock wait")
                    progress += chunk
                self.assertIn(b"Waiting for cache lock:", progress)
            _, error = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, error)

    def test_every_link_to_this_repo_is_the_right_one(self):
        """With a wrong address, `t3os` and the doctor never see a new release."""
        repo, owners = STICK.parent, {}
        for path in repo.rglob("*"):
            name = path.relative_to(repo)
            if path.is_file() and not {".git", ".cache", "__pycache__"} & set(name.parts):
                found = re.findall(r"github(?:usercontent)?\.com[/:](?:repos/)?([\w-]+)/t3os\b", path.read_text(errors="ignore"))
                if found:
                    owners[str(name)] = set(found)
        self.assertEqual({name: who for name, who in owners.items() if who != {"pingdotgg"}}, {})
        for name in ("README.md", "bin/t3os-doctor", "stick/root/usr/local/bin/t3os"):
            self.assertIn(name, owners)

    def test_every_release_says_what_an_installed_box_needs(self):
        """An agent updates a box from these notes (UPDATING.md)."""
        text = (STICK.parent / "CHANGELOG.md").read_text()
        releases = re.split(r"^## (?=v\d)", text, flags=re.M)[1:]
        self.assertTrue(releases)
        for release in releases:
            version = release.split()[0]
            part = re.search(r"^### On a box you already have\n+(.*?)(?=^#|\Z)", release, flags=re.M | re.S)
            self.assertTrue(part, version)
            if part[1].strip() == "Nothing.":
                continue
            items = re.split(r"^\*\*(?=[a-z0-9-]+: )", part[1], flags=re.M)
            self.assertEqual(items[0].strip(), "", version)
            for item in items[1:]:
                for field in ("Why", "Do", "Restarts", "Check"):
                    self.assertRegex(item, rf"(?m)^- {field}: \S", f"{version} {item.splitlines()[0]}")


if __name__ == "__main__":
    unittest.main()
