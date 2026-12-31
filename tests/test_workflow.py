"""Setting up, stopping early, coming back, and starting the next year."""

import json
import sys
import tempfile
import shutil
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_defects import EXAMPLE, run  # noqa: E402
from fyrlib import common, inbox  # noqa: E402
from fyrlib.common import DataError, Workspace, fmt_money, fmt_short, parse_money, scrub, set_currency, write_csv  # noqa: E402


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "2025"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def fill(self, name, *rows):
        path = self.home / "data" / (name + ".csv")
        header = path.read_text(encoding="utf-8").splitlines()[0]
        path.write_text("\n".join((header,) + rows) + "\n", encoding="utf-8")

    def simple(self):
        run("init", "--year", "2025", "--home", self.home)
        self.fill("accounts", "checking_01,Checking,household,transactions,", "pay_01,Paycheck,household,transactions,",
                  "plan_01,Work plan,household,valued,")
        self.fill("balances", "2025-12-31,checking_01,Ari,cash,USD,5000.00,Observed,Statement",
                  "2025-12-31,pay_01,Ari,clearing,USD,0,Calculated,Paid out in full",
                  "2025-12-31,plan_01,Ari,pretax,USD,21000.00,Observed,Statement")

    def test_init_twice_never_overwrites(self):
        run("init", "--year", "2025", "--home", self.home)
        for name in ("page.html", "data/rules.csv", "AGENTS.md", "state.json"):
            path = self.home / name
            path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        code, _ = run("init", "--year", "2025", "--home", self.home)
        self.assertEqual(code, 0)
        self.assertEqual(before, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})
        self.assertEqual(run("init", "--year", "2026", "--home", self.home)[0], 2)

    def test_status_keeps_notes(self):
        run("init", "--year", "2025", "--home", self.home)
        path = self.home / "STATUS.md"
        path.write_text(path.read_text(encoding="utf-8") + "\nAsk Ari about check 88.\n", encoding="utf-8")
        run("status", "--home", self.home)
        self.assertIn("Ask Ari about check 88.", path.read_text(encoding="utf-8"))

    def test_stage_one_alone_makes_a_finished_report(self):
        self.simple()
        code, text = run("build", "--stage", "1", "--home", self.home)
        self.assertEqual(code, 0, text)
        html = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("we were worth $26,000", html)
        self.assertNotIn('data-chart="flow"', html)
        self.assertEqual(json.loads((self.home / "state.json").read_text())["stages_done"], [1])

    def test_first_year_working_household_reaches_stage_three(self):
        self.simple()
        path = self.home / "data" / "balances.csv"
        path.write_text(path.read_text(encoding="utf-8") + "2024-12-31,checking_01,Ari,cash,USD,3000.00,Observed,Statement\n"
                        "2024-12-31,pay_01,Ari,clearing,USD,0,Calculated,Paid out in full\n"
                        "2024-12-31,plan_01,Ari,pretax,USD,14000.00,Observed,Statement\n", encoding="utf-8")
        rows = ["pay_01,60000.00,gross,income,Wages,", "pay_01,-9000.00,tax,tax,,", "pay_01,-5000.00,plan,transfer,,p1",
                "plan_01,5000.00,plan,transfer,,p1", "pay_01,-46000.00,net,transfer,,p2", "checking_01,46000.00,net,transfer,,p2",
                "checking_01,-30000.00,rent,spending,Home,", "checking_01,-14000.00,food,spending,Food,"]
        lines = []
        for i, r in enumerate(rows):
            account, amount, words, flow, purpose, pair = r.split(",")
            lines.append("t%d,2025-06-15,%s,%s,USD,%s,%s,%s,%s,%s,manual: pay stub," % (i, account, amount, words, words, flow, purpose, pair))
        self.fill("transactions", *lines)
        state = json.loads((self.home / "state.json").read_text())
        state["modules"]["health_check"] = state["modules"]["letter_grades"] = True
        (self.home / "state.json").write_text(json.dumps(state))
        code, text = run("build", "--stage", "3", "--home", self.home)
        self.assertEqual(code, 0, text)
        html = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Health check", html)
        self.assertNotIn('id="retirement"', html)
        from test_example import EMBED
        data = json.loads(EMBED.search(html).group(1))
        self.assertIsNone(data["charts"]["spent"]["data"]["priorYear"])
        saving = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Saving for later"][0]
        self.assertEqual((saving["status"], saving["measure"], saving["grade"]), ("Worth reviewing", "11.7%", "C"))

    def test_doctor_guides_workspace_folder_selection(self):
        empty = self.tmp / "fresh_money"
        empty.mkdir()
        code, out = run("doctor", "--home", empty)
        self.assertEqual(code, 0)
        self.assertIn("looks suitable", out)

        cluttered = self.tmp / "cluttered"
        cluttered.mkdir()
        (cluttered / "notes.txt").write_text("unrelated", encoding="utf-8")
        code, out = run("doctor", "--home", cluttered)
        self.assertEqual(code, 0)
        self.assertIn("already holds other files", out)
        self.assertIn("suggest", out)

        in_git = self.tmp / "repo" / "sub"
        (self.tmp / "repo" / ".git").mkdir(parents=True)
        in_git.mkdir(parents=True)
        code, out = run("doctor", "--home", in_git)
        self.assertEqual(code, 0)
        self.assertIn("git repository", out)
        self.assertIn("suggest", out)

    def test_rollover(self):
        old = self.tmp / "old"
        shutil.copytree(EXAMPLE, old)
        before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
        code, text = run("rollover", "--home", old, "--to", self.tmp / "2026")
        self.assertEqual(code, 0, text)
        self.assertEqual(before, {p: p.read_bytes() for p in old.rglob("*") if p.is_file()})
        new = Workspace(self.tmp / "2026")
        state = new.load_state()
        self.assertEqual((state["year"], state["opening_date"], state["stages_done"]), (2026, "2025-12-31", []))
        facts = {r["key"] for r in common.read_csv(new.table("facts"))[1]}
        self.assertEqual(facts, {"survivor_pct:pension_01", "survivor_spending_pct"})
        rows = common.read_csv(new.table("transactions"))[1]
        self.assertTrue(rows and all(r["source"].startswith("carried:2025") and r["date"] > "2024-12-31" for r in rows))
        run("import", "--home", new.home)
        self.assertEqual(rows, common.read_csv(new.table("transactions"))[1])
        self.assertEqual(run("rollover", "--home", old, "--to", new.home)[0], 2)

        # A new download that reaches back into December must not repeat rows already carried over.
        (new.inbox / "next.csv").write_text("Date,Text,Amount\n2025-12-25,TIDEWATER CARD AUTOPAY,-1.00\n"
                                            "2026-01-02,PELICAN COUNTY PROPERTY TAX,-5.00\n", encoding="utf-8")
        new.imports_path.write_text(json.dumps({"files": [{
            "file": "next.csv", "account": "checking_01", "date": "Date", "date_format": "%Y-%m-%d",
            "description": ["Text"], "amount": "Amount", "sign": "as_is"}]}), encoding="utf-8")
        text = run("import", "--home", new.home)[1]
        self.assertIn("Left out 1 rows from last year", text)
        after = common.read_csv(new.table("transactions"))[1]
        self.assertEqual(len(after), len(rows) + 1)
        self.assertEqual(after[-1]["purpose"], "Home")     # last year's rules sorted it

    def test_scan_masks_numbers_and_reports_shape(self):
        run("init", "--year", "2025", "--home", self.home)
        box = self.home / "inbox"
        (box / "a.csv").write_bytes(b"\xef\xbb\xbfMy Bank\r\n\r\nDate,Description,Amount\r\n01/20/2025,PAY 123456789012,5.00\r\n"
                                    b"01/21/2025,ID 900-12-3456,-2.00\r\n")
        (box / "a (1).csv").write_bytes((box / "a.csv").read_bytes())
        code, text = run("scan", "--write-map", "--home", self.home)
        self.assertEqual(code, 0)
        self.assertNotIn("123456789012", text)
        self.assertNotIn("900-12-3456", text)
        for expected in ("utf-8 with BOM", "2 rows, 2025-01-20 to 2025-01-21", "header on line 3", "Exact copy of a.csv", "Social Security"):
            self.assertIn(expected, text)
        self.assertEqual(run("import", "--home", self.home)[0], 2, "a map that still says CONFIRM must stop")


class Pieces(unittest.TestCase):
    def test_money(self):
        good = {"$1,234.56": 123456, "(12.30)": -1230, "5-": -500, "-$7": -700, "\u2212.5": -50, "100.000": 10000}
        for text, cents in good.items():
            self.assertEqual(parse_money(text), cents)
        for text in ("", "NaN", "inf", "1.234,56", "12,34", "1.005", "ten", "1e5"):
            with self.assertRaises(DataError, msg=text):
                parse_money(text)

    def test_formats(self):
        self.assertEqual(fmt_money(-40), "$0")
        self.assertEqual(fmt_money(-123456, 2), "-$1,234.56")
        self.assertEqual([fmt_short(c * 100) for c in (0, 820, 9400, 9960, 125400, 1324000, -2500)],
                         ["$0", "$820", "$9.4k", "$10k", "$125k", "$1.32M", "-$2.5k"])

    def test_scrub_leaves_dates_and_check_numbers(self):
        self.assertEqual(scrub("CHECK 1182 on 2025-06-30"), "CHECK 1182 on 2025-06-30")
        self.assertEqual(scrub("ACCT 4111 1111 1111 1111 X"), "ACCT [number] X")

    def test_semicolon_and_day_first_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.csv"
            path.write_text("Datum;Text;Amount\n25/12/2025;Shop;-3.00\n", encoding="utf-8")
            d = inbox.describe(path)
            self.assertEqual((d["delimiter"], d["first"], d["date_unclear"]), (";", "2025-12-25", False))

    def test_non_usd_currency_and_sign_guards(self):
        try:
            set_currency("EUR")
            self.assertEqual(fmt_money(123456, 2), "€1,234.56")
            self.assertEqual(fmt_short(940000), "€9.4k")
            self.assertEqual(parse_money("€1,234.56", expected_currency="EUR"), 123456)
            with self.assertRaises(DataError):
                parse_money("$100.00", expected_currency="EUR")
        finally:
            set_currency("USD")
        for bad in ("(-25.00)", "-10-", "-", "()", "+-5"):
            with self.assertRaises(DataError, msg=bad):
                parse_money(bad)

    def test_eur_stage_one_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "eur_home"
            self.assertEqual(run("init", "--year", "2025", "--currency", "EUR", "--home", home)[0], 0)
            write_csv(home / "data/accounts.csv", ["account", "label", "scope", "tracking", "note"],
                      [{"account": "checking_01", "label": "Everyday", "scope": "household", "tracking": "transactions", "note": ""}])
            write_csv(home / "data/balances.csv", ["date", "account", "owner", "kind", "currency", "value", "standing", "source"],
                      [{"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash",
                        "currency": "EUR", "value": "12500.00", "standing": "Matched", "source": "Statement"}])
            try:
                code, out = run("build", "--stage", "1", "--home", home)
                self.assertEqual(code, 0, out)
                html = (home / "index.html").read_text(encoding="utf-8")
                self.assertIn("€12,500", html)
            finally:
                set_currency("USD")


if __name__ == "__main__":
    unittest.main()
