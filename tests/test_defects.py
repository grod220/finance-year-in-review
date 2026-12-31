"""Plant one error at a time. Each must fail the right check and stop the build."""

import contextlib
import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "finance-year-in-review"
EXAMPLE = ROOT / "examples" / "retired-household"
sys.path.insert(0, str(SKILL / "scripts"))

import fyr  # noqa: E402
from fyrlib import checks, page  # noqa: E402
from fyrlib.common import DataError, Workspace  # noqa: E402
from fyrlib.dataset import Dataset  # noqa: E402
from fyrlib.model import Model  # noqa: E402


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fyr.main([str(a) for a in args])
    return code, out.getvalue()


class Planted(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        shutil.copytree(EXAMPLE, self.home)
        self.ws = Workspace(self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def edit(self, name, change):
        path = self.home / "data" / (name + ".csv")
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, list(reader)
        rows = change(rows) or rows
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fields)
            writer.writeheader()
            writer.writerows(rows)

    def assertCaught(self, *codes):
        results, _ = fyr.examine(self.ws)
        failed = {i["id"] for i in results.failed()}
        for code in codes:
            self.assertIn(code, failed)
        before = (self.home / "index.html").read_bytes()
        self.assertEqual(run("check", "--home", self.home)[0], 1)
        self.assertEqual(run("build", "--home", self.home)[0], 1)
        self.assertEqual((self.home / "index.html").read_bytes(), before, "a failing build replaced the good report")
        return {i["id"]: i["detail"] for i in results.items}

    def balance(self, account, change, when="2025-12-31"):
        def go(rows):
            for r in rows:
                if r["account"] == account and r["date"] == when:
                    r["value"] = change(r["value"])
        self.edit("balances", go)

    def test_the_untouched_example_passes(self):
        code, text = run("check", "--home", self.home)
        self.assertEqual(code, 0, text)

    def test_duplicate_transaction(self):
        self.edit("transactions", lambda rows: rows + [dict(next(r for r in rows if r["date"] > "2025" and r["account"] == "card_01"))])
        self.assertCaught("duplicates", "tieout:card_01", "downloads")

    def test_duplicate_with_a_new_id_is_named_in_the_hint(self):
        def go(rows):
            twin = dict(next(r for r in rows if r["date"] > "2025" and r["account"] == "card_01"), id="t00000000001")
            return rows + [twin]
        self.edit("transactions", go)
        self.assertIn("may be a duplicate", self.assertCaught("tieout:card_01")["tieout:card_01"])

    def test_flipped_debt_sign(self):
        self.balance("mortgage_01", lambda v: v.lstrip("-"))
        self.assertCaught("sign")

    def test_offsetting_account_errors(self):
        self.balance("checking_01", lambda v: "%.2f" % (float(v) + 250))
        self.balance("savings_01", lambda v: "%.2f" % (float(v) - 250))
        details = self.assertCaught("tieout:checking_01", "tieout:savings_01", "offsetting")
        self.assertIn("cancel out", details["offsetting"])

    def test_transfer_counted_as_spending_on_one_side(self):
        def go(rows):
            r = next(r for r in rows if r["description"] == "TIDEWATER CARD AUTOPAY" and r["date"] > "2025")
            r.update(flow="spending", purpose="Food", pair="")
        self.edit("transactions", go)
        self.assertCaught("transfers", "double_count", "flow")

    def test_transfer_counted_as_spending_on_both_sides(self):
        self.edit("rules", lambda rows: [dict(r, flow="spending", purpose="Bills", counter="") if r["pattern"] in (
            "TIDEWATER CARD", "AUTOPAY PAYMENT") else r for r in rows])
        self.assertEqual(run("import", "--home", self.home)[0], 0)
        self.assertCaught("double_count")

    def test_mixed_currencies(self):
        def go(rows):
            next(r for r in rows if r["account"] == "savings_01" and r["date"] == "2025-12-31")["currency"] = "EUR"
        self.edit("balances", go)
        self.assertCaught("currency")

    def test_unequal_flow_totals(self):
        def go(rows):
            r = next(r for r in rows if r["account"] == "savings_01" and r["date"] > "2025")
            r["amount"] = "%.2f" % (float(r["amount"]) + 0.01)
        self.edit("transactions", go)
        self.assertCaught("flow", "bridge", "second_route")

    def test_unresolved_placeholder(self):
        path = self.home / "page.html"
        path.write_text(path.read_text(encoding="utf-8").replace("{{money:net_worth}}", "{{money:net_wroth}}", 1), encoding="utf-8")
        self.assertIn("net_wroth", self.assertCaught("prose")["prose"])

    def test_unfinished_wrong_unit_and_typed_numbers(self):
        path, good = self.home / "page.html", (self.home / "page.html").read_text(encoding="utf-8")
        for bad in ("<p>{{money:net_worth}</p>", "<p>{{pct:net_worth}}</p>", "<p>We spent $4,210 there.</p>", "<p>About 12% more.</p>",
                    "<p>Roughly 71,000 dollars.</p>", "{{#if stage2}}<p>open</p>", "<img alt='x'>"):
            with self.subTest(bad):
                path.write_text(good + bad, encoding="utf-8")
                results, _ = fyr.examine(self.ws)
                self.assertIn("prose", {i["id"] for i in results.failed()})

    def test_nan_in_the_data_file(self):
        self.balance("ira_01", lambda v: "NaN")
        self.assertCaught("schema")

    def test_nan_in_a_computed_value_stops_the_page(self):
        model = Model(Dataset(self.ws))
        model.charts["spent"]["data"]["items"][0]["value"] = float("nan")
        with self.assertRaisesRegex(DataError, "NaN"):
            page.render(self.ws, model)

    def test_bad_standing_and_missing_source(self):
        def go(rows):
            rows[-1]["standing"], rows[-2]["source"] = "Probably", ""
        self.edit("balances", go)
        self.assertCaught("schema")

    def test_missing_closing_balance(self):
        self.edit("balances", lambda rows: [r for r in rows if not (r["account"] == "hsa_01" and r["date"] == "2025-12-31")])
        self.assertCaught("closing_balances")

    def test_hsa_withdrawal_treated_as_a_repayment(self):
        self.edit("rules", lambda rows: [dict(r, flow="reimbursement", purpose="Health", counter="") if r["pattern"] == "HSA WITHDRAWAL"
                                         else r for r in rows])
        run("import", "--home", self.home)
        self.assertCaught("reimbursements")

    def test_identity_number_in_a_note(self):
        def go(rows):
            rows[0]["note"] = "SSN 900-12-3456"
        self.edit("accounts", go)
        self.assertCaught("privacy")

    def test_statement_growth_that_does_not_fit(self):
        def go(rows):
            next(r for r in rows if r["key"] == "market_change:ira_01")["value"] = "50000.00"
        self.edit("facts", go)
        self.assertCaught("tieout:ira_01")

    def test_stale_page_and_tampered_page(self):
        path = self.home / "index.html"
        good = path.read_text(encoding="utf-8")
        path.write_text(good.replace('"net_worth": 1', '"net_worth": 2', 1), encoding="utf-8")
        self.assertIn("page", {i["id"] for i in fyr.examine(self.ws)[0].failed()})
        path.write_text(good + '<img src="https://example.test/x.png">', encoding="utf-8")
        self.assertIn("offline", {i["id"] for i in fyr.examine(self.ws)[0].failed()})
        path.write_text(good, encoding="utf-8")
        self.edit("facts", lambda rows: rows[:-1])
        self.assertIn("page", {i["id"] for i in fyr.examine(self.ws)[0].failed()})

    def test_a_wrong_answer_on_paper_fails_the_audit(self):
        path = self.home / "review" / "spot_check.csv"
        text = path.read_text(encoding="utf-8")
        self.assertIn("11800.00", text)
        path.write_text(text.replace("11800.00", "11080.00"), encoding="utf-8")
        self.assertEqual(run("audit", "--home", self.home)[0], 1)
        self.assertIn("| Fail | You looked up five numbers yourself |", (self.home / "audit.md").read_text(encoding="utf-8"))

    def test_draft_is_marked(self):
        self.balance("checking_01", lambda v: "%.2f" % (float(v) + 5))
        self.assertEqual(run("build", "--draft", "--home", self.home)[0], 1)
        self.assertIn('class="draft"', (self.home / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.home / "audit.json").read_text(encoding="utf-8"))["counts"]["Fail"] > 0, True)


if __name__ == "__main__":
    unittest.main()
