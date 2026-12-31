"""A second route to the headline numbers.

This file shares no code with model.py or dataset.py on purpose. It reads the
CSV files itself, with Decimal arithmetic. Spending is worked out twice: by
adding up transactions, and backwards from how balances moved.
"""

import csv
from decimal import Decimal

INVESTED = {"taxable", "pretax", "annuity", "roth", "hsa", "education"}
FIXED = {"property", "vehicle", "other"}


def _rows(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [r for r in csv.DictReader(handle) if any((v or "").strip() for v in r.values() if isinstance(v, str))]


def _amount(text):
    return Decimal(text.replace("$", "").replace("€", "").replace("£", "").replace(",", "").strip())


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
    year = [r for r in _rows(data_dir / "transactions.csv") if opening < r["date"] <= closing]
    if not year or set(start) != set(end):
        return out
    home = [r for r in year if scope[r["account"]] == "household"]

    def total(*flows):
        return sum((_amount(r["amount"]) for r in home if r["flow"] in flows), Decimal(0))
    out["income"] = total("income")
    out["taxes_paid"] = -total("tax")
    out["spending"] = -total("spending", "reimbursement")
    out["transfers_net"] = total("transfer")

    # Backwards: whatever income did not stay in an account, and was not tax or unexplained, was spent.
    stayed = Decimal(0)
    for account in end:
        if scope[account] != "household" or kind[account] in FIXED:
            continue
        if track[account] == "transactions":
            grew = sum((_amount(r["amount"]) for r in year if r["account"] == account and r["flow"] == "valuation"),
                       Decimal(0))
            stayed += end[account] - start[account] - grew
        else:
            stayed += sum((_amount(r["amount"]) for r in year
                           if r["account"] == account and r["flow"] != "valuation"), Decimal(0))
    crossing = {r["pair"] for r in year if r["pair"] and scope[r["account"]] == "business"}
    to_business = -sum((_amount(r["amount"]) for r in home
                        if r["flow"] == "business" or (r["flow"] == "transfer" and r["pair"] in crossing)), Decimal(0))
    out["spending_backwards"] = (out["income"] - out["taxes_paid"] + total("untraced", "unsorted")
                                 - to_business - stayed)
    return out
