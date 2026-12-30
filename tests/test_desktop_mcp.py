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

    def test_agents_hear_the_download_folder_of_their_screen(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        server.current = lambda: {"n": 7, "display": ":107", "port": 5917}
        with mock.patch.object(server, "check_screen"), mock.patch.object(server, "shared_on_tailnet"):
            self.assertIn(" ~/Downloads/screen-7/.", server.screen_info())
        with mock.patch.object(server, "spawn"):
            self.assertIn(" ~/Downloads/screen-7/.", server.open_url("https://example.org"))
            server.SHARED_DISPLAY = ":99"
            self.assertNotIn("Downloads", server.open_url("https://example.org"))

    def test_screen_info_checks_the_shared_display_before_reporting_it(self):
        server = load_server()
        server.SHARED_DISPLAY = ":99"
        with mock.patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(server.screen_info(), "Shared screen DISPLAY=:99.")
            run.assert_called_once_with(["xdpyinfo", "-display", ":99"], capture_output=True, timeout=30)
            run.return_value = subprocess.CompletedProcess([], 1)
            with self.assertRaisesRegex(RuntimeError, "Cannot connect to shared screen :99"):
                server.screen_info()
            run.side_effect = subprocess.TimeoutExpired("xdpyinfo", 30)
            with self.assertRaisesRegex(RuntimeError, "Shared screen :99 did not answer X11"):
                server.screen_info()

    def test_screen_info_checks_the_current_forward_for_this_screen(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        server.current = lambda: {"n": 1, "display": ":101", "port": 5911}
        with mock.patch.object(server.os, "uname") as uname, mock.patch.object(subprocess, "run") as x11, \
                mock.patch.object(subprocess, "check_output") as status, mock.patch.object(server, "time") as clock:
            clock.monotonic.return_value = 0

            def sleep(seconds):
                clock.monotonic.return_value += seconds

            def slow(*_, timeout, **__):
                sleep(min(timeout, 0.4))
                if timeout < 0.4:
                    raise subprocess.TimeoutExpired("tailscale", timeout)
                return b'{}'

            clock.sleep.side_effect = sleep
            uname.return_value.nodename = "example"
            x11.return_value.returncode = 0
            for result in (b'null', b'{}', b'bad json', b'{"TCP":{"5911":{"TCPForward":"localhost:5912"}}}',
                           FileNotFoundError(), PermissionError(), subprocess.CalledProcessError(1, "tailscale"),
                           subprocess.TimeoutExpired("tailscale", 1), b'[1]', b'{"TCP":{"5911":{"HTTPS":true}}}'):
                with self.subTest(result=result):
                    status.side_effect = [result] * 11
                    clock.monotonic.return_value = 0
                    info = server.screen_info()
                    # Only a screen without any forward can get one now.
                    self.assertEqual(clock.sleep.called, result in (b'null', b'{}'))
                    clock.sleep.reset_mock()
                    self.assertNotIn("vnc://example", info)
                    self.assertIn("5911:localhost:5911", info)
                    self.assertIn("vnc://localhost:5911", info)
                    self.assertIn("DISPLAY=:101", info)
            # The daemon shares a new screen just after the agent gets it.
            status.side_effect = [b'{}', b'{"TCP":{"5911":{"TCPForward":"localhost:5911"}}}']
            self.assertIn("vnc://example:5911", server.screen_info())
            self.assertEqual(status.call_args[0][0], ["tailscale", "serve", "status", "--json"])
            clock.monotonic.return_value, status.side_effect = 0, slow
            self.assertNotIn("vnc://example", server.screen_info())
            self.assertAlmostEqual(clock.monotonic.return_value, 1)  # with slow replies too

    def test_click_answers_after_x_shows_the_button_as_released(self):
        server = load_server()
        with mock.patch.object(server, "run", side_effect=[b"", subprocess.TimeoutExpired("X", 15)]) as run:
            with self.assertRaisesRegex(RuntimeError, "did not arrive"):
                server.click(20, 30, "right")
        self.assertEqual(run.call_args_list, [
            mock.call("xdotool", "mousemove", "20", "30", "click", "--repeat", "1", "3"),
            mock.call(sys.executable, "-IS", str(SERVER.with_name("wait_button.py")), "3", timeout=15)])

        def new_screen(*args, **kwargs):  # the old one died after the click
            if args[0] == sys.executable:
                server.notices.append("Your old screen is gone.")

        with mock.patch.object(server, "run", side_effect=new_screen):
            self.assertEqual(server.click(20, 30), "ok\nYour old screen is gone.")

    def test_text_outside_ascii_gets_its_own_keys_before_it_is_typed(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        calls = []

        def run(*args: str, timeout: float = 30) -> bytes:
            calls.append(args)
            return b"keycode   8 =\nkeycode  38 = a A a A\nkeycode  97 =\n" if args[1] == "-pke" else b""

        with mock.patch.object(server, "run", run), mock.patch.object(server, "KEYS_WAIT", 0):
            server.type_text("plain")
            self.assertEqual([c[-1] for c in calls], ["plain"])  # ASCII needs no new keys
            calls.clear()
            server.type_text("\u00e9")
            self.assertEqual(calls[-1], ("xmodmap", "-e", "keycode 8 = "))  # not the unused key 97
            calls.clear()
            server.type_text("\u00e9a\u0436\x92\u00e9\U0001f680b")  # 3 characters, 2 spare keys. \x92 has no key name
        mark = " NoSymbol NoSymbol NoSymbol 0x10005433"
        self.assertEqual([c[-1] if c[0] == "xdotool" else c[2::2] for c in calls[1:]], [
            ("keycode 8 = U00E9" + mark, "keycode 97 = U0436" + mark), "\u00e9a\u0436\x92\u00e9",
            ("keycode 8 = U1F680" + mark,), "\U0001f680b",
            ("keycode 8 = ", "keycode 97 = ")])
        # A session that is killed would keep the spare keys of a shared screen for good.
        with mock.patch.object(server, "run", run), mock.patch.object(server, "SHARED_DISPLAY", ":99"):
            calls.clear()
            server.type_text("\u00e9")
        self.assertEqual([c[0] for c in calls], ["xdotool"])

    def test_typing_on_a_resumed_screen_reuses_keys_left_by_an_interrupted_text(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        # xmodmap -pke after the first process stopped with both spare keys in use.
        keys = (b"keycode   8 = U4F60 NoSymbol U4F60 NoSymbol 0x10005433\n"
                b"keycode  38 = a A a A\n"
                b"keycode  97 = eacute Eacute eacute Eacute 0x10005433\n"
                b"keycode 103 = U597D NoSymbol U597D\n")
        with mock.patch.object(server, "run", return_value=keys) as run, mock.patch.object(server, "KEYS_WAIT", 0):
            self.assertEqual(server.type_text("再"), "ok")
        self.assertEqual(run.call_args_list, [
            mock.call("xmodmap", "-pke"),
            mock.call("xmodmap", "-e", "keycode 8 = U518D NoSymbol NoSymbol NoSymbol 0x10005433"),
            mock.call("xdotool", "type", "--delay", mock.ANY, "--", "再", timeout=mock.ANY),
            mock.call("xmodmap", "-e", "keycode 8 = ", "-e", "keycode 97 = ")])

    def test_a_key_waits_until_a_text_is_typed(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"
        typing, finish, sent = threading.Event(), threading.Event(), []

        def run(*args, timeout=30):
            if args[1] == "type":
                typing.set()
                self.assertTrue(finish.wait(10))
            sent.append(args[1])
            return b""

        with mock.patch.object(server, "run", run):
            threads = [threading.Thread(target=tool, args=(text,), daemon=True)
                       for tool, text in ((server.type_text, "text"), (server.key, "ctrl+w"))]
            threads[0].start()
            self.assertTrue(typing.wait(10))
            threads[1].start()
            threads[1].join(0.2)
            self.assertEqual(sent, [])
            finish.set()
            for thread in threads:
                thread.join(10)
        self.assertEqual(sent, ["type", "key"])

    def test_a_line_break_types_a_return_key(self):
        server = load_server()
        typed = []
        with mock.patch.object(server, "type_keys", typed.append):
            server.SHARED_DISPLAY = ":99"
            server.type_text("one\ntwo\r\n\nfour")
        self.assertEqual(typed, ["one\rtwo\r\rfour"])  # GTK ignores the Linefeed that xdotool makes of \n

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

    def test_drag_rejects_a_negative_x_before_it_presses_the_button(self):
        server = load_server()
        with mock.patch.object(server, "run") as run:
            for start, end in [(400, -10), (400, -430), (-1, 400)]:
                with self.assertRaisesRegex(ValueError, "non-negative x"):
                    server.drag(start, 250, end, 250)
            run.assert_not_called()

    def test_drag_ends_with_three_motions_over_the_target(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"
        for x2 in (0, 1, 2, 1439):
            with mock.patch.object(subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                server.drag(400, 300, x2, 80)
            held = " ".join(run.call_args.args[0]).split("mousedown 1")[1].split("mouseup 1")[0]
            moves = [tuple(map(int, m.split()[:2])) for m in held.split("mousemove ")[1:]]
            self.assertEqual(moves[-1], (x2, 80))
            for (x, y), (after, _) in zip(moves[-3:], moves[-2:]):
                self.assertEqual((abs(x - after), y), (1, 80))
            self.assertTrue(all(0 <= x < 1440 for x, _ in moves), moves)

    def test_windows_gives_the_place_on_the_screen_and_skips_a_window_that_closed(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"

        def run(args, **_):
            out, code = "", 0
            if "_NET_CLIENT_LIST" in args:
                out = "_NET_CLIENT_LIST(WINDOW): window id # 0x40000c, 0x60000c\n"
            elif args[1] == "getwindowname":
                out = "notes\n"
            elif args[1] == "getwindowgeometry":  # what xdotool says about the same window
                out = "WINDOW=4194316\nX=4\nY=24\nWIDTH=604\nHEIGHT=289\nSCREEN=0\n"
            elif args[0] == "xwininfo":
                code = int("0x60000c" in args)
                out = ('\nxwininfo: Window id: 0x40000c "notes"\n\n  Absolute upper-left X:  2\n'
                       "  Absolute upper-left Y:  -4\n  Relative upper-left X:  2\n  Relative upper-left Y:  28\n"
                       "  Width: 604\n  Height: 289\n  Border Width: 0\n")
            return subprocess.CompletedProcess(args, code, out, "")

        with mock.patch.object(subprocess, "run", run):
            self.assertEqual(server.windows(), "0x40000c 2 -4 604 289 notes")

    def test_a_new_screen_is_told_also_when_the_service_was_still_starting(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        screen = {"n": 1, "display": ":101"}
        replies = [screen, RuntimeError("the screen service does not answer"), screen]
        with mock.patch.multiple(server, daemon=mock.Mock(side_effect=replies), owned=lambda: False), \
                mock.patch.object(server, "open", mock.mock_open(read_data="claude\n"), create=True):
            server.display()
            self.assertEqual(server.told(), "ok")
            with self.assertRaisesRegex(RuntimeError, "does not answer"):
                server.display()
            server.display()
            self.assertIn("You now have a new empty screen, DISPLAY=:101", server.told())
            self.assertEqual(server.told(), "ok")

    @unittest.skipUnless(sys.platform == "linux", "needs /proc")
    def test_screenshot_fails_when_its_screen_is_replaced_during_it(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        alive, dies = [True], [False]  # the X server, and whether it dies after the next capture

        def run(*args: str) -> bytes:
            server.display()
            if dies.pop():
                alive[0] = False
            dies.append(False)
            return b"png"

        def daemon(msg: dict) -> dict:
            alive[0] = True
            return {"n": 1, "display": ":101", "conn": object()}  # the old number can be free again

        with mock.patch.multiple(server, run=run, daemon=daemon, drop=server.space.clear, owned=lambda: True,
                                 answers=lambda path: alive[0], app_windows=lambda *a, **k: ["0x1"]):
            server.display()
            dies[0] = True
            with self.assertRaisesRegex(RuntimeError, "(?s)replaced.*old screen is gone"):
                server.screenshot()
            self.assertEqual(server.screenshot().data, b"png")

    def test_one_non_utf8_title_does_not_hide_the_other_windows(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"
        titles = {"0x1": b"M\xfcller\n", "0x2": "café\n".encode()}

        def run(args, **kwargs):
            if args[1] == "getwindowname":
                out = titles[args[2]].decode(errors=kwargs.get("errors", "strict"))
            else:
                out = "  Absolute upper-left X:  1\n  Absolute upper-left Y:  2\n  Width: 30\n  Height: 40\n"
            return subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(server, "xprop", side_effect=["window id # 0x1, 0x2", "", ""]), \
                mock.patch.object(subprocess, "run", run):
            self.assertEqual(server.windows(), "0x1 1 2 30 40 M\ufffdller\n0x2 1 2 30 40 café")

    def test_a_title_with_a_line_break_stays_in_one_row(self):
        server = load_server()
        server.SHARED_DISPLAY = ":101"
        titles = {"0x1": "Meeting\nnotes\n", "0x2": "Editor\n"}

        def run(args, **_):
            if args[1] == "getwindowname":
                out = titles[args[2]]
            else:
                out = "  Absolute upper-left X:  1\n  Absolute upper-left Y:  2\n  Width: 30\n  Height: 40\n"
            return subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(server, "xprop", side_effect=["window id # 0x1, 0x2", "", ""]), \
                mock.patch.object(subprocess, "run", run):
            self.assertEqual(server.windows(), "0x1 1 2 30 40 Meeting notes\n0x2 1 2 30 40 Editor")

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

    def test_a_session_without_a_screen_gets_one_after_the_service_restarts(self):
        server = load_server()

        def serve_one_request(reply: dict) -> threading.Thread:
            listener = socket.socket(socket.AF_UNIX)
            listener.bind(f"{server.SPACES}/ctl.sock")
            listener.listen()

            def answer():
                with listener, listener.accept()[0] as conn, conn.makefile() as requests:
                    requests.readline()
                    conn.sendall(json.dumps(reply).encode() + b"\n")

            service = threading.Thread(target=answer, daemon=True)
            service.start()
            return service

        with tempfile.TemporaryDirectory() as tmp:
            server.SPACES = tmp
            service = serve_one_request({"error": "all 40 spaces are in use"})
            with self.assertRaisesRegex(RuntimeError, "all 40 spaces are in use"):
                server.daemon({"op": "create"})
            service.join(10)
            os.remove(f"{tmp}/ctl.sock")
            serve_one_request({"n": 1, "display": ":101"})
            self.assertEqual(server.daemon({"op": "create"}), {"n": 1, "display": ":101"})
            server.drop()

    @unittest.skipUnless(sys.platform == "linux", "needs /proc")
    def test_apps_still_open_after_the_session_folder_is_removed(self):
        server = load_server()
        server.SHARED_DISPLAY = None
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "worktree"
            work.mkdir()
            os.chdir(work)
            work.rmdir()
            with mock.patch.object(server, "owned", return_value=False), \
                    mock.patch.object(server, "daemon", return_value={"n": 1, "display": ":101"}) as daemon:
                server.launch("xterm")
                self.assertEqual(daemon.call_args.args[0]["cwd"], "/")
                work.mkdir()  # the branch with this folder is back
                server.launch("xterm")
                self.assertEqual(daemon.call_args.args[0]["cwd"], str(work))

    @unittest.skipUnless(sys.platform == "linux", "needs /proc")
    def test_shared_screen_launch_runs_in_the_project_folder_after_it_is_recreated(self):
        server = load_server()
        server.SHARED_DISPLAY = ":99"
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve() / "project"
            project.mkdir()
            os.chdir(project)
            project.rmdir()
            project.mkdir()
            with mock.patch.object(subprocess, "Popen") as start:
                server.launch("pnpm dev:desktop")
            cwd = Path(start.call_args.kwargs["cwd"])
            self.assertTrue(cwd.samefile(project))

    def test_function_keys_are_sent_by_keycode_because_xdotool_adds_alt_to_their_names(self):
        server = load_server()
        calls = []

        def run(*args: str, timeout: float = 30) -> bytes:
            calls.append(args)
            return (b"keycode  67 = F1 F1 F1 F1 F1 F1 XF86Switch_VT_1\nkeycode  70 = F4 F4\n"
                    b"keycode  76 = F10 F10\nkeycode  86 = KP_Add KP_Add\n") if args[0] == "xmodmap" else b""

        with mock.patch.object(server, "run", run):
            server.key("F1 alt+F4 ctrl+shift+F10 KP_Add F13 a")
            self.assertEqual(calls.pop(), ("xdotool", "key", "--", "67", "alt+70", "ctrl+shift+76", "86", "F13", "a"))
            calls.clear()
            server.key("ctrl+l XF86Reload Return")
            self.assertEqual(calls, [("xdotool", "key", "--", "ctrl+l", "XF86Reload", "Return")])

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
