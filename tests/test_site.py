"""The letter and the setup prompt are in the README and on t3os.dev. They must stay the same."""
import html
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()
DOWNLOAD = re.search(r"^.*curl .*t3os\.tar\.gz.*$", README, re.M).group()
PAGE = (ROOT / "site/public/index.html").read_text()


def words(text):
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text).replace("\\-", "-")  # Markdown
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


class SiteTests(unittest.TestCase):
    def test_letter_is_the_one_in_the_readme(self):
        self.assertEqual(
            words(re.search(r"<main>(.*?)</main>", PAGE, re.S).group(1)),
            words(README.split("\n## ", 1)[1].split('\n# "The Slop Line"', 1)[0]),
        )

    def test_prompts_are_the_one_in_the_readme(self):
        prompt = re.search(r"```text\n(.*?)\n```", README, re.S).group(1)
        shown = re.search(r'<pre id="prompt">(.*?)</pre>', PAGE, re.S).group(1)
        self.assertEqual(html.unescape(shown), prompt)
        # Without a repo in the link, T3 Code opens a draft with no project.
        link = html.unescape(re.search(r'<a class="open" href="([^"]+)"', PAGE).group(1))
        self.assertEqual(link.split("?")[0], "https://app.t3.codes/new")
        self.assertEqual(parse_qs(urlsplit(link).query), {"prompt": [prompt]})

    def test_a_failed_download_can_be_tried_again(self):
        self.assertIn(f"\n{DOWNLOAD}\n", (ROOT / "docs/setup-by-hand.md").read_text())
        # The next line of the prompt says to use ~/t3os if it exists. So a bad download must not leave one.
        for shell in filter(shutil.which, ("bash", "zsh", "fish")):
            for bad in ("exit 22", "echo '<html>'", "exit 0", 'head -c 9000 "$TGZ"; exit 18', 'head -c 9000 "$TGZ"'):
                with self.subTest(shell=shell, bad=bad), tempfile.TemporaryDirectory(prefix="t3os's test ") as tmp:
                    home, curl, tgz = Path(tmp, "home"), Path(tmp, "curl"), Path(tmp, "good.tgz")
                    Path(tmp, "t3os/setup").mkdir(parents=True)
                    Path(tmp, "t3os/setup/PLAYBOOK.md").write_bytes(os.urandom(20000))  # does not compress
                    subprocess.run(["tar", "czf", tgz, "-C", tmp, "t3os"], check=True)
                    home.mkdir()

                    def run(answer):
                        curl.write_text(f"#!/bin/sh\n{answer}\n")
                        curl.chmod(0o755)
                        env = {"HOME": str(home), "TGZ": str(tgz), "PATH": f"{tmp}:{os.environ['PATH']}"}
                        return subprocess.run([shell, "-c", DOWNLOAD], capture_output=True, cwd=tmp, env=env).returncode

                    self.assertNotEqual(run(bad), 0)
                    self.assertFalse((home / "t3os").exists())
                    self.assertEqual(run('cat "$TGZ"'), 0)
                    playbook = home / "t3os/setup/PLAYBOOK.md"
                    self.assertEqual(playbook.stat().st_size, 20000)
                    # A folder that is there stays as it is.
                    playbook.write_text("mine")
                    self.assertNotEqual(run('cat "$TGZ"'), 0)
                    self.assertEqual(playbook.read_text(), "mine")

    def test_files_on_the_page_exist(self):
        for path in re.findall(r'(?:href="|url\(|t3os\.dev)(/[\w./-]+\.\w+)', PAGE):
            self.assertTrue((ROOT / "site/public" / path[1:]).is_file(), path)


if __name__ == "__main__":
    unittest.main()
