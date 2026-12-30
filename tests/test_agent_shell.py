"""Exercise both agent startup paths with a fake space and an X socket."""
import json
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "stick/root"
HOOK = "/usr/local/lib/t3os/agent-shell.sh"


class AgentShellTests(unittest.TestCase):
    def test_shell_follows_screen_without_replacing_user_environment(self):
        settings = json.loads((ROOT / "etc/claude-code/managed-settings.json").read_text())
        self.assertNotIn("CLAUDE_ENV_FILE", settings["env"])
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as x:
            base = Path(tmp)
            hook = base / "agent-shell.sh"
            hook.write_text((ROOT / HOOK[1:]).read_text().replace("/tmp/", tmp + "/"))
            mapping = base / "t3os-spaces/by-key/session"
            mapping.parent.mkdir(parents=True)
            sock = base / ".X11-unix/X101"
            sock.parent.mkdir()
            x.bind(str(sock))

            # Claude runs SessionStart with a per-hook file. Test the file alone,
            # without BASH_ENV, alongside a user's own env file.
            session = base / "session-env/session/sessionstart-hook-0.sh"
            session.parent.mkdir(parents=True)
            command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            subprocess.run(["sh", "-c", command.replace(HOOK, str(hook))],
                           env={"CLAUDE_ENV_FILE": str(session)}, check=True)
            user_env = base / "env.sh"
            user_env.write_text("export PNPM_HOME=mine\n")

            def display(**env):
                # Codex gives its shells /dev/null. Bash skips BASH_ENV on a socket.
                return subprocess.check_output(
                    ["bash", "-eu", "-c", """
                    if [[ -n ${CLAUDE_CODE_SESSION_ID:-} ]]; then
                        . "$CLAUDE_ENV_FILE"
                        . "$SESSION"
                        test "$PNPM_HOME" = mine
                    fi
                    echo "${DISPLAY-unset}"
                    """], text=True, stdin=subprocess.DEVNULL, env={"DISPLAY": ":99", **env}).strip()

            claude = dict(CLAUDE_CODE_SESSION_ID="session", CLAUDE_ENV_FILE=str(user_env), SESSION=str(session))
            codex = dict(CODEX_THREAD_ID="session", BASH_ENV=str(hook))
            for env in (claude, codex):
                self.assertEqual(display(**env), "unset")
                mapping.write_text(":101\n")
                self.assertEqual(display(**env), ":101")
                self.assertEqual(display(DISPLAY=":380", **env), ":380")
                mapping.write_text(":102\n")  # no X socket
                self.assertEqual(display(**env), "unset")
                mapping.unlink()
            self.assertEqual(display(BASH_ENV=str(hook)), ":99")

            # One agent starts the other. Each one gets its own screen, or none before it has one.
            (mapping.parent / "outer").write_text(":101\n")
            sock.with_name("X102").touch()
            for inner in (dict(T3OS_AGENT="codex", CODEX_THREAD_ID="inner", CLAUDE_CODE_SESSION_ID="outer"),
                          dict(T3OS_AGENT="claude", CLAUDE_CODE_SESSION_ID="inner", CODEX_THREAD_ID="outer"),
                          dict(T3OS_AGENT="claude", CLAUDE_CODE_SESSION_ID="inner")):  # Claude in Claude
                env = dict(claude, BASH_ENV=str(hook), T3OS_SCREEN="outer :101", **inner) | inner
                with self.subTest(inner=inner), socket.socket(socket.AF_UNIX) as own:
                    self.assertEqual(display(**env | {"DISPLAY": ":101"}), "unset")
                    self.assertEqual(display(**env | {"DISPLAY": ":380"}), ":380")  # such as xvfb-run
                    sock.with_name("X102").unlink()
                    own.bind(str(sock.with_name("X102")))
                    (mapping.parent / "inner").write_text(":102\n")
                    self.assertEqual(display(**env | {"DISPLAY": ":101"}), ":102")
                    (mapping.parent / "inner").unlink()

            # Every account can write to /tmp. Another one can link the name to a folder
            # of this user, but cannot make a folder that this user owns.
            mapping.write_text(":101\n")
            self.assertEqual(display(**codex), ":101")
            (base / "t3os-spaces").rename(base / "real")
            (base / "t3os-spaces").symlink_to(base / "real")
            self.assertEqual(display(**codex), "unset")

    def test_env_u_display_stays_unset_in_child_bash_scripts(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as x1, socket.socket(socket.AF_UNIX) as x2:
            base = Path(tmp)
            hook = base / "agent-shell.sh"
            hook.write_text((ROOT / HOOK[1:]).read_text().replace("/tmp/", tmp + "/"))
            by_key = base / "t3os-spaces/by-key"
            by_key.mkdir(parents=True)
            (by_key / "session").write_text(":101\n")
            (by_key / "inner").write_text(":102\n")
            (base / ".X11-unix").mkdir()
            x1.bind(str(base / ".X11-unix/X101"))
            x2.bind(str(base / ".X11-unix/X102"))

            for agent_env in (
                {"T3OS_AGENT": "codex", "CODEX_THREAD_ID": "session"},
                {"T3OS_AGENT": "claude", "CLAUDE_CODE_SESSION_ID": "session"},
            ):
                # A child stays headless even with a private mapping. A nested agent gets its screen.
                for extra, parent, nested in (({}, ":101", ":102"), ({"T3OS_DISPLAY": ":99"}, ":99", ":99")):
                    with self.subTest(agent=agent_env["T3OS_AGENT"], display=parent):
                        env = {"PATH": "/usr/bin:/bin", "BASH_ENV": str(hook), **agent_env, **extra}
                        out = subprocess.check_output(
                            ["bash", "-c", """
                            echo "$DISPLAY"
                            env -u DISPLAY bash -c 'echo "${DISPLAY-unset}"'
                            DISPLAY=:380 bash -c 'echo "$DISPLAY"'  # such as xvfb-run
                            env -u DISPLAY T3OS_AGENT=codex CODEX_THREAD_ID=inner bash -c 'echo "${DISPLAY-unset}"'
                            """], text=True, stdin=subprocess.DEVNULL, env=env)
                        self.assertEqual(out.split(), [parent, "unset", ":380", nested])
