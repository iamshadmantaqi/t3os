"""Run find.sh with simulated Tailscale peers, routes and SSH host keys."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"

MOCKS = {
    "uname": 'echo "$SYSTEM"',
    "tailscale": """echo '{"Peer":{"a":{"Online":true,"HostName":"box","TailscaleIPs":["198.51.100.8"]}}}'""",
    # Linux asks ip for the route. A Mac asks route for the interface and ipconfig for its address.
    "ip": '[ "$ROUTE" = yes ] || exit 2\ncase "$*" in\n'
          '*addr*) echo "2: eth0    inet 192.0.2.2/$BITS brd 192.0.2.255 scope global eth0" ;;\n'
          '*) echo "1.1.1.1 via 192.0.2.1 dev eth0 src 192.0.2.2" ;;\nesac',
    "route": '[ "$ROUTE" = yes ] || exit 1\necho "  interface: en7"',
    "ipconfig": '[ "$2" = en7 ] || exit 1\necho 192.0.2.2',
    "ifconfig": '[ "$1" = en7 ] || exit 1\n'
                'printf "\\tinet 192.0.2.2 netmask 0x%08x broadcast 192.0.2.255\\n" $((0xffffffff << (32 - BITS) & 0xffffffff))',
    "ssh-keyscan": 'cat >"$T3OS_HOME/asked"\necho "198.51.100.8 ssh-ed25519 $KEY"',
}


class FindTests(unittest.TestCase):
    def find(self, system, route="yes", key="MATCH", bits=24):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tmp = Path(folder.name)
        (tmp / "bin").mkdir()
        for name, body in MOCKS.items():
            (tmp / "bin" / name).write_text("#!/bin/sh\n" + body + "\n")
            (tmp / "bin" / name).chmod(0o755)
        (tmp / "ssh_host_ed25519_key.pub").write_text("ssh-ed25519 MATCH\n")
        env = dict(HOME=str(tmp), T3OS_HOME=str(tmp), PATH=f"{tmp}/bin:{os.environ['PATH']}",
                   SYSTEM=system, ROUTE=route, KEY=key, BITS=str(bits))
        result = subprocess.run(["bash", str(STICK / "find.sh")], env=env, capture_output=True, text=True)
        asked = (tmp / "asked").read_text().split() if (tmp / "asked").exists() else None
        return result, asked

    def test_finds_a_tailscale_peer_and_scans_the_lan(self):
        for system in ("Linux", "Darwin"):
            with self.subTest(system):
                result, asked = self.find(system)
                self.assertEqual((result.returncode, result.stdout), (0, "198.51.100.8 tailscale box\n"))
                self.assertEqual(len(asked), 254)
                self.assertIn("192.0.2.1", asked)
                self.assertNotIn("192.0.2.2", asked)

    def test_scans_the_whole_lan_of_a_mesh_router(self):
        for system in ("Linux", "Darwin"):
            for bits, count in ((22, 1021), (16, 1021), (23, 509), (28, 253)):
                with self.subTest(system, bits=bits):
                    _, asked = self.find(system, bits=bits)
                    self.assertEqual(len(asked), count + 1)  # and the Tailscale peer
                    self.assertEqual("192.0.3.254" in asked, bits < 24)

    def test_finds_a_tailscale_peer_without_a_route(self):
        for system in ("Linux", "Darwin"):
            with self.subTest(system):
                result, asked = self.find(system, route="no")
                self.assertEqual((result.returncode, result.stdout), (0, "198.51.100.8 tailscale box\n"))
                self.assertEqual(asked, ["198.51.100.8"])

    def test_rejects_another_host_key_without_a_route(self):
        result, asked = self.find("Linux", route="no", key="OTHER")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(asked, ["198.51.100.8"])
        self.assertIn("no t3os box yet", result.stderr)


if __name__ == "__main__":
    unittest.main()
