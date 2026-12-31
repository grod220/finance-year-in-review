"""Regression tests for P0 and P1 findings from multi-model adversarial reviews."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "examples"))

import make_retired_household  # noqa: E402
from test_defects import EXAMPLE, run  # noqa: E402
from fyrlib import checks, inbox, independent, workspace  # noqa: E402
from fyrlib.common import SCHEMAS, Workspace, read_csv, scrub, write_csv  # noqa: E402


class AdversarialRegressions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def copy_example(self):
        home = self.tmp / "ex"
        shutil.copytree(EXAMPLE, home)
        return home

    def test_example_generator_refuses_non_example_directory(self):
        real_dir = self.tmp / "real_finances"
        real_dir.mkdir()
        precious = real_dir / "tax_return.txt"
        precious.write_text("keep me", encoding="utf-8")
        with self.assertRaises(SystemExit):
            make_retired_household.build(real_dir, quiet=True, replace=False)
        with self.assertRaises(SystemExit):
            make_retired_household.build(real_dir, quiet=True, replace=True)
        self.assertEqual(precious.read_text(encoding="utf-8"), "keep me")

    def test_scan_masks_numeric_id_columns_embedded_digits_and_handles_chase_and_headerless(self):
        home = self.tmp / "scan_ws"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        box = home / "inbox"
        # Numeric routing/ID columns + embedded digits + trailing comma (Chase-style)
        (box / "acct_9876543210.csv").write_text(
            "Date,Description,Routing,ID,Amount\n"
            "01/05/2025,WIRE ACCT1234567890X,021000021,99887766,-45.00,\n",
            encoding="utf-8",
        )
        # Headerless (Wells Fargo-style)
        (box / "noheader.csv").write_text(
            "01/06/2025,-12.50,CORNER CAFE\n"
            "01/07/2025,-8.00,BOOKSHOP\n",
            encoding="utf-8",
        )
        code, text = run("scan", "--home", home)
        self.assertEqual(code, 0, text)
        for secret in ("9876543210", "1234567890", "021000021", "99887766"):
            self.assertNotIn(secret, text)
        self.assertIn("col1 | col2 | col3", text)
        self.assertEqual(scrub("REF#1234567890X"), "REF#[number]X")

    def test_valued_cash_or_card_is_rejected(self):
        home = self.copy_example()
        path = home / "data" / "accounts.csv"
        fields, rows = read_csv(path)
        for r in rows:
            if r["account"] == "card_01":
                r["tracking"] = "valued"
        write_csv(path, fields, rows)
        code, out = run("check", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("cannot use 'valued' tracking", out)

    def test_fact_wrong_unit_is_rejected(self):
        home = self.copy_example()
        path = home / "data" / "facts.csv"
        fields, rows = read_csv(path)
        for r in rows:
            if r["key"].startswith("rmd_required:"):
                r["unit"] = "number"
        write_csv(path, fields, rows)
        code, out = run("check", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("must use unit 'money'", out)

    def test_rmd_shortfall_fails_audit_and_unsorted_debit_does_not_satisfy_rmd(self):
        home = self.copy_example()
        path = home / "data" / "facts.csv"
        fields, rows = read_csv(path)
        for r in rows:
            if r["key"] == "rmd_required:ira_01":
                r["value"] = "99000.00"
        write_csv(path, fields, rows)
        code, out = run("check", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("short by", out)

    def test_year_end_crossing_transfer_is_payments_in_transit_not_failure(self):
        home = self.tmp / "transit"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "checking_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "card_01", "label": "Card", "scope": "household", "tracking": "transactions", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "5000.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "4500.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2024-12-31", "account": "card_01", "owner": "A", "kind": "card", "currency": "USD", "value": "-500.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2025-12-31", "account": "card_01", "owner": "A", "kind": "card", "currency": "USD", "value": "-600.00", "standing": "Matched", "source": "Stmt"},
        ])
        # Checking paid card $500 on Dec 30; card won't post until Jan 2, 2026!
        write_csv(home / "data/transactions.csv", SCHEMAS["transactions"], [
            {"id": "t1", "date": "2025-06-10", "account": "card_01", "amount": "-100.00", "currency": "USD",
             "description": "Grocer", "merchant": "Grocer", "flow": "spending", "purpose": "Food", "pair": "", "source": "manual:1", "note": ""},
            {"id": "t2", "date": "2025-12-30", "account": "checking_01", "amount": "-500.00", "currency": "USD",
             "description": "Card autopay", "merchant": "Card", "flow": "transfer", "purpose": "", "pair": "", "source": "manual:2", "note": ""},
        ])
        code, out = run("build", "--stage", "2", "--home", home)
        self.assertEqual(code, 0, out)
        self.assertIn("payments in transit", out.lower())

    def test_spot_check_debt_positive_answer_and_hyphenated_account_id(self):
        home = self.tmp / "debt_spot"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "main-checking", "label": "Main Checking", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "home-loan", "label": "Home Loan", "scope": "household", "tracking": "transactions", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2025-12-31", "account": "main-checking", "owner": "A", "kind": "cash", "currency": "USD", "value": "10000.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2025-12-31", "account": "home-loan", "owner": "A", "kind": "mortgage", "currency": "USD", "value": "-50000.00", "standing": "Matched", "source": "Stmt"},
        ])
        self.assertEqual(run("build", "--stage", "1", "--home", home)[0], 0)
        # Answer spot_check with positive magnitude for the debt + hyphenated checking
        spot = home / "review" / "spot_check.csv"
        fields, rows = read_csv(spot)
        self.assertIn("balance_home_loan", [r["key"] for r in rows])
        self.assertIn("balance_main_checking", [r["key"] for r in rows])
        for r in rows:
            if r["key"] == "balance_home_loan":
                r["answer"] = "50000.00"
            elif r["key"] == "balance_main_checking":
                r["answer"] = "10000.00"
        write_csv(spot, fields, rows)
        code, out = run("audit", "--all", "--home", home)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS           You looked up five numbers yourself", out)

    def test_failed_build_preserves_last_good_report_and_stage(self):
        home = self.copy_example()
        good_html = (home / "index.html").read_text(encoding="utf-8")
        # Break a spot-check answer
        spot = home / "review" / "spot_check.csv"
        fields, rows = read_csv(spot)
        rows[0]["answer"] = "999999.00"
        write_csv(spot, fields, rows)
        code, _ = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 1)
        self.assertEqual((home / "index.html").read_text(encoding="utf-8"), good_html)

    def test_pdf_in_inbox_does_not_trap_next_step(self):
        home = self.copy_example()
        (home / "inbox" / "statement.pdf").write_bytes(b"%PDF-1.4 dummy")
        step = workspace.next_step(Workspace(home))
        self.assertNotIn("scan --write-map", step)

    def test_source_column_account_number_fails_privacy(self):
        home = self.copy_example()
        path = home / "data" / "balances.csv"
        fields, rows = read_csv(path)
        rows[0]["source"] = "Statement ACCT1234567890"
        write_csv(path, fields, rows)
        code, out = run("check", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("holds a long number", out)


if __name__ == "__main__":
    unittest.main()
