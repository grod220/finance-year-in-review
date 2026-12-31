"""Chart checks run in Node when it is installed. The skill itself never needs Node."""

import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHARTS = HERE.parent / "skills" / "finance-year-in-review" / "assets" / "charts.js"


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class Charts(unittest.TestCase):
    def node(self, *args):
        done = subprocess.run(["node"] + [str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_syntax(self):
        self.node("--check", CHARTS)

    def test_renderers(self):
        self.node(HERE / "charts_test.js")


if __name__ == "__main__":
    unittest.main()
