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

    def copy_example(self, name="ex"):
        home = self.tmp / name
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

    def test_rmd_shortfall_warns_in_audit_and_health_check_without_blocking_build(self):
        home = self.copy_example()
        path = home / "data" / "facts.csv"
        fields, rows = read_csv(path)
        for r in rows:
            if r["key"] == "rmd_required:ira_01":
                r["value"] = "99000.00"
        write_csv(path, fields, rows)
        code, out = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 0, out)
        self.assertIn("short by", out)
        html = (home / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('class="draft"', html)
        self.assertIn("Short by", html)
        self.assertIn("| Unverified | Required withdrawal", (home / "audit.md").read_text(encoding="utf-8"))
        data = json.loads(checks.EMBED.search(html).group(1))
        rmd_card = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Required withdrawals"][0]
        self.assertEqual(rmd_card["status"], "Needs attention")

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

    def test_ordinary_filenames_and_dates_pass_privacy_and_scan_import_scrub_account_filenames(self):
        home = self.tmp / "fn_privacy"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "checking_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD",
             "value": "1000.00", "standing": "Observed", "source": "PXL_20251231_101112345.jpg / Scan_20251231101112.pdf"},
            {"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD",
             "value": "950.00", "standing": "Observed", "source": "Statement 1-15-2025 and Property tax bill 2025-2026"},
        ])
        box = home / "inbox"
        chase_name = "Chase4821_Activity20250101_20251231_20260105.CSV"
        (box / chase_name).write_text("Date,Description,Amount\n01/15/2025,CORNER GROCER,-50.00,\n", encoding="utf-8")
        # Duplicate, malformed, and overlapping files with account numbers (including date-shaped acct_20250101.csv)
        (box / "acct_9876543210.csv").write_text("Date,Description,Amount\n01/15/2025,CORNER GROCER,-50.00\n", encoding="utf-8")
        (box / "acct_9876543210_copy.csv").write_text("Date,Description,Amount\n01/15/2025,CORNER GROCER,-50.00\n", encoding="utf-8")
        (box / "acct_20250101.csv").write_text("Date,Description,Amount\n01/15/2025,CORNER GROCER,-50.00\n", encoding="utf-8")
        (box / "bad_5554443332.csv").write_text("not a table at all\n", encoding="utf-8")
        code, scan_out = run("scan", "--no-samples", "--home", home)
        self.assertEqual(code, 0, scan_out)
        for leaked in ("9876543210", "5554443332", "acct_20250101"):
            self.assertNotIn(leaked, scan_out)
        # Import Chase file and account-numbered file; neither leaks nor fails privacy
        (home / "data/imports.json").write_text(json.dumps({"files": [
            {"file": chase_name, "account": "checking_01", "date": "Date", "date_format": "%m/%d/%Y",
             "description": ["Description"], "amount": "Amount", "sign": "as_is"},
            {"file": "acct_9876543210.csv", "account": "checking_01", "date": "Date", "date_format": "%m/%d/%Y",
             "description": ["Description"], "amount": "Amount", "sign": "as_is"},
        ]}), encoding="utf-8")
        code, imp_out = run("import", "--home", home)
        self.assertEqual(code, 0, imp_out)
        self.assertNotIn("9876543210", imp_out)
        self.assertNotIn("9876543210", (home / "data/transactions.csv").read_text(encoding="utf-8"))
        code, build_out = run("build", "--stage", "2", "--home", home)
        self.assertEqual(code, 0, build_out)
        # Date-shaped account number in title must still fail privacy
        state = json.loads((home / "state.json").read_text(encoding="utf-8"))
        state["title"] = "Review 20250101"
        (home / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(run("check", "--home", home)[0], 1)

    def test_headerless_csv_with_empty_trailing_cell_and_single_row_preserves_all_rows(self):
        home = self.tmp / "headerless"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        box = home / "inbox"
        (box / "three.csv").write_text(
            "01/05/2025,-100.00,CAFE,\n"
            "01/06/2025,1000.00,PAYROLL,note1\n"
            "01/07/2025,-1000.00,RENT,note2\n",
            encoding="utf-8",
        )
        (box / "one.csv").write_text("01/08/2025,-12.50,CORNER CAFE\n", encoding="utf-8")
        info3, header3, rows3 = inbox.read_table(box / "three.csv")
        self.assertFalse(info3["header"])
        self.assertEqual(len(rows3), 3)
        self.assertEqual(header3, ["col1", "col2", "col3", "col4"])
        info1, header1, rows1 = inbox.read_table(box / "one.csv")
        self.assertFalse(info1["header"])
        self.assertEqual(len(rows1), 1)
        self.assertEqual(header1, ["col1", "col2", "col3"])
        # Explicit header=False with day-first hyphenated dates and integer amounts keeps every row
        (box / "dayfirst.csv").write_text(
            "05-01-2025,-1000,RENT\n"
            "06-01-2025,1000,PAYROLL,note\n",
            encoding="utf-8",
        )
        _, _, rows_df = inbox.read_table(box / "dayfirst.csv", has_header=False)
        self.assertEqual(len(rows_df), 2)
        # Bank of America-style summary preamble parses cleanly without false data-row rejection
        (box / "boa.csv").write_text(
            "Description,,Summary Amt.\n"
            "Beginning balance as of 01/01/2025,,1000.00\n"
            "Total credits,,500.00\n"
            "Ending balance as of 12/31/2025,,1400.00\n"
            "\n"
            "Date,Description,Amount,Running Bal.\n"
            "01/05/2025,GROCER,-100.00,900.00\n"
            "01/06/2025,CAFE,-10.00,890.00\n"
            "01/07/2025,FUEL,-40.00,850.00\n"
            "01/08/2025,PAYROLL,500.00,1350.00\n"
            "01/09/2025,BOOKSHOP,-20.00,1330.00\n",
            encoding="utf-8",
        )
        info_boa, header_boa, rows_boa = inbox.read_table(box / "boa.csv")
        self.assertTrue(info_boa["header"])
        self.assertEqual(header_boa, ["Date", "Description", "Amount", "Running Bal."])
        self.assertEqual(len(rows_boa), 5)

    def test_rmd_qcd_counts_rollover_excluded_and_year_end_in_transit_is_unverified(self):
        # 1. QCD charity gift counts; Dec 31 rollover to pretax (with Jan 2 leg) and mismatched pair amount do NOT
        rmd_home = self.tmp / "rmd_cases"
        self.assertEqual(run("init", "--year", "2025", "--retirement", "--home", rmd_home)[0], 0)
        state = json.loads((rmd_home / "state.json").read_text(encoding="utf-8"))
        state["modules"]["health_check"] = True
        (rmd_home / "state.json").write_text(json.dumps(state), encoding="utf-8")
        write_csv(rmd_home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "ira_a", "label": "IRA A", "scope": "household", "tracking": "valued", "note": ""},
            {"account": "ira_b", "label": "IRA B", "scope": "household", "tracking": "valued", "note": ""},
            {"account": "chk_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
        ])
        write_csv(rmd_home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "ira_a", "owner": "A", "kind": "pretax", "currency": "USD", "value": "50000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_a", "owner": "A", "kind": "pretax", "currency": "USD", "value": "43000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2024-12-31", "account": "ira_b", "owner": "A", "kind": "pretax", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_b", "owner": "A", "kind": "pretax", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2024-12-31", "account": "chk_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "1000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "chk_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "1000.00", "standing": "Observed", "source": "Stmt"},
        ])
        write_csv(rmd_home / "data/facts.csv", SCHEMAS["facts"], [
            {"key": "rmd_required:ira_a", "date": "2025-12-31", "value": "6000.00", "unit": "money", "standing": "Observed", "source": "Custodian"},
        ])
        # $5,000 QCD + $1,000 Dec 31 rollover to ira_b (Jan 2 leg) + $1,000 Dec 30 withdrawal with mismatched $5 Jan 2 leg =>
        # $5,000 confirmed + $1,000 in-transit unconfirmed => Unconfirmed (in transit), Unverified, Insufficient evidence!
        write_csv(rmd_home / "data/transactions.csv", SCHEMAS["transactions"], [
            {"id": "t1", "date": "2025-06-01", "account": "ira_a", "amount": "-5000.00", "currency": "USD",
             "description": "QCD Food Bank", "merchant": "Food Bank", "flow": "spending", "purpose": "Family and giving", "pair": "", "source": "manual:1", "note": ""},
            {"id": "t2", "date": "2025-12-31", "account": "ira_a", "amount": "-1000.00", "currency": "USD",
             "description": "Rollover out", "merchant": "Custodian", "flow": "transfer", "purpose": "", "pair": "roll1", "source": "manual:2", "note": ""},
            {"id": "t3", "date": "2026-01-02", "account": "ira_b", "amount": "1000.00", "currency": "USD",
             "description": "Rollover in", "merchant": "Custodian", "flow": "transfer", "purpose": "", "pair": "roll1", "source": "manual:3", "note": ""},
            {"id": "t4", "date": "2025-12-30", "account": "ira_a", "amount": "-1000.00", "currency": "USD",
             "description": "Late Dec transfer", "merchant": "Custodian", "flow": "transfer", "purpose": "", "pair": "badp", "source": "manual:4", "note": ""},
            {"id": "t5", "date": "2026-01-02", "account": "chk_01", "amount": "5.00", "currency": "USD",
             "description": "Tiny mismatch", "merchant": "Bank", "flow": "transfer", "purpose": "", "pair": "badp", "source": "manual:5", "note": ""},
        ])
        code, out = run("build", "--stage", "3", "--home", rmd_home)
        self.assertEqual(code, 0, out)
        self.assertIn("UNVERIFIED     Required withdrawal", out)
        html = (rmd_home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Unconfirmed (in transit)", html)
        self.assertNotIn("Short by", html)
        data = json.loads(checks.EMBED.search(html).group(1))
        rmd_card = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Required withdrawals"][0]
        self.assertEqual(rmd_card["status"], "Insufficient evidence")

    def test_valued_new_loan_not_mislabeled_as_interest_and_bridge_is_unverified(self):
        home = self.tmp / "loan_ws"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "checking_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "car_01", "label": "Car", "scope": "household", "tracking": "valued", "note": ""},
            {"account": "car_loan", "label": "Car Loan", "scope": "household", "tracking": "valued", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "5000.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "4900.00", "standing": "Matched", "source": "Stmt"},
            {"date": "2024-12-31", "account": "car_01", "owner": "A", "kind": "vehicle", "currency": "USD", "value": "0.00", "standing": "Estimated", "source": "None"},
            {"date": "2025-12-31", "account": "car_01", "owner": "A", "kind": "vehicle", "currency": "USD", "value": "30000.00", "standing": "Estimated", "source": "Bill of sale"},
            {"date": "2024-12-31", "account": "car_loan", "owner": "A", "kind": "loan", "currency": "USD", "value": "0.00", "standing": "Observed", "source": "None"},
            {"date": "2025-12-31", "account": "car_loan", "owner": "A", "kind": "loan", "currency": "USD", "value": "-30000.00", "standing": "Observed", "source": "Loan stmt"},
        ])
        write_csv(home / "data/transactions.csv", SCHEMAS["transactions"], [
            {"id": "t1", "date": "2025-05-01", "account": "checking_01", "amount": "-100.00", "currency": "USD",
             "description": "Fuel", "merchant": "Gas", "flow": "spending", "purpose": "Auto", "pair": "", "source": "manual:1", "note": ""},
        ])
        code, out = run("build", "--stage", "2", "--home", home)
        self.assertEqual(code, 0, out)
        html = (home / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("Loan interest and fees", html)
        self.assertIn("Loan balance change, not itemized", html)
        audit = json.loads((home / "audit.json").read_text(encoding="utf-8"))
        bridge = [c for c in audit["checks"] if c["id"] == "bridge"][0]
        self.assertEqual(bridge["status"], "Unverified")

    def test_holdings_coverage_ignores_cash_flags_broad_stocks_and_qualifies_partial(self):
        home = self.tmp / "hold_ws"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        state = json.loads((home / "state.json").read_text(encoding="utf-8"))
        state["modules"]["health_check"] = True
        (home / "state.json").write_text(json.dumps(state), encoding="utf-8")
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "checking_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "ira_01", "label": "IRA", "scope": "household", "tracking": "valued", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "10100.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2024-12-31", "account": "ira_01", "owner": "A", "kind": "pretax", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_01", "owner": "A", "kind": "pretax", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
        ])
        write_csv(home / "data/transactions.csv", SCHEMAS["transactions"], [
            {"id": "t1", "date": "2025-05-01", "account": "checking_01", "amount": "-100.00", "currency": "USD",
             "description": "Grocer", "merchant": "Grocer", "flow": "spending", "purpose": "Food", "pair": "", "source": "manual:1", "note": ""},
        ])
        # Case A: $10k checking holding alongside undocumented $10k IRA must NOT count as 100% coverage
        write_csv(home / "data/holdings.csv", SCHEMAS["holdings"], [
            {"date": "2025-12-31", "account": "checking_01", "holding": "Cash", "asset_class": "Cash", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
        ])
        code, out = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 0, out)
        data = json.loads(checks.EMBED.search((home / "index.html").read_text(encoding="utf-8")).group(1))
        conc = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Eggs in one basket"][0]
        self.assertEqual(conc["status"], "Insufficient evidence")

        # Case B: Single company labeled broadly as "Stocks" must NOT get "On track"
        write_csv(home / "data/holdings.csv", SCHEMAS["holdings"], [
            {"date": "2025-12-31", "account": "ira_01", "holding": "Acme Corp", "asset_class": "Stocks", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
        ])
        code, out = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 0, out)
        data = json.loads(checks.EMBED.search((home / "index.html").read_text(encoding="utf-8")).group(1))
        conc = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Eggs in one basket"][0]
        self.assertEqual(conc["status"], "Insufficient evidence")

        # Case C: 90% coverage still marks concentration Insufficient evidence and qualifies largest-holding prose
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "checking_01", "label": "Checking", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "ira_01", "label": "IRA 1", "scope": "household", "tracking": "valued", "note": ""},
            {"account": "ira_02", "label": "IRA 2", "scope": "household", "tracking": "valued", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2024-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "10100.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "checking_01", "owner": "A", "kind": "cash", "currency": "USD", "value": "10000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2024-12-31", "account": "ira_01", "owner": "A", "kind": "pretax", "currency": "USD", "value": "9000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_01", "owner": "A", "kind": "pretax", "currency": "USD", "value": "9000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2024-12-31", "account": "ira_02", "owner": "A", "kind": "pretax", "currency": "USD", "value": "1000.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_02", "owner": "A", "kind": "pretax", "currency": "USD", "value": "1000.00", "standing": "Observed", "source": "Stmt"},
        ])
        write_csv(home / "data/holdings.csv", SCHEMAS["holdings"], [
            {"date": "2025-12-31", "account": "ira_01", "holding": "Total Market Fund", "asset_class": "Stock funds", "value": "8500.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "ira_01", "holding": "Acme Corp", "asset_class": "Single company stock", "value": "500.00", "standing": "Observed", "source": "Stmt"},
        ])
        code, out = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 0, out)
        html = (home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Among the 90.0% of investments listed in holdings", html)
        data = json.loads(checks.EMBED.search(html).group(1))
        conc = [i for i in data["charts"]["health"]["data"]["items"] if i["area"] == "Eggs in one basket"][0]
        self.assertEqual(conc["status"], "Insufficient evidence")

    def test_offline_failure_preserves_last_good_report_and_draft_blocks_privacy(self):
        home = self.copy_example()
        good_html = (home / "index.html").read_text(encoding="utf-8")
        # 1. URL in account label fails offline check BEFORE overwriting index.html
        acct_path = home / "data/accounts.csv"
        fields, rows = read_csv(acct_path)
        rows[0]["label"] = "Checking https://example.test"
        write_csv(acct_path, fields, rows)
        code, out = run("build", "--stage", "3", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("OFFLINE" if "OFFLINE" in out else "network", out.lower())
        self.assertEqual((home / "index.html").read_text(encoding="utf-8"), good_html)

        # 2. Sensitive number in title cannot be bypassed even with --draft
        home2 = self.copy_example("ex2")
        good_html2 = (home2 / "index.html").read_text(encoding="utf-8")
        state = json.loads((home2 / "state.json").read_text(encoding="utf-8"))
        state["title"] = "Review ACCT 9876543210"
        (home2 / "state.json").write_text(json.dumps(state), encoding="utf-8")
        code, out = run("build", "--draft", "--home", home2)
        self.assertEqual(code, 1)
        self.assertIn("cannot be bypassed with --draft", out)
        self.assertEqual((home2 / "index.html").read_text(encoding="utf-8"), good_html2)

    def test_spot_check_slug_collision_changed_question_and_retired_answer_archive(self):
        # 1. Colliding account slugs are rejected
        home = self.tmp / "slugs"
        self.assertEqual(run("init", "--year", "2025", "--home", home)[0], 0)
        write_csv(home / "data/accounts.csv", SCHEMAS["accounts"], [
            {"account": "main-a", "label": "Main A", "scope": "household", "tracking": "transactions", "note": ""},
            {"account": "main_a", "label": "Main A2", "scope": "household", "tracking": "transactions", "note": ""},
        ])
        write_csv(home / "data/balances.csv", SCHEMAS["balances"], [
            {"date": "2025-12-31", "account": "main-a", "owner": "A", "kind": "cash", "currency": "USD", "value": "100.00", "standing": "Observed", "source": "Stmt"},
            {"date": "2025-12-31", "account": "main_a", "owner": "A", "kind": "cash", "currency": "USD", "value": "200.00", "standing": "Observed", "source": "Stmt"},
        ])
        code, out = run("check", "--home", home)
        self.assertEqual(code, 1)
        self.assertIn("same slug", out)

        # 2. Changing largest payment merchant/date with same amount invalidates answer & archives old answer
        ex = self.copy_example("ex_spot")
        tx_path = ex / "data/transactions.csv"
        fields, rows = read_csv(tx_path)
        for r in rows:
            if r["merchant"] == "Slate and Gable Roofing":
                r["merchant"] = "Different Roofer"
                r["date"] = "2025-07-02"
        write_csv(tx_path, fields, rows)
        # Also remove unpaid tax so next_tax_amount retires and must be archived
        write_csv(ex / "data/taxes.csv", SCHEMAS["taxes"], [])
        code, out = run("audit", "--all", "--home", ex)
        self.assertIn("UNVERIFIED     You looked up five numbers yourself", out)
        arch = ex / "review/spot_check_archive.csv"
        self.assertTrue(arch.exists())
        arch_text = arch.read_text(encoding="utf-8")
        self.assertIn("Slate and Gable Roofing", arch_text)
        self.assertIn("next_tax_amount", arch_text)

        # 3. Duplicate keys in existing spot_check.csv are archived and never silently pass
        ex_dup = self.copy_example("ex_dup_spot")
        spot = ex_dup / "review/spot_check.csv"
        sfields, srows = read_csv(spot)
        dup_row = dict(srows[0], answer="111.00", note="Earlier conflicting lookup")
        write_csv(spot, sfields, [dup_row] + srows)
        self.assertEqual(run("check", "--home", ex_dup)[0], 1)
        code, out = run("audit", "--all", "--home", ex_dup)
        self.assertIn("UNVERIFIED     You looked up five numbers yourself", out)
        self.assertIn("Earlier conflicting lookup", (ex_dup / "review/spot_check_archive.csv").read_text(encoding="utf-8"))

    def test_rollover_refuses_non_empty_destination(self):
        old = self.copy_example()
        dest = self.tmp / "non_empty_dest"
        dest.mkdir()
        keep = dest / "last_year_page.html"
        keep.write_text("precious", encoding="utf-8")
        code, out = run("rollover", "--home", old, "--to", dest)
        self.assertEqual(code, 2)
        self.assertIn("not empty", out)
        self.assertEqual(keep.read_text(encoding="utf-8"), "precious")

    def test_doctor_parent_of_skill_does_not_claim_skill_folder(self):
        lines, ok = workspace.doctor(Workspace(Path.home()))
        self.assertTrue(ok)
        joined = "\n".join(lines)
        self.assertNotIn("This is the skill folder itself", joined)
        self.assertIn("suggest", joined)


if __name__ == "__main__":
    unittest.main()
