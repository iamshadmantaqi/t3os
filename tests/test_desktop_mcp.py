"""Tests for the desktop MCP server's stdio protocol. They need no screen.
Run: python3 -m unittest discover tests"""

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SERVER = Path(__file__).resolve().parent.parent / "stick/root/usr/local/lib/t3os/desktop_mcp.py"


def load_server():
    spec = importlib.util.spec_from_file_location("desktop_mcp", SERVER)
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    return server


def talk(*messages: dict) -> dict:
    """Sends messages to a fresh server and returns its replies by id."""
    lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    out = subprocess.run([sys.executable, str(SERVER)], input=lines, capture_output=True, text=True,
                         timeout=10).stdout
    return {r["id"]: r for r in map(json.loads, out.splitlines())}


@unittest.skipIf(sys.version_info < (3, 10), "the server runs only on the box, which has Python 3.14")
class DesktopMcpTests(unittest.TestCase):
    def test_tools_have_schemas_from_their_signatures(self):
        replies = talk({"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                       {"method": "notifications/initialized"},
                       {"id": 1, "method": "tools/list"})
        self.assertIn("instructions", replies[0]["result"])
        tools = {t["name"]: t for t in replies[1]["result"]["tools"]}
        click = tools["click"]["inputSchema"]
        self.assertEqual(click["required"], ["x", "y"])
        self.assertEqual(click["properties"]["count"], {"type": "integer"})
        self.assertEqual(tools["wait"]["inputSchema"]["properties"]["seconds"], {"type": "number"})

    def test_tool_errors_are_results_and_unknown_methods_are_errors(self):
        replies = talk({"id": 1, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
                       {"id": 2, "method": "resources/list"})
        self.assertTrue(replies[1]["result"]["isError"])
        self.assertEqual(replies[2]["error"]["code"], -32601)

    def test_text_outside_ascii_gets_its_own_keys_before_it_is_typed(self):
        server = load_server()
        calls = []

        def run(*args: str, timeout: float = 30) -> bytes:
            calls.append(args)
            return b"keycode   8 =\nkeycode  38 = a A a A\nkeycode  97 =\n" if args[1] == "-pke" else b""

        with mock.patch.object(server, "run", run), mock.patch.object(server, "KEYS_WAIT", 0):
            server.type_text("plain")
            self.assertEqual([c[-1] for c in calls], ["plain"])  # ASCII needs no new keys
            calls.clear()
            server.type_text("\u00e9a\u0436\x92\u00e9\U0001f680b")  # 3 characters, 2 spare keys. \x92 has no key name
        self.assertEqual([c[-1] if c[0] == "xdotool" else c[2::2] for c in calls[1:]], [
            ("keycode 8 = U00E9", "keycode 97 = U0436"), "\u00e9a\u0436\x92\u00e9",
            ("keycode 8 = U1F680",), "\U0001f680b",
            ("keycode 8 = ", "keycode 97 = ")])

    def test_two_sessions_on_a_shared_screen_type_one_after_the_other(self):
        calls = []

        def session(name: str) -> threading.Thread:
            server = load_server()
            server.SHARED_DISPLAY = ":101"
            server.KEYS_WAIT = 0

            def run(*args: str, timeout: float = 30) -> bytes:
                calls.append(name)
                time.sleep(0.05)
                return b"keycode   8 =\n" if args[1] == "-pke" else b""

            server.run = run
            return threading.Thread(target=server.type_text, args=("\u00e9",))

        sessions = [session("a"), session("b")]
        for s in sessions:
            s.start()
        for s in sessions:
            s.join()
        self.assertIn("".join(calls), ("aaaabbbb", "bbbbaaaa"))

    def test_key_reports_a_name_xdotool_ignored_even_when_it_exits_zero(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"
        server.notices.append("Your old screen is gone.")
        warning = b"(symbol) No such key name 'cmd'. Ignoring it.\n"
        with mock.patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, b"", warning * 2)
            with self.assertRaises(RuntimeError) as error:
                server.key("cmd+a")
            self.assertEqual(str(error.exception).count("No such key name 'cmd'"), 1)
            self.assertIn("Other keys may have been pressed.", str(error.exception))
            self.assertIn("Your old screen is gone.", str(error.exception))
            run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
            self.assertEqual(server.key("ctrl+a"), "ok")

    def test_the_socket_file_of_a_killed_x_server_is_not_a_screen(self):
        server = load_server()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "X101")
            with socket.socket(socket.AF_UNIX) as x:
                x.bind(str(path))
                x.listen()
                self.assertTrue(server.answers(str(path)))
            self.assertTrue(path.exists())
            self.assertFalse(server.answers(str(path)))

    def test_a_folder_in_tmp_from_another_account_is_refused(self):
        spec = importlib.util.spec_from_file_location("desktop_mcp", SERVER)
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as tmp:
            server.SPACES = tmp
            with self.assertRaisesRegex(RuntimeError, "does not answer"):  # this user's, no service
                server.daemon({"op": "list"})
            with mock.patch("os.getuid", return_value=os.getuid() + 1), \
                    self.assertRaisesRegex(RuntimeError, "does not belong"):
                server.daemon({"op": "list"})


if __name__ == "__main__":
    unittest.main()
