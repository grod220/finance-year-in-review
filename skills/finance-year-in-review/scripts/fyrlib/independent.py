"""A second route to the headline numbers.

This file shares no code with model.py or dataset.py on purpose. It reads the
CSV files itself, with Decimal arithmetic. Spending is worked out twice: by
adding up transactions, and backwards from how balances moved.
"""

import csv
from datetime import date
from decimal import Decimal

INVESTED = {"taxable", "pretax", "annuity", "roth", "hsa", "education"}
FIXED = {"property", "vehicle", "other"}
PAIR_DAYS = 7


def _rows(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [r for r in csv.DictReader(handle) if any((v or "").strip() for v in r.values() if isinstance(v, str))]


def _amount(text):
    s = str(text).strip().replace("\u2212", "-").replace(" ", "")
    s = s.replace("$", "").replace("€", "").replace("£", "").replace(",", "")
    neg, signs = False, 0
    if s.startswith("(") and s.endswith(")"):
        neg, s, signs = True, s[1:-1], signs + 1
    if s.endswith("-"):
        neg, s, signs = True, s[:-1], signs + 1
    if s and s[0] in "+-":
        if s[0] == "-":
            neg = True
        s, signs = s[1:], signs + 1
    if signs > 1 or not s:
        raise ValueError("invalid amount: %r" % (text,))
    val = Decimal(s)
    return -val if neg else val


def recompute(data_dir, opening, closing):
    scope = {r["account"]: r["scope"] for r in _rows(data_dir / "accounts.csv")}
    track = {r["account"]: r["tracking"] for r in _rows(data_dir / "accounts.csv")}
    start, end, kind = {}, {}, {}
    for r in _rows(data_dir / "balances.csv"):
        kind[r["account"]] = r["kind"]
        if r["date"] == opening:
            start[r["account"]] = _amount(r["value"])
        if r["date"] == closing:
            end[r["account"]] = _amount(r["value"])
    out = {"net_worth": sum(end.values(), Decimal(0))}
    all_txns = _rows(data_dir / "transactions.csv")
    year = [r for r in all_txns if opening < r["date"] <= closing]
    if not year or set(start) != set(end):
        return out
    home = [r for r in year if scope[r["account"]] == "household"]

    def total(*flows):
        return sum((_amount(r["amount"]) for r in home if r["flow"] in flows), Decimal(0))
    out["income"] = total("income")
    out["taxes_paid"] = -total("tax")
    out["spending"] = -total("spending", "reimbursement")
    out["transfers_net"] = total("transfer")

    # Backwards: whatever income did not stay in an account, and was not tax, transit or unexplained, was spent.
    stayed = Decimal(0)
    for account in end:
        if scope[account] != "household":
            continue
        k = kind[account]
        if k in FIXED:
            # Count actual cash/transfer moves into or out of fixed assets, ignoring pure revaluation.
            stayed += sum((_amount(r["amount"]) for r in year
                           if r["account"] == account and r["flow"] != "valuation"), Decimal(0))
        elif track[account] == "transactions":
            grew = sum((_amount(r["amount"]) for r in year if r["account"] == account and r["flow"] == "valuation"),
                       Decimal(0))
            stayed += end[account] - start[account] - grew
        else:
            stayed += sum((_amount(r["amount"]) for r in year
                           if r["account"] == account and r["flow"] != "valuation"), Decimal(0))
    crossing = {r["pair"] for r in year if r["pair"] and scope[r["account"]] == "business"}
    to_business = -sum((_amount(r["amount"]) for r in home
                        if r["flow"] == "business" or (r["flow"] == "transfer" and r["pair"] in crossing)), Decimal(0))
    # Transfers crossing year-end (payments in transit) do not balance within one calendar year.
    pairs_in_year = {}
    for r in year:
        if r["flow"] == "transfer" and r["pair"]:
            pairs_in_year.setdefault(r["pair"], []).append(r)
    open_d, close_d = date.fromisoformat(opening), date.fromisoformat(closing)
    in_transit = Decimal(0)
    for r in home:
        if r["flow"] != "transfer":
            continue
        grp = pairs_in_year.get(r["pair"], []) if r["pair"] else []
        if len(grp) != 2:
            d = date.fromisoformat(r["date"])
            if abs((d - open_d).days) <= PAIR_DAYS or abs((close_d - d).days) <= PAIR_DAYS:
                in_transit += _amount(r["amount"])
    out["spending_backwards"] = (out["income"] - out["taxes_paid"] + total("untraced", "unsorted")
                                 + in_transit - to_business - stayed)
    return out
