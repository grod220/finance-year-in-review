"""The happy path: the fictional household builds from raw downloads, and builds the same way twice."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "finance-year-in-review"
EXAMPLE = ROOT / "examples" / "retired-household"
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))

import make_retired_household  # noqa: E402
from fyrlib import checks, independent  # noqa: E402
from fyrlib.common import Workspace  # noqa: E402

EMBED = checks.EMBED


class ExampleBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        make_retired_household.build(cls.tmp / "home", quiet=True)
        cls.home = cls.tmp / "home"
        cls.html = (cls.home / "index.html").read_text(encoding="utf-8")
        cls.data = json.loads(EMBED.search(cls.html).group(1))
        cls.audit = json.loads((cls.home / "audit.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_committed_example_matches_a_fresh_build(self):
        names = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*") if p.is_file())
        held = sorted(p.relative_to(EXAMPLE).as_posix() for p in EXAMPLE.rglob("*") if p.is_file())
        self.assertEqual(names, held)
        for name in names:
            fresh, kept = ((d / name).read_bytes().replace(b"\r\n", b"\n") for d in (self.home, EXAMPLE))
            self.assertEqual(fresh, kept, "%s is out of date. Run examples/make_retired_household.py" % name)

    def test_audit_has_no_failures_and_admits_doubt(self):
        self.assertEqual(self.audit["counts"]["Fail"], 0)
        self.assertGreater(self.audit["counts"]["Unverified"], 0)
        self.assertGreater(self.audit["counts"]["Estimated"], 0)
        text = (self.home / "audit.md").read_text(encoding="utf-8")
        for expected in ("## Your five numbers", "## The fresh chat", "| Pass |"):
            self.assertIn(expected, text)

    def test_page_cannot_reach_the_network(self):
        self.assertNotRegex(self.html, r"https?://")
        self.assertIsNone(checks.NETWORK.search(self.html))
        self.assertIn("default-src 'none'", self.html)

    def test_page_has_no_leftovers(self):
        body = EMBED.sub("", self.html).split("<script>")[0]
        self.assertNotRegex(body, r"\{\{|\}\}|%%|\bNaN\b|-\$0\b")

    def test_every_renderer_is_used(self):
        kinds = {c["kind"] for c in self.data["charts"].values()}
        self.assertEqual(kinds, {"netWorthHistory", "flow", "spent", "ranked", "waterfall", "waffle", "treemap", "pies",
                                 "lines", "reportCard"})

    def test_overlap_duplicate_and_pending_rows(self):
        text = (self.home / "data" / "transactions.csv").read_text(encoding="utf-8")
        self.assertEqual(text.count("tidewater_2025 (1).csv"), 0)
        self.assertNotIn("31.20", text)
        july = [r for r in text.splitlines() if r.split(",")[1] == "2025-07-14" and "SSA TREAS" in r]
        self.assertEqual(len(july), 1)

    def test_retirement_moves_are_not_income_or_spending(self):
        v = self.data["values"]
        self.assertEqual(v["rollovers"], 41950)
        self.assertEqual(v["conversions"], 10000)
        self.assertEqual(v["rmd_taken"], 25000)
        self.assertEqual(v["ira_moved_to_taxable"], 11250)
        sources = {x["label"] for x in self.data["charts"]["flow"]["data"]["in"]}
        self.assertEqual(sources, {"Social Security", "Pension", "Interest", "From investments", "From the business"})

    def test_insurer_repayment_lowers_health_and_hsa_does_not(self):
        rows = self.data["charts"]["merchants"]["data"]["items"]
        dental = [r for r in rows if r["label"] == "Briarwood Dental Group"][0]
        self.assertEqual(dental["value"], 2850 - 640)

    def test_unmatched_account_is_left_out_of_the_comparison(self):
        items = {i["label"]: i for i in self.data["charts"]["spent"]["data"]["items"]}
        self.assertLess(items["Home"]["matched"], items["Home"]["value"])
        self.assertEqual(items["Food"]["matched"], items["Food"]["value"])

    def test_health_check_has_words_sources_and_no_overall_grade(self):
        items = self.data["charts"]["health"]["data"]["items"]
        allowed = {"On track", "Worth reviewing", "Needs attention", "Insufficient evidence"}
        self.assertTrue(items)
        for i in items:
            self.assertIn(i["status"], allowed)
            self.assertTrue(i["source"])
            self.assertIsNone(i["grade"])
            self.assertNotIn("overall", i["area"].lower())

    def test_second_route_agrees(self):
        ws = Workspace(self.home)
        other = independent.recompute(ws.data, "2024-12-31", "2025-12-31")
        self.assertEqual(other["spending"], other["spending_backwards"])
        self.assertEqual(float(other["net_worth"]), self.data["values"]["net_worth"])


class RepositoryIsClean(unittest.TestCase):
    def test_no_private_paths_or_identity_numbers(self):
        home = str(Path.home())
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(home, text, path)
            self.assertNotRegex(text, r"/(?:Users|home)/[a-z]", path)
            if "tests" not in path.parts:
                self.assertNotRegex(text, r"\b\d{3}-\d{2}-\d{4}\b", path)

    def test_engine_uses_only_the_standard_library(self):
        allowed = {"argparse", "calendar", "collections", "csv", "datetime", "decimal", "fyrlib", "hashlib", "html", "io",
                   "json", "pathlib", "platform", "re", "shutil", "sys"}
        for path in (SKILL / "scripts").rglob("*.py"):
            for m in re.finditer(r"^(?:from|import) ([a-z_]+)", path.read_text(encoding="utf-8"), re.M):
                self.assertIn(m.group(1), allowed, path)

    def test_skill_links_exist(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        links = re.findall(r"\]\(((?:references|scripts|assets)/[^)]+)\)", text)
        self.assertGreaterEqual(len(links), 6)
        for link in links:
            self.assertTrue((SKILL / link).exists(), link)


if __name__ == "__main__":
    unittest.main()
