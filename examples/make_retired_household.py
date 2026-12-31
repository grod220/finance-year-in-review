#!/usr/bin/env python3
"""Rebuild examples/retired-household from nothing, using the skill's own commands.

Every person, institution, account and amount here is invented. The script plays the bank first
and writes messy downloads to inbox/. It then does what an agent would do, which is to fill in the
small tables and run init, scan, import and build. The answers in review/ come from this script's
own running totals, not from the engine they check.
"""

import argparse
import csv
import io
import json
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "skills" / "finance-year-in-review" / "scripts" / "fyr.py"

LABELS = {
    "checking_01": ("Everyday checking", "Joint", "cash", "household", "transactions"),
    "savings_01": ("Rainy day savings", "Joint", "cash", "household", "transactions"),
    "card_01": ("Tidewater card", "Joint", "card", "household", "transactions"),
    "card_02": ("Fernwood garden card", "Odette", "card", "household", "transactions"),
    "mortgage_01": ("Mortgage", "Joint", "mortgage", "household", "transactions"),
    "ss_01": ("Social Security, Wendell", "Wendell", "clearing", "household", "transactions"),
    "ss_02": ("Social Security, Odette", "Odette", "clearing", "household", "transactions"),
    "pension_01": ("Shipyard pension, Wendell", "Wendell", "clearing", "household", "transactions"),
    "taxable_01": ("Quillstone brokerage", "Joint", "taxable", "household", "valued"),
    "ira_01": ("Wendell's IRA", "Wendell", "pretax", "household", "valued"),
    "ira_02": ("Odette's IRA", "Odette", "pretax", "household", "valued"),
    "plan_01": ("Odette's old workplace plan", "Odette", "pretax", "household", "valued"),
    "roth_01": ("Odette's Roth IRA", "Odette", "roth", "household", "valued"),
    "hsa_01": ("Health savings account", "Wendell", "hsa", "household", "valued"),
    "home_01": ("House on Gull Lane", "Joint", "property", "household", "valued"),
    "car_01": ("Family car", "Joint", "vehicle", "household", "valued"),
    "shop_01": ("Pottery stall account", "Odette", "cash", "business", "transactions"),
}
OPENING = {  # 2023-12-31, in cents
    "checking_01": 1184217, "savings_01": 3650000, "card_01": -112044, "card_02": -6410, "mortgage_01": -5430000,
    "ss_01": 0, "ss_02": 0, "pension_01": 0, "taxable_01": 18840000, "ira_01": 59000000, "ira_02": 13120000,
    "plan_01": 3890000, "roth_01": 4830000, "hsa_01": 1190000, "home_01": 43200000, "car_01": 2250000, "shop_01": 148000,
}
GROWTH = {
    2024: {"taxable_01": 2114035, "ira_01": 4521000, "ira_02": 1102050, "plan_01": 230000, "roth_01": 418820,
           "hsa_01": 24110, "home_01": 1800000, "car_01": -270000},
    2025: {"taxable_01": 1938012, "ira_01": 5291466, "ira_02": 1284030, "plan_01": 75000, "roth_01": 612075,
           "hsa_01": 21035, "home_01": 1300000, "car_01": -220000},
}
OLDER = {  # year-end balances from the household's old binder, whole dollars
    "2021-12-31": [9800, 41000, -1400, 0, -69900, 0, 0, 0, 196000, 648000, 128500, 39800, 47200, 12600, 388000, 27800, 900],
    "2022-12-31": [12100, 38200, -980, -120, -62300, 0, 0, 0, 163500, 541000, 113900, 34100, 41000, 12100, 415000, 25000, 1210],
}


class Wobble:
    """A tiny number generator, so the example is identical on every Python version."""

    def __init__(self, seed):
        self.state = seed

    def between(self, low, high):
        self.state = (self.state * 1103515245 + 12345) % 2147483648
        return low + (self.state >> 8) % (high - low + 1)


class Bank:
    def __init__(self):
        self.rows = defaultdict(list)       # account -> (date, cents, description)
        self.truth = defaultdict(int)       # (year, tag) -> cents
        self.wobble = Wobble(20251)

    def post(self, account, when, cents, words, tag=None):
        self.rows[account].append((when, cents, words))
        if tag:
            self.truth[(when.year, tag)] += cents

    def balance(self, account, when):
        grown = sum(GROWTH[y].get(account, 0) for y in GROWTH if date(y, 12, 31) <= when)
        return OPENING[account] + grown + sum(c for d, c, _ in self.rows[account] if d <= when)


def live(bank):
    w = bank.wobble.between
    for year in (2024, 2025):
        later = year == 2025
        benefit, spouse, premium = (261000, 138500, 18500) if later else (254600, 135100, 17470)
        for month in range(1, 13):
            d = lambda day: date(year, month, day)
            for account, gross, day, held, name in (("ss_01", benefit, 14, premium, "SSA TREAS 310 XXSOC SEC W"),
                                                    ("ss_02", spouse, 21, premium, "SSA TREAS 310 XXSOC SEC O"),
                                                    ("pension_01", 145000, 1, 0, "KESTREL SHIPYARD PENSION")):
                tax = gross // 10
                net = gross - tax - held
                bank.post(account, d(day), gross, "gross", "income")
                bank.post(account, d(day), -tax, "tax", "tax")
                if held:
                    bank.post(account, d(day), -held, "premium", "spending")
                bank.post(account, d(day), -net, "net")
                bank.post("checking_01", d(day), net, name)
            interest = -bank.balance("mortgage_01", d(1)) * 31 // 12000
            bank.post("mortgage_01", d(1), -interest, "Interest charged", "spending")
            bank.post("checking_01", d(3), -78000, "MEADOWBANK HOME LOAN PAYMENT")
            bank.post("mortgage_01", d(3), 78000, "Payment received")
            bank.post("checking_01", d(5), -(41200 if later else 39600), "BRAMBLE MUTUAL MEDIGAP AND RX", "spending")
            bank.post("checking_01", d(9), -w(9800, 17900), "HARBORVIEW ELECTRIC", "spending")
            bank.post("checking_01", d(11), -w(4200, 14800), "NORTHSHORE GAS UTILITY", "spending")
            bank.post("checking_01", d(12), -15000, "HARBOR FOOD PANTRY GIFT", "spending")
            earned = bank.balance("savings_01", d(1)) * 33 // 12000
            bank.post("savings_01", date(year, month, 28), earned, "INTEREST PAID", "income")
            if month % 3 == 0:
                bank.post("checking_01", d(15), -w(11200, 14600), "GULL BAY WATER DISTRICT", "spending")
                bank.post("checking_01", d(18), 30000, "TRANSFER FROM POTTERY STALL", "from_business")
                bank.post("shop_01", d(18), -30000, "TRANSFER TO OWNER")
            if month in (1, 4, 6, 9):
                bank.post("checking_01", d(15), -(60000 if later else 55000), "US TREASURY ESTIMATED TAX", "tax")
            if month in (2, 5, 8, 10, 12):
                bank.post("checking_01", d(16), -20000, "ATM WITHDRAWAL GULL BAY", "untraced")
            if month in (5, 11):
                bank.post("checking_01", d(28), -(249000 if later else 241500), "PELICAN COUNTY PROPERTY TAX", "spending")
            if month in (3, 9):
                bank.post("checking_01", d(7), -(66000 if later else 61800), "LANTERN AUTO INSURANCE", "spending")

            # The main card.
            first = d(1)
            last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
            for day in range(2 + w(0, 2), last + 1, 5):
                shop = ("COPPERKETTLE MARKET 0417", "GREEN GABLE GROCER")[w(0, 1)]
                bank.post("card_01", d(day), -w(9400, 21900), shop, "spending")
            for day in range(4, last + 1, 6):
                place = ("THE SALTED OAR", "MARIGOLD CAFE", "PIER NINE CHOWDER")[w(0, 2)]
                bank.post("card_01", d(day), -w(1900, 6400), place, "spending")
            for day in (8, 22):
                bank.post("card_01", d(day), -w(3300, 5200), "BEACON FUEL STOP", "spending")
            bank.post("checking_01", d(23), -32500, "COLLEGE FUND GIFT, GRANDCHILDREN", "spending")
            bank.post("card_01", d(6), -6500, "SKYLARK INTERNET", "spending")
            bank.post("card_01", d(10), -1899, "PINEGROVE STREAMING", "spending")
            bank.post("card_01", d(13), -w(1400, 5200), "WILLOW PHARMACY", "spending")
            bank.post("card_01", d(17), -w(2500, 9800), "LOOM AND LANTERN CRAFTS", "spending")
            if not later:
                if month == 10:
                    bank.post("checking_01", d(17), -962000, "HEARTH AND SILL WINDOWS", "spending")
                if month == 5:
                    bank.post("card_01", d(19), -214000, "CEDAR PASS LODGE", "spending")
                    bank.post("card_01", d(3), -76400, "BLUE HERON AIR", "spending")
            else:
                if month == 4:
                    bank.post("card_01", d(23), -124000, "BLUE HERON AIR", "spending")
                if month == 3:
                    bank.post("card_01", d(18), -386000, "SOUNDING BOARD HEARING CARE", "spending")
                if month == 6:
                    bank.post("card_01", d(11), -648000, "STARLING RIVER CRUISES", "spending")
                if month == 7:
                    bank.post("card_01", d(2), 12000, "BLUE HERON AIR REFUND", "spending")
                if month == 9:
                    bank.post("card_01", d(24), -8420, "KILN AND CLAY SUPPLY CO", "to_business")
                if month == 10:
                    bank.post("card_01", d(8), -285000, "BRIARWOOD DENTAL GROUP", "spending")
                if month == 11:
                    bank.post("card_01", d(18), -14300, "ZPAY*NRDLND 22", "unsorted")
                    bank.post("card_01", d(20), -8640, "SQ *KTL 8841 BAY", "unsorted")
            owed = -bank.balance("card_01", d(20))
            bank.post("checking_01", d(25), -owed, "TIDEWATER CARD AUTOPAY")
            bank.post("card_01", d(26), owed, "AUTOPAY PAYMENT - THANK YOU")

            # The garden store card.
            if 3 <= month <= 10:
                bank.post("card_02", d(9), -w(3800, 11800), "FERNWOOD GARDEN CENTER", "spending")
            owed = -bank.balance("card_02", d(15))
            if owed > 0:
                bank.post("checking_01", d(19), -owed, "FERNWOOD CARD PAYMENT")
                bank.post("card_02", d(20), owed, "PAYMENT RECEIVED")

            # The pottery stall.
            bank.post("shop_01", d(24), w(18000, 46000), "MARKET STALL TAKINGS")
            if month % 2:
                bank.post("shop_01", d(10), -w(6000, 14000), "KILN AND CLAY SUPPLY CO")

        bank.post("checking_01", date(year, 2, 4), -(174000 if later else 158500), "LANTERN HOME INSURANCE", "spending")
        bank.post("checking_01", date(year, 4, 14), -(87400 if later else 61200), "US TREASURY TAX PAYMENT", "tax")
        bank.post("checking_01", date(year, 4, 29), 21200 if later else 8800, "STATE TAX REFUND", "tax")
    y = 2024
    bank.post("ira_01", date(y, 12, 4), -2088000, "DISTRIBUTION TO BANK")
    bank.post("ira_01", date(y, 12, 4), -232000, "FEDERAL TAX WITHHELD", "tax")
    bank.post("checking_01", date(y, 12, 5), 2088000, "QUILLSTONE IRA DISTRIBUTION")
    y = 2025
    bank.post("ira_01", date(y, 6, 10), -1125000, "DISTRIBUTION TO BANK")
    bank.post("ira_01", date(y, 6, 10), -125000, "FEDERAL TAX WITHHELD", "tax")
    bank.post("checking_01", date(y, 6, 11), 1125000, "QUILLSTONE IRA DISTRIBUTION")
    bank.post("ira_01", date(y, 12, 3), -1125000, "DISTRIBUTION TO BROKERAGE")
    bank.post("ira_01", date(y, 12, 3), -125000, "FEDERAL TAX WITHHELD", "tax")
    bank.post("taxable_01", date(y, 12, 3), 1125000, "from ira_01")
    left = bank.balance("plan_01", date(y, 1, 1)) + GROWTH[y]["plan_01"]
    bank.post("plan_01", date(y, 3, 12), -left, "to ira_02")
    bank.post("ira_02", date(y, 3, 12), left, "DIRECT ROLLOVER IN")
    bank.post("ira_02", date(y, 11, 6), -1000000, "ROTH CONVERSION OUT")
    bank.post("roth_01", date(y, 11, 6), 1000000, "from ira_02")
    bank.post("checking_01", date(y, 8, 12), 1400000, "QUILLSTONE BROKERAGE TRANSFER")
    bank.post("taxable_01", date(y, 8, 12), -1400000, "to checking_01")
    bank.post("savings_01", date(y, 8, 13), -300000, "TRANSFER TO CHECKING")
    bank.post("checking_01", date(y, 8, 13), 300000, "TRANSFER FROM SAVINGS")
    bank.post("checking_01", date(y, 8, 20), -1180000, "CHECK 1190", "spending")
    bank.post("checking_01", date(y, 10, 22), -64000, "CHECK 1194", "untraced")
    bank.post("checking_01", date(y, 10, 21), 190000, "BRIARWOOD HSA WITHDRAWAL")
    bank.post("hsa_01", date(y, 10, 21), -190000, "to checking_01")
    bank.post("checking_01", date(y, 11, 14), 64000, "BRAMBLE MUTUAL CLAIM REPAID", "spending")
    for account in bank.rows:
        bank.rows[account].sort(key=lambda r: r[0])


def table(header, rows, before="", bom=False):
    out = io.StringIO()
    out.write(before)
    writer = csv.writer(out, lineterminator="\r\n" if bom else "\n")
    writer.writerow(header)
    writer.writerows(rows)
    return (b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8")


def money(cents):
    return "%s%d.%02d" % ("-" if cents < 0 else "", abs(cents) // 100, abs(cents) % 100)


def downloads(bank, inbox):
    """Files the way banks really hand them over: every one a little different."""
    us, files = "%m/%d/%Y", {}
    pick = lambda a, start, end: [r for r in bank.rows[a] if start <= r[0] <= end]

    def checking(start, end):
        rows = [(d.strftime(us), "Posted", t, money(c), money(bank.balance("checking_01", d))) for d, c, t in pick("checking_01", start, end)]
        return table(["Posted Date", "Status", "Description", "Amount", "Balance"], rows,
                     "Harbor Lantern Credit Union\r\nAccount ending 0001\r\n\r\n", True)
    files["HLCU_checking_2024.csv"] = checking(date(2024, 1, 1), date(2024, 12, 31))
    files["HLCU_checking_Jan-Jul_2025.csv"] = checking(date(2025, 1, 1), date(2025, 7, 31))
    files["HLCU_checking_Jul-Dec_2025.csv"] = checking(date(2025, 7, 1), date(2025, 12, 31))
    files["HLCU_savings.csv"] = table(["Date", "Description", "Amount"], [
        (d.isoformat(), t, "$" + money(c) if c > 0 else "($%s)" % money(-c)) for d, c, t in bank.rows["savings_01"]])

    def card(year):
        rows = [((d - timedelta(days=1)).strftime(us), d.strftime(us), "Posted", t, money(-c) if c < 0 else "", money(c) if c > 0 else "")
                for d, c, t in pick("card_01", date(year, 1, 1), date(year, 12, 31))]
        if year == 2025:
            rows.append(("12/31/2025", "12/31/2025", "Pending", "MARIGOLD CAFE", "31.20", ""))
        return table(["Transaction Date", "Post Date", "Status", "Description", "Debit", "Credit"], rows)
    files["tidewater_2024.csv"], files["tidewater_2025.csv"] = card(2024), card(2025)
    files["tidewater_2025 (1).csv"] = files["tidewater_2025.csv"]
    # This store shows purchases as positive and only offers the current year.
    files["fernwood_activity.csv"] = table(["Date", "Merchant", "Amount"], [
        (d.strftime(us), t, money(-c)) for d, c, t in pick("card_02", date(2025, 1, 1), date(2025, 12, 31))])
    files["meadowbank_loan.csv"] = table(["Effective Date", "Activity", "Change to amount owed"], [
        (d.isoformat(), t, money(-c)) for d, c, t in bank.rows["mortgage_01"]])
    for account, name in (("ss_01", "ssa_wendell"), ("ss_02", "ssa_odette"), ("pension_01", "kestrel_pension")):
        days = defaultdict(dict)
        for d, c, t in bank.rows[account]:
            days[d][t] = c
        if account == "pension_01":
            files[name + ".csv"] = table(["Pay Date", "Gross", "Federal Tax", "Net Paid"], [
                (d.isoformat(), money(v["gross"]), money(-v["tax"]), money(-v["net"])) for d, v in sorted(days.items())])
        else:
            files[name + ".csv"] = table(["Payment Date", "Benefit Before Deductions", "Medicare Part B", "Federal Tax", "Deposited"], [
                (d.isoformat(), money(v["gross"]), money(-v["premium"]), money(-v["tax"]), money(-v["net"]))
                for d, v in sorted(days.items())])
    for account in ("ira_01", "ira_02"):
        files["quillstone_%s.csv" % account] = table(["Trade Date", "Activity", "Amount"], [
            (d.isoformat(), t, money(c)) for d, c, t in bank.rows[account]])
    files["pottery_stall_checking.csv"] = table(["Date", "Description", "Amount"], [
        (d.isoformat(), t, money(c)) for d, c, t in bank.rows["shop_01"]])
    inbox.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (inbox / name).write_bytes(content)


# ---------------------------------------------------------------- the agent's part

BENEFIT_LEGS = [
    {"column": "Benefit Before Deductions", "sign": 1, "label": "Social Security gross benefit"},
    {"column": "Medicare Part B", "sign": -1, "label": "Medicare Part B premium"},
    {"column": "Federal Tax", "sign": -1, "label": "Federal tax withheld"},
    {"column": "Deposited", "sign": -1, "label": "Net benefit deposited"},
]
PENSION_LEGS = [
    {"column": "Gross", "sign": 1, "label": "Pension gross"},
    {"column": "Federal Tax", "sign": -1, "label": "Federal tax withheld"},
    {"column": "Net Paid", "sign": -1, "label": "Net pension deposited"},
]


def imports():
    def entry(file, account, when, fmt, words, **more):
        return dict({"file": file, "account": account, "date": when, "date_format": fmt, "description": words}, **more)
    us, iso = "%m/%d/%Y", "%Y-%m-%d"
    bank = [entry("HLCU_checking_%s.csv" % n, "checking_01", "Posted Date", us, ["Description"], amount="Amount", sign="as_is")
            for n in ("2024", "Jan-Jul_2025", "Jul-Dec_2025")]
    card = [entry("tidewater_%d.csv" % y, "card_01", "Post Date", us, ["Description"], debit="Debit", credit="Credit",
                  skip_if={"Status": ["Pending"]}) for y in (2024, 2025)]
    return {"files": bank + card + [
        {"file": "tidewater_2025 (1).csv", "ignore": True},
        entry("HLCU_savings.csv", "savings_01", "Date", iso, ["Description"], amount="Amount", sign="as_is"),
        entry("fernwood_activity.csv", "card_02", "Date", us, ["Merchant"], amount="Amount", sign="flip"),
        entry("meadowbank_loan.csv", "mortgage_01", "Effective Date", iso, ["Activity"], amount="Change to amount owed", sign="flip"),
        entry("ssa_wendell.csv", "ss_01", "Payment Date", iso, [], legs=BENEFIT_LEGS),
        entry("ssa_odette.csv", "ss_02", "Payment Date", iso, [], legs=BENEFIT_LEGS),
        entry("kestrel_pension.csv", "pension_01", "Pay Date", iso, [], legs=PENSION_LEGS),
        entry("quillstone_ira_01.csv", "ira_01", "Trade Date", iso, ["Activity"], amount="Amount", sign="as_is"),
        entry("quillstone_ira_02.csv", "ira_02", "Trade Date", iso, ["Activity"], amount="Amount", sign="as_is"),
        entry("pottery_stall_checking.csv", "shop_01", "Date", iso, ["Description"], amount="Amount", sign="as_is"),
    ]}


# pattern, account, sign, flow, purpose, merchant, counter, note
RULES = [
    ("CHECK 1190", "checking_01", "", "spending", "Home", "Slate and Gable Roofing", "", "New roof. Odette checked the stub"),
    ("CHECK 1194", "checking_01", "", "untraced", "", "Check 1194", "", "Nobody remembers this one"),
    ("ATM WITHDRAWAL", "", "", "untraced", "", "Cash machine", "", ""),
    ("gross", "ss_01", "+", "income", "Social Security", "Social Security", "", ""),
    ("gross", "ss_02", "+", "income", "Social Security", "Social Security", "", ""),
    ("Pension gross", "pension_01", "+", "income", "Pension", "Kestrel Shipyard Pension", "", ""),
    ("Medicare Part B", "", "", "spending", "Health", "Medicare Part B", "", "Held back from the benefit"),
    ("Federal tax withheld", "", "", "tax", "", "Federal tax withheld", "", ""),
    ("Net benefit deposited", "", "", "transfer", "", "", "checking_01", ""),
    ("Net pension deposited", "", "", "transfer", "", "", "checking_01", ""),
    ("SSA TREAS", "checking_01", "+", "transfer", "", "", "", ""),
    ("KESTREL SHIPYARD", "checking_01", "+", "transfer", "", "", "pension_01", ""),
    ("STATE TAX REFUND", "", "+", "tax", "", "State tax refund", "", ""),
    ("US TREASURY", "", "-", "tax", "", "US Treasury", "", ""),
    ("DISTRIBUTION TO BANK", "ira_01", "-", "transfer", "", "", "checking_01", ""),
    ("DISTRIBUTION TO BROKERAGE", "ira_01", "-", "transfer", "", "", "taxable_01", "Required withdrawal moved, not spent"),
    ("QUILLSTONE IRA DISTRIBUTION", "checking_01", "+", "transfer", "", "", "ira_01", ""),
    ("QUILLSTONE BROKERAGE", "checking_01", "+", "transfer", "", "", "taxable_01", ""),
    ("DIRECT ROLLOVER IN", "ira_02", "+", "transfer", "", "", "plan_01", "Form 1099-R, code G"),
    ("ROTH CONVERSION OUT", "ira_02", "-", "transfer", "", "", "roth_01", "Taxable, but still ours"),
    ("HSA WITHDRAWAL", "checking_01", "+", "transfer", "", "", "hsa_01", "Our own money, not a repayment"),
    ("CLAIM REPAID", "checking_01", "+", "reimbursement", "Health", "Briarwood Dental Group", "", "Insurer paid part of the dental bill"),
    ("TRANSFER FROM SAVINGS", "", "+", "transfer", "", "", "savings_01", ""),
    ("TRANSFER TO CHECKING", "", "-", "transfer", "", "", "checking_01", ""),
    ("POTTERY STALL", "checking_01", "+", "transfer", "", "", "shop_01", "Owner's draw"),
    ("TRANSFER TO OWNER", "shop_01", "-", "transfer", "", "", "checking_01", ""),
    ("TAKINGS", "shop_01", "+", "income", "Stall sales", "Market stall", "", ""),
    ("KILN AND CLAY", "shop_01", "-", "spending", "Stall supplies", "Kiln and Clay Supply", "", ""),
    ("KILN AND CLAY", "card_01", "-", "business", "", "Kiln and Clay Supply", "", "Bought for the stall on the family card"),
    ("TIDEWATER CARD", "checking_01", "-", "transfer", "", "", "card_01", ""),
    ("AUTOPAY PAYMENT", "card_01", "+", "transfer", "", "", "checking_01", ""),
    ("FERNWOOD CARD", "checking_01", "-", "transfer", "", "", "card_02", ""),
    ("PAYMENT RECEIVED", "card_02", "+", "transfer", "", "", "checking_01", ""),
    ("MEADOWBANK", "checking_01", "-", "transfer", "", "", "mortgage_01", ""),
    ("Payment received", "mortgage_01", "+", "transfer", "", "", "checking_01", ""),
    ("Interest charged", "mortgage_01", "-", "spending", "Home", "Mortgage interest", "", ""),
    ("INTEREST PAID", "savings_01", "+", "income", "Interest", "Harbor Lantern", "", ""),
    ("MEDIGAP", "", "", "spending", "Health", "Bramble Mutual", "", ""),
    ("WILLOW PHARMACY", "", "", "spending", "Health", "Willow Pharmacy", "", ""),
    ("BRIARWOOD DENTAL", "", "", "spending", "Health", "Briarwood Dental Group", "", ""),
    ("HARBORVIEW ELECTRIC", "", "", "spending", "Home", "Harborview Electric", "", ""),
    ("NORTHSHORE GAS", "", "", "spending", "Home", "Northshore Gas", "", ""),
    ("GULL BAY WATER", "", "", "spending", "Home", "Gull Bay Water", "", ""),
    ("PROPERTY TAX", "", "", "spending", "Home", "Pelican County property tax", "", ""),
    ("SKYLARK", "", "", "spending", "Home", "Skylark Internet", "", ""),
    ("FERNWOOD GARDEN", "card_02", "", "spending", "Home", "Fernwood Garden Center", "", ""),
    ("LANTERN HOME INSURANCE", "", "", "spending", "Insurance", "Lantern Insurance", "", ""),
    ("LANTERN AUTO INSURANCE", "", "", "spending", "Insurance", "Lantern Insurance", "", ""),
    ("SOUNDING BOARD", "", "", "spending", "Health", "Sounding Board Hearing Care", "", "Hearing aids"),
    ("HEARTH AND SILL", "", "", "spending", "Home", "Hearth and Sill Windows", "", ""),
    ("COLLEGE FUND GIFT", "", "", "spending", "Family and giving", "College gifts for grandchildren", "", "Given away, so it is spending"),
    ("FOOD PANTRY", "", "", "spending", "Family and giving", "Harbor Food Pantry", "", ""),
    ("COPPERKETTLE", "", "", "spending", "Food", "Copperkettle Market", "", ""),
    ("GREEN GABLE", "", "", "spending", "Food", "Green Gable Grocer", "", ""),
    ("SALTED OAR", "", "", "spending", "Food", "The Salted Oar", "", ""),
    ("MARIGOLD", "", "", "spending", "Food", "Marigold Cafe", "", ""),
    ("PIER NINE", "", "", "spending", "Food", "Pier Nine Chowder", "", ""),
    ("BEACON FUEL", "", "", "spending", "Car", "Beacon Fuel Stop", "", ""),
    ("PINEGROVE", "", "", "spending", "Fun and hobbies", "Pinegrove Streaming", "", ""),
    ("LOOM AND LANTERN", "", "", "spending", "Fun and hobbies", "Loom and Lantern Crafts", "", ""),
    ("CEDAR PASS", "", "", "spending", "Travel", "Cedar Pass Lodge", "", ""),
    ("BLUE HERON", "", "", "spending", "Travel", "Blue Heron Air", "", "Refunds come off this total"),
    ("STARLING RIVER", "", "", "spending", "Travel", "Starling River Cruises", "", "Fiftieth anniversary"),
]


def put(path, header, rows):
    path.write_bytes(table(header, rows))


def agent_tables(bank, data):
    put(data / "accounts.csv", ["account", "label", "scope", "tracking", "note"],
        [(a, v[0], v[3], v[4], "") for a, v in LABELS.items()])
    rows = []
    source = {"home_01": ("Estimated", "Three recent sales on nearby streets"), "car_01": ("Estimated", "Used-car price guide")}
    for when, values in OLDER.items():
        for a, dollars in zip(LABELS, values):
            standing = "Rough" if a in ("home_01", "car_01") else "Observed"
            rows.append((when, a, LABELS[a][1], LABELS[a][2], "USD", money(dollars * 100), standing, "Blue binder, year-end page"))
    for when in ("2023-12-31", "2024-12-31", "2025-12-31"):
        for a, v in LABELS.items():
            standing, where = source.get(a, ("Observed", "Year-end statement"))
            if v[4] == "transactions":
                standing = "Matched"
            if v[2] == "clearing":
                standing, where = "Calculated", "Every payment is paid out in full"
            rows.append((when, a, v[1], v[2], "USD", money(bank.balance(a, date.fromisoformat(when))), standing, where))
    put(data / "balances.csv", ["date", "account", "owner", "kind", "currency", "value", "standing", "source"], rows)
    put(data / "rules.csv", ["match", "pattern", "account", "sign", "flow", "purpose", "merchant", "counter", "note"],
        [("contains",) + r for r in RULES])
    (data / "imports.json").write_text(json.dumps(imports(), indent=2) + "\n", encoding="utf-8")

    end = "2025-12-31"
    need = bank.balance("ira_01", date(2024, 12, 31)) * 10 // 246
    facts = [("market_change:" + a, end, money(GROWTH[2025][a]), "money", "Observed", "Year-end statement, change in value", "")
             for a in ("taxable_01", "ira_01", "ira_02", "roth_01")]
    facts += [("rmd_required:ira_01", end, money(need), "money", "Observed", "Letter from Quillstone, January 2025", "Wendell is 75"),
              ("rmd_factor:ira_01", end, "24.6", "number", "Observed", "IRS Publication 590-B, Uniform Lifetime Table, age 75", ""),
              ("survivor_pct:pension_01", end, "50", "pct", "Observed", "Pension award letter", "Half continues to Odette"),
              ("survivor_spending_pct", end, "80", "pct", "Estimated", "Our own guess at the kitchen table", "")]
    put(data / "facts.csv", ["key", "date", "value", "unit", "standing", "source", "note"], facts)
    put(data / "taxes.csv", ["due", "payee", "description", "amount", "status", "standing", "source"], [
        ("2026-01-15", "US Treasury", "Fourth estimated payment for 2025", "600.00", "unpaid", "Observed", "Estimated tax vouchers"),
        ("2026-04-15", "US Treasury", "Balance expected with the 2025 return", "1150.00", "unpaid", "Estimated", "Last year's return, adjusted"),
        ("2026-04-15", "State revenue office", "Balance expected with the 2025 return", "140.00", "unpaid", "Estimated", "Last year's return, adjusted")])

    close = date(2025, 12, 31)
    split = {"taxable_01": [("Tallgrass Utilities shares", "Single company stock", 65), ("Quillstone Total Stock Fund", "Stock funds", 25), ("Quillstone Settlement Fund", "Cash", 10)],
             "ira_01": [("Quillstone Total Stock Fund", "Stock funds", 48), ("Quillstone Bond Index Fund", "Bond funds", 46), ("Quillstone Settlement Fund", "Cash", 6)],
             "ira_02": [("Quillstone Total Stock Fund", "Stock funds", 55), ("Quillstone Bond Index Fund", "Bond funds", 45)],
             "roth_01": [("Quillstone Total Stock Fund", "Stock funds", 100)],
             "hsa_01": [("Briarwood cash option", "Cash", 100)]}
    rows = []
    for a, parts in split.items():
        left = bank.balance(a, close)
        for i, (name, group, share) in enumerate(parts):
            v = left if i == len(parts) - 1 else bank.balance(a, close) * share // 100
            left -= v
            rows.append((end, a, name, group, money(v), "Observed", "Year-end statement"))
    put(data / "holdings.csv", ["date", "account", "holding", "asset_class", "value", "standing", "source"], rows)


STORY = """  <p>Two things made the year unusual. The new roof cost {{money:paid_slate_and_gable_roofing}}, and our anniversary cruise cost {{money:paid_starling_river_cruises}}. Neither should happen again next year.</p>
"""
SOURCE_NOTE = """  <p>We took {{money:withdrawal_beyond_need}} more out of the investments than the year needed. It is sitting in checking, or it paid down the mortgage.</p>
"""


def answers(bank, review):
    """Fill the question sheets from the script's own books."""
    end, t = date(2025, 12, 31), lambda tag: bank.truth[(2025, tag)]
    household = [a for a in LABELS if LABELS[a][3] == "household"]
    invested = [a for a in household if LABELS[a][2] in ("taxable", "pretax", "roth", "hsa")]
    book = {
        "net_worth": sum(bank.balance(a, end) for a in LABELS),
        "debts": -sum(bank.balance(a, end) for a in LABELS if LABELS[a][2] in ("card", "mortgage")),
        "income": t("income"), "spending": -t("spending"), "taxes_paid": -t("tax"),
        "portfolio_withdrawal": -sum(c for a in invested for d, c, _ in bank.rows[a] if d.year == 2025),
        "ss_gross": sum(c for a in ("ss_01", "ss_02") for d, c, x in bank.rows[a] if d.year == 2025 and x == "gross"),
        "largest_payment": 1180000, "next_tax_amount": 60000,
    }
    for a in LABELS:
        book["balance_" + a] = bank.balance(a, end)
    for name, note in (("spot_check.csv", "Looked up by the fictional household"),
                       ("blind_check.csv", "From the example script's own books")):
        path = review / name
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        put(path, ["key", "question", "answer", "note"], [(r["key"], r["question"], money(book[r["key"]]), note) for r in rows])


MARKER = ".fyr-example-marker"


def build(home, quiet=False, replace=False):
    if home.exists():
        if not replace:
            raise SystemExit("Refusing to overwrite existing folder %s. Pass --replace to regenerate an example folder." % home)
        if any(home.iterdir()) and not (home / MARKER).is_file():
            raise SystemExit("Refusing to delete %s because it does not contain %s (it may hold real files)." % (home, MARKER))
        shutil.rmtree(home)

    def fyr(command, *more):
        done = subprocess.run([sys.executable, str(ENGINE), command, "--home", str(home)] + list(more),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        if not quiet or done.returncode:
            print("$ fyr.py %s %s\n%s" % (command, " ".join(more), done.stdout))
        if done.returncode:
            raise SystemExit("The example stopped at %s." % command)
    bank = Bank()
    live(bank)
    fyr("init", "--year", "2025", "--title", "The Larkspur household", "--retirement")
    downloads(bank, home / "inbox")
    agent_tables(bank, home / "data")
    fyr("scan")
    fyr("build", "--stage", "1")
    state = json.loads((home / "state.json").read_text(encoding="utf-8"))
    state["modules"].update(health_check=True)
    (home / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    fyr("import")
    fyr("build", "--stage", "2")
    page = (home / "page.html").read_text(encoding="utf-8")
    page = page.replace("  {{chart:spent}}\n", STORY + "  {{chart:spent}}\n").replace("  {{table:funding}}\n", SOURCE_NOTE + "  {{table:funding}}\n")
    (home / "page.html").write_text(page, encoding="utf-8")
    fyr("build", "--stage", "3")
    answers(bank, home / "review")
    fyr("audit", "--all")
    # Real folders keep a .gitignore that hides everything. This one is fiction and belongs in the repository.
    (home / ".gitignore").unlink()
    (home / "README.md").write_text(READ_ME, encoding="utf-8")
    (home / MARKER).write_text("Generated fictional example workspace.\n", encoding="utf-8")


READ_ME = """# The Larkspur household

Wendell and Odette Larkspur are invented, and so is every institution, account and amount in this folder. Open `index.html` to see the finished report, then `audit.md` to see how far each part can be trusted.

Useful things to look at.

- `inbox/` has untidy downloads. Two checking files overlap in July, one card file was downloaded twice, one starts with a bank heading, and one store shows purchases as positive numbers.
- `data/` holds the small tables an agent fills in with the household, plus `transactions.csv`, which `import` writes.
- `review/` holds the two question sheets. Their answers come from the running totals in `examples/make_retired_household.py`, not from the engine. In a real folder, a person and a fresh chat fill these in.

Rebuild everything with `python3 examples/make_retired_household.py --replace`.
"""

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--to", default=str(HERE / "retired-household"), help="where to build it")
    parser.add_argument("--replace", action="store_true", help="replace an existing example folder that has a marker")
    args = parser.parse_args()
    build(Path(args.to).resolve(), replace=args.replace)
