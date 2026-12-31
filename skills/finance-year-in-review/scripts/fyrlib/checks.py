"""Mechanical checks. Each returns Pass, Fail, Unverified, Estimated or Not applicable."""

import json
import re
from collections import Counter, OrderedDict, defaultdict
from datetime import date
from decimal import Decimal

from . import inbox, independent, page
from .common import LONG_NUMBER, SOFT_STANDINGS, SSN, DataError, fmt_money, fmt_pct, has_long_number, parse_money, read_csv, slug, write_csv
from .ledger import PAIR_DAYS
from .dataset import Dataset
from .model import Model

PASS, FAIL, UNVERIFIED, ESTIMATED, NA = "Pass", "Fail", "Unverified", "Estimated", "Not applicable"
TRANSFER_WORDS = re.compile(r"payment|transfer|xfer|autopay|thank you|rollover|conversion", re.I)
REVIEW_FIELDS = ["key", "question", "answer", "note"]


class Results:
    def __init__(self):
        self.items = []

    def add(self, code, title, status, detail, blocking=True):
        self.items.append(OrderedDict(id=code, title=title, status=status, detail=detail,
                                      blocking=blocking and status == FAIL))

    def failed(self, blocking_only=False):
        return [i for i in self.items if i["status"] == FAIL and (i["blocking"] or not blocking_only)]

    def counts(self):
        c = Counter(i["status"] for i in self.items)
        return OrderedDict((s, c[s]) for s in (PASS, FAIL, UNVERIFIED, ESTIMATED, NA))


def listing(messages, most=6):
    text = " ".join(messages[:most])
    return text + (" And %d more." % (len(messages) - most) if len(messages) > most else "")


def run_core(ws):
    """Checks on the data and the numbers. Returns (results, model or None)."""
    out = Results()
    data = Dataset(ws)
    for code, title, good in (("schema", "Every row is readable and complete", "All rows are valid."),
                              ("sign", "Debts are negative and belongings are positive", "All signs are right."),
                              ("currency", "Everything is in one currency", "All amounts are in %s." % data.currency)):
        found = [m for c, m in data.issues if c == code]
        out.add(code, title, FAIL if found else PASS, listing(found) or good)

    missing = [a for a in data.accounts if data.balance(a, data.close) is None]
    out.add("closing_balances", "Every account has a closing balance",
            FAIL if missing or not data.accounts else PASS,
            "No balance on %s for %s." % (data.close, ", ".join(missing)) if missing
            else "Balances are present for %s." % data.close if data.accounts else "No accounts are listed yet.")
    no_open = [a for a in data.accounts if data.balance(a, data.open) is None]
    stage = data.state["stage"]
    if no_open:
        out.add("opening_balances", "Every account has an opening balance", FAIL if stage >= 2 else NA,
                "No balance on %s for %s. Write 0 if the account did not exist." % (data.open, ", ".join(no_open)))
    try:
        model = Model(data)
    except (KeyError, TypeError, AttributeError, ZeroDivisionError) as err:
        out.add("compute", "The numbers can be worked out", FAIL,
                "The figures could not be computed (%s: %s). Fix the problems above first." % (type(err).__name__, err))
        return out, None

    privacy(ws, out)
    if stage >= 2 and not model.has_transactions:
        out.add("transactions", "The year has transactions", FAIL, "transactions.csv has no rows for this year.")
    duplicates(data, model, out)
    tie_out(data, model, out)
    transfers(data, out)
    identities(data, model, out)
    cross_check(ws, data, model, out)
    source_files(ws, data, out)
    quality(data, model, out)
    return out, model


def privacy(ws, out):
    hits = []
    for name in ("accounts", "balances", "transactions", "facts", "taxes", "holdings", "rules"):
        path = ws.table(name)
        if path.exists():
            text = path.read_text(encoding="utf-8-sig")
            if SSN.search(text):
                hits.append("%s.csv holds something shaped like a Social Security number." % name)
            for r in read_csv(path)[1]:
                bad_cols = [
                    k for k, v in r.items()
                    if k in ("account", "label", "owner", "description", "merchant", "note", "holding", "payee", "source")
                    and not (k == "source" and re.fullmatch(r"mirror:t[0-9a-f]{11}", v))
                    and has_long_number(v, allow_compact_dates=(k == "source"))
                ]
                if bad_cols:
                    hits.append("%s.csv line %d (%s) holds a long number that looks like an account number."
                                % (name, r["_line"], ", ".join(bad_cols)))
    title_text = ws.load_state().get("title", "")
    if SSN.search(title_text) or has_long_number(title_text):
        hits.append("state.json title holds a sensitive number.")
    if ws.page.exists():
        ptxt = ws.page.read_text(encoding="utf-8")
        if SSN.search(ptxt) or has_long_number(ptxt):
            hits.append("page.html holds a sensitive number.")
    out.add("privacy", "No identity or account numbers in the clean files", FAIL if hits else PASS,
            listing(hits) or "None found.")


def duplicates(data, model, out):
    rows = data.between(data.open, data.close)
    if not rows:
        out.add("duplicates", "No transaction is counted twice", NA, "There are no transactions yet.")
        return
    ids = [i for i, n in Counter(t["id"] for t in data.transactions).items() if n > 1]
    alike = defaultdict(list)
    for t in rows:
        alike[(t["account"], t["date"], t["cents"], t["description"])].append(t)
    repeats = [k for k, v in alike.items() if len(v) > 1]
    loose = [k for k in repeats if not model.tieout or model.tieout.get(k[0], {}).get("gap") != 0
             or not model.tieout[k[0]]["tracked"]]
    if ids:
        out.add("duplicates", "No transaction is counted twice", FAIL,
                "%d transaction id(s) appear more than once, starting with %s." % (len(ids), ids[0]))
    elif loose:
        k = loose[0]
        out.add("duplicates", "No transaction is counted twice", UNVERIFIED,
                "%d set(s) of identical rows sit in accounts that do not tie by themselves. First: %s, %s, %s."
                % (len(loose), k[0], k[1], fmt_money(k[2], 2)))
    else:
        out.add("duplicates", "No transaction is counted twice", PASS,
                "%d look-alike set(s) exist, and those accounts still tie to the cent." % len(repeats)
                if repeats else "No repeated rows.")


def tie_out(data, model, out):
    if not model.tieout or not model.has_transactions:
        out.add("tieout", "Each account ties by itself", NA, "Needs opening balances and transactions.")
        return
    off = []
    for a, t in model.tieout.items():
        title, code = "%s ties by itself" % model.label(a), "tieout:" + a
        sums = "%s opening, %s in and out, %s closing." % (
            fmt_money(t["opening"], 2), fmt_money(t["posted"], 2, True), fmt_money(t["closing"], 2))
        kind = data.kind(a)
        if t["tracked"]:
            if t["gap"] == 0:
                out.add(code, title, PASS, sums)
                continue
            off.append(t["gap"])
            hint = ""
            if t["closing"] - t["opening"] == -t["posted"]:
                hint = " Flipping the sign of this account's export would make it tie."
            else:
                same = [x for x in data.between(data.open, data.close, a) if x["cents"] == -t["gap"]]
                if same:
                    hint = " A row for exactly this amount on %s may be a duplicate." % same[0]["date"]
            out.add(code, title, FAIL, "%s Off by %s.%s" % (sums, fmt_money(t["gap"], 2), hint))
        elif t["stated"] is not None:
            if t["gap"]:
                off.append(t["gap"])
            out.add(code, title, FAIL if t["gap"] else PASS, "%s The statement says it grew by %s.%s" % (
                sums, fmt_money(t["stated"], 2, True),
                " Off by %s." % fmt_money(t["gap"], 2) if t["gap"] else ""))
        elif kind.bucket == "debt":
            if t["gap"] == 0:
                out.add(code, title, PASS, sums)
            else:
                out.add(code, title, UNVERIFIED, "%s The remaining %s is an unitemized loan balance change (borrowing, interest or fees)."
                        % (sums, fmt_money(t["gap"], 2, True)))
        elif kind.bucket == "property":
            soft = data.balances[a][data.close]["standing"] in SOFT_STANDINGS
            out.add(code, title, ESTIMATED if soft else UNVERIFIED, "%s The change is a new valuation, not cash." % sums)
        elif t["opening"] == t["closing"] and not t["posted"]:
            out.add(code, title, PASS, sums)
        else:
            out.add(code, title, UNVERIFIED, "%s The remaining %s is treated as growth. Add the statement's change in "
                    "value to facts.csv as market_change:%s to confirm it." % (sums, fmt_money(t["gap"], 2, True), a))
    if len(off) > 1 and sum(off) == 0:
        out.add("offsetting", "No account errors hide each other", FAIL,
                "%d accounts are off by amounts that cancel out. The household total looks right, but it is not."
                % len(off))
    else:
        out.add("offsetting", "No account errors hide each other", PASS, "Accounts were tied one at a time.")


def transfers(data, out):
    rows = data.between(data.open, data.close)
    title = "Moves between our own accounts have two matching sides"
    if not rows:
        out.add("transfers", title, NA, "There are no transactions yet.")
        return
    groups, lone = defaultdict(list), []
    for t in rows:
        if t["flow"] == "transfer":
            groups[t["pair"]].append(t) if t["pair"] else lone.append(t)
    bad = [
        g for g in groups.values()
        if len(g) != 2 or sum(t["cents"] for t in g) or g[0]["account"] == g[1]["account"]
        or abs((date.fromisoformat(g[0]["date"]) - date.fromisoformat(g[1]["date"])).days) > PAIR_DAYS
    ]
    lone += [t for g in bad for t in g]
    open_d, close_d = date.fromisoformat(data.open), date.fromisoformat(data.close)
    transit, real_lone = [], []
    for t in lone:
        td = date.fromisoformat(t["date"])
        if not t["pair"] or len(groups.get(t["pair"], [])) == 1:
            if abs((td - open_d).days) <= PAIR_DAYS or abs((close_d - td).days) <= PAIR_DAYS:
                transit.append(t)
                continue
        real_lone.append(t)
    if real_lone:
        t = real_lone[0]
        out.add("transfers", title, FAIL, "%d transfer row(s) have no other side (or are more than %d days apart). "
                "First: %s on %s in %s, '%s'. The other side may be missing or sorted as spending." % (
                    len(real_lone), PAIR_DAYS, fmt_money(t["cents"], 2), t["date"], t["account"], t["description"]))
    elif transit:
        t = transit[0]
        out.add("transfers", title, UNVERIFIED, "%d transfer row(s) cross year-end (payments in transit), starting with %s on %s in %s. "
                "Confirm the matching leg in the adjacent year." % (len(transit), fmt_money(t["cents"], 2), t["date"], t["account"]))
    else:
        out.add("transfers", title, PASS, "%d transfers all pair up and cancel to zero." % len(groups))

    # The classic double count: a card payment or an own-account move sorted as spending or income.
    title = "No transfer is counted as spending or income"
    by_amount, whole = defaultdict(list), {t["id"] for g in groups.values() if g not in bad for t in g}
    for t in rows:
        if t["id"] not in whole and t["cents"]:
            by_amount[abs(t["cents"])].append(t)
    sure, maybe = [], []
    for group in by_amount.values():
        for a in (t for t in group if t["cents"] < 0):
            for b in (t for t in group if t["cents"] > 0 and t["account"] != a["account"]):
                gap = abs((date.fromisoformat(a["date"]) - date.fromisoformat(b["date"])).days)
                if gap > 5:
                    continue
                words = TRANSFER_WORDS.search(a["description"]) and TRANSFER_WORDS.search(b["description"])
                (sure if words or "transfer" in (a["flow"], b["flow"]) else maybe).append((a, b))
    if sure or maybe:
        a, b = (sure or maybe)[0]
        out.add("double_count", title, FAIL if sure else UNVERIFIED,
                "%d pair(s) look like the same money moving. First: %s left %s as %s and reached %s as %s." % (
                    len(sure or maybe), fmt_money(-a["cents"], 2), a["account"], a["flow"], b["account"], b["flow"]))
    else:
        out.add("double_count", title, PASS, "No equal and opposite rows were found outside the transfers.")

    hsa = {a for a in data.accounts if data.accounts[a]["kind"] == "hsa"}
    wrong = [t for t in rows if t["flow"] == "reimbursement" and (
        t["account"] in hsa or re.search(r"\bhsa\b|health savings", t["description"], re.I))]
    any_back = any(t["flow"] == "reimbursement" for t in rows)
    out.add("reimbursements", "Repayments come from someone else, not from our own HSA",
            FAIL if wrong else PASS if any_back else NA,
            "%d row(s) treat our own health savings as a repayment. Sort them as transfers." % len(wrong) if wrong
            else "Repayments are taken off the spending they repaid." if any_back else "No repayments this year.")


def identities(data, model, out):
    if not model.has_flow:
        out.add("flow", "Money in equals money out", NA, "Needs opening balances and transactions.")
        out.add("bridge", "Net worth change is fully explained", NA, "Needs opening balances and transactions.")
        return
    gap = model.flow_in - model.flow_out
    out.add("flow", "Money in equals money out", FAIL if gap else PASS,
            "In %s, out %s%s. Changes in accounts come from balances and the reasons come from transactions." % (
                fmt_money(model.flow_in, 2), fmt_money(model.flow_out, 2),
                ", a difference of " + fmt_money(gap, 2) if gap else ""))
    unitemized_loans = [a for a in model.home_accounts if data.kind(a).bucket == "debt" and model.loan_gap.get(a, 0)]
    if model.bridge_gap:
        out.add("bridge", "Net worth change is fully explained", FAIL,
                "%s of the change has no explanation." % fmt_money(model.bridge_gap, 2))
    elif unitemized_loans:
        total_gap = sum(model.loan_gap.get(a, 0) for a in unitemized_loans)
        out.add("bridge", "Net worth change is fully explained", UNVERIFIED,
                "The totals add up, but %d valued loan account(s) have unitemized balance changes (net %s)."
                % (len(unitemized_loans), fmt_money(total_gap, 2, True)))
    else:
        out.add("bridge", "Net worth change is fully explained", PASS,
                "Every step from the opening to the closing figure adds up.")


def cross_check(ws, data, model, out):
    title = "A separate calculation agrees"
    try:
        other = independent.recompute(ws.data, data.open, data.close)
    except Exception as err:  # any failure here means the second route could not vouch for the first
        out.add("second_route", title, FAIL, "The second route could not read the files (%s)." % err)
        return
    wrong = []
    for key in ("net_worth", "income", "spending", "taxes_paid"):
        if key in other and key in model.values and other[key] * 100 != model.values[key].raw:
            wrong.append("%s is %s here and %s there." % (key, fmt_money(model.values[key].raw, 2), other[key]))
    if "spending" in other and other["spending"] != other["spending_backwards"]:
        wrong.append("Spending added up is %s, but working backwards from balances gives %s." % (
            other["spending"], other["spending_backwards"]))
    out.add("second_route", title, FAIL if wrong else PASS, listing(wrong) or (
        "Net worth, income, tax and spending match. Spending was also worked out backwards from balances."
        if "spending" in other else "Net worth matches."))


def source_files(ws, data, out):
    title = "The clean transactions still match the downloads"
    entries = [e for e in ws.load_imports() if not e.get("ignore")]
    held = [t for t in data.transactions if t["source"].startswith("inbox/")]
    if not entries:
        out.add("downloads", title, UNVERIFIED if held else NA,
                "Rows came from downloads that are no longer mapped." if held else "Nothing was imported from downloads.")
        return
    if not data.transactions and data.state["stage"] < 2:
        out.add("downloads", title, NA, "The downloads have not been imported yet.")
        return
    raw, floor = defaultdict(Counter), inbox.first_wanted(data.state, data.transactions)
    try:
        for e in entries:
            for _, when, account, cents, words in inbox.read_mapped(ws, e):
                if floor < when <= data.close:
                    raw[(account, when, cents, words)][e["file"]] += 1
    except DataError as err:
        out.add("downloads", title, UNVERIFIED, "The downloads could not be read again. %s" % err)
        return
    want = Counter({k: max(v.values()) for k, v in raw.items()})
    have = Counter((t["account"], t["date"], t["cents"], t["description"]) for t in held)
    lost, extra = want - have, have - want
    if lost or extra:
        k = next(iter(lost or extra))
        out.add("downloads", title, FAIL, "%d row(s) are missing and %d were added or changed. First: %s on %s in %s. "
                "Run import again, and put corrections in rules.csv." % (
                    sum(lost.values()), sum(extra.values()), fmt_money(k[2], 2), k[1], k[0]))
    else:
        out.add("downloads", title, PASS, "%d rows from %d files match." % (sum(have.values()), len(entries)))


def quality(data, model, out):
    v = model.values
    share = v["estimated_share"].raw
    soft = [model.label(a) for a in model.accounts
            if data.balances[a].get(data.close, {}).get("standing") in SOFT_STANDINGS]
    out.add("estimates", "How much of the balance sheet is an estimate", ESTIMATED if soft else PASS,
            "%s by size: %s." % (fmt_pct(share), ", ".join(soft)) if soft else "No closing balance is an estimate.")
    if model.history_partial:
        when, missing = model.history_partial[0]
        out.add("history", "Past years are complete", UNVERIFIED,
                "%d past date(s) lack some accounts. On %s these are missing: %s." % (
                    len(model.history_partial), when, ", ".join(missing)))
    else:
        out.add("history", "Past years are complete", PASS if len(model.charts["history"]["rows"]) > 1 else NA,
                "Every past date covers every account." if len(model.charts["history"]["rows"]) > 1
                else "Only one date is on file.")
    if model.has_flow:
        uns_out, uns_in = v["unsorted_out"].raw, v.get("unsorted_in").raw if "unsorted_in" in v else 0
        out.add("unsorted_out", "Everything is sorted", UNVERIFIED if (uns_out or uns_in) else PASS,
                "%s out and %s in are shown openly as 'Not sorted yet'." % (fmt_money(uns_out, 2), fmt_money(uns_in, 2))
                if (uns_out and uns_in) else
                "%s is shown openly as 'Not sorted yet'." % fmt_money(uns_out or uns_in, 2) if (uns_out or uns_in)
                else "Nothing is left over.")
        unt_out, unt_in = v["untraced_out"].raw, v.get("untraced_in").raw if "untraced_in" in v else 0
        out.add("untraced_out", "All money out is traced", UNVERIFIED if (unt_out or unt_in) else PASS,
                "%s is shown openly as 'Untraced'." % fmt_money(unt_out or unt_in, 2) if (unt_out or unt_in)
                else "Nothing is left over.")
        if "matched_spending" in v:
            prior_uns = getattr(model, "prior_unsorted", 0)
            out.add("comparison", "Year-on-year uses the same accounts", UNVERIFIED if prior_uns else PASS,
                    "Prior year has %s unsorted or untraced on matched accounts, which skews the comparison." % fmt_money(prior_uns, 2)
                    if prior_uns else
                    "Only accounts that tie in both years are compared. Left out: %s." % v["matched_out"].raw)
        else:
            out.add("comparison", "Year-on-year uses the same accounts", NA, "No complete prior year is on file.")
    off = []
    by_account = defaultdict(int)
    for h in model.holdings_now:
        by_account[h["account"]] += h["cents"]
    for a, c in by_account.items():
        if c != data.balance(a, data.close):
            off.append("%s holdings add to %s but the balance is %s." % (
                model.label(a), fmt_money(c, 2), fmt_money(data.balance(a, data.close) or 0, 2)))
    out.add("holdings", "Holdings add up to their accounts", FAIL if off else PASS if by_account else NA,
            listing(off) or ("Checked %d account(s)." % len(by_account) if by_account else "No holdings are listed."))
    late = [t for t in data.taxes if t["status"] == "unpaid" and t["due"] <= data.close]
    unpaid = [t for t in data.taxes if t["status"] == "unpaid"]
    out.add("taxes_due", "Taxes still to pay are listed apart", UNVERIFIED if late else PASS if unpaid else NA,
            "%d item(s) were due before the year ended and still say unpaid." % len(late) if late
            else "%d upcoming item(s), none of them taken off net worth." % len(unpaid) if unpaid
            else "No upcoming taxes are listed.")
    for a, required, taken, in_transit in getattr(model, "rmd", []):
        factor, opening = data.fact("rmd_factor:" + a), data.balance(a, data.open)
        title = "Required withdrawal, %s" % model.label(a)
        shortfall = required - taken
        if taken + in_transit < required:
            out.add("rmd:" + a, title, UNVERIFIED,
                    "Required %s, but only %s was taken (short by %s). Confirm no distribution is missing from the files, or call the custodian."
                    % (fmt_money(required, 2), fmt_money(taken, 2), fmt_money(shortfall, 2)))
        elif shortfall > 0:
            out.add("rmd:" + a, title, UNVERIFIED,
                    "Required %s; %s is confirmed and %s left near year-end with no matching deposit on file. Confirm whether that transfer was a distribution or a rollover."
                    % (fmt_money(required, 2), fmt_money(taken, 2), fmt_money(in_transit, 2)))
        elif factor and opening:
            worked = opening / factor
            close = abs(worked - required) <= 500
            out.add("rmd:" + a, title, PASS if close else UNVERIFIED,
                    "Opening balance divided by %s gives %s, and the amount on file is %s. %s was taken." % (
                        factor, fmt_money(int(round(worked)), 2), fmt_money(required, 2), fmt_money(taken, 2)))
        else:
            out.add("rmd:" + a, title, UNVERIFIED, "The amount on file is %s and %s was taken. Add rmd_factor:%s to "
                    "facts.csv to check the formula." % (fmt_money(required, 2), fmt_money(taken, 2), a))


# ---------------------------------------------------------------- the built page

EMBED = re.compile(r'<script type="application/json" id="report-data">(.*?)</script>', re.S)
NETWORK = re.compile(r"https?://|//cdn|@import|url\(|\bfetch\(|XMLHttpRequest|WebSocket|sendBeacon|<link\b|<iframe\b|\ssrc=",
                     re.I)


def run_page(ws, model, out):
    try:
        page.compile_body(ws, model)
        out.add("prose", "Every number in the text comes from the data", PASS, "All placeholders are filled.")
    except DataError as err:
        out.add("prose", "Every number in the text comes from the data", FAIL, str(err))
    if not ws.report.exists():
        out.add("page", "The report page is current", NA, "index.html has not been built yet.")
        return
    html = ws.report.read_text(encoding="utf-8")
    found = NETWORK.search(html)
    out.add("offline", "The report page makes no network requests", FAIL if found else PASS,
            "Found '%s'." % found.group(0) if found else "One file, with network access switched off inside it.")

    def refuse(token):
        raise ValueError("holds " + token)
    try:
        embedded = json.loads(EMBED.search(html).group(1), parse_constant=refuse)
    except (AttributeError, ValueError) as err:
        out.add("page", "The report page is current", FAIL, "The data inside index.html is unreadable (%s)." % err, False)
        return
    if embedded["fingerprint"] != ws.fingerprint() or embedded["stage"] != ws.load_state()["stage"]:
        out.add("page", "The report page is current", FAIL,
                "The data or text changed after index.html was built. Build again.", False)
        return
    try:
        expected_html = page.render(ws, model)
        if html.replace("\r\n", "\n") != expected_html.replace("\r\n", "\n") and 'class="draft"' not in html:
            out.add("page", "The report page is current", FAIL,
                    "The visible report text no longer matches a fresh build from the current files. Build again.", False)
            return
    except DataError:
        pass
    try:
        other = independent.recompute(ws.data, model.data.open, model.data.close)
    except Exception as err:
        out.add("page", "The report page is current", FAIL, "Second route could not verify page (%s)." % err, False)
        return
    wrong = [k for k in ("net_worth", "income", "spending", "taxes_paid")
             if k in other and k in embedded["values"] and Decimal(str(embedded["values"][k])) != other[k]]
    flow = embedded["charts"].get("flow")
    if flow and sum(round(x["value"] * 100) for x in flow["data"]["in"]) != sum(
            round(x["value"] * 100) for x in flow["data"]["out"]):
        wrong.append("flow chart")
    out.add("page", "The report page is current", FAIL if wrong else PASS,
            "The page disagrees with the files on %s." % ", ".join(wrong) if wrong
            else "Built from the files as they stand, and its headline numbers match a separate calculation.", False)


# ---------------------------------------------------------------- people and fresh chats

def spot_questions(model):
    """Five things a person can look up on paper."""
    d, v, picks = model.data, model.values, []
    ranked = sorted((a for a in model.home_accounts if d.kind(a).bucket != "property"
                     and d.accounts[a]["kind"] != "clearing" and d.balance(a, d.close)),
                    key=lambda a: -abs(d.balance(a, d.close)))

    def balance_q(a):
        key = "balance_" + slug(a)
        if d.kind(a).debt and d.balance(a, d.close) < 0:
            return key, "How much did you owe on %s on %s?" % (model.label(a), d.close)
        return key, "What does the statement for %s say it was worth on %s?" % (model.label(a), d.close)

    for a in ranked[:2]:
        picks.append(balance_q(a))
    if "largest_payment" in v:
        t = model.largest[0]
        picks.append(("largest_payment", "How much was the payment to %s on %s?" % (t["merchant"] or t["description"], t["date"])))
    if v.get("ss_gross") and v["ss_gross"].raw:
        picks.append(("ss_gross", "Add up box 5 on each SSA-1099. What is the total?"))
    if "next_tax_amount" in v:
        picks.append(("next_tax_amount", "How much is the next tax payment, due %s?" % v["next_tax_date"].raw))
    for a in ranked[2:]:
        picks.append(balance_q(a))
    return picks[:5]


def blind_questions(model):
    v, d = model.values, model.data
    asks = [("net_worth", "Add every balance dated %s. Debts are negative." % d.close),
            ("debts", "Total owed on %s, as a positive number." % d.close)]
    if model.has_flow:
        asks += [("income", "Income from outside the household between %s and %s." % (d.open, d.close)),
                 ("spending", "Spending after refunds and repayments, without tax, transfers, untraced or unsorted rows."),
                 ("taxes_paid", "Tax paid or withheld, less refunds.")]
        if v["portfolio"].raw:
            asks.append(("portfolio_withdrawal", "Net money taken out of investment, retirement and health savings "
                         "accounts, ignoring growth and moves among them. Count tax withheld. Use 0 if money was added."))
    return [(k, q) for k, q in asks if k in v]


def sync_review(path, questions):
    """Regenerate expected questions while keeping answers whose key and question still match.

    Retired, changed, or duplicate answered rows are preserved in <name>_archive.csv instead of being erased.
    """
    prev_rows = read_csv(path)[1] if path.exists() else []
    by_key_all = defaultdict(list)
    for r in prev_rows:
        by_key_all[r["key"]].append(r)
    expected_by_key = dict(questions)
    retired = []
    rows = []
    for k, q in questions:
        matches = by_key_all.get(k, [])
        if len(matches) == 1 and matches[0]["question"] == q:
            old = matches[0]
            rows.append(dict(key=k, question=q, answer=old["answer"], note=old["note"]))
        else:
            for old in matches:
                if old["answer"] or old["note"]:
                    retired.append({f: old.get(f, "") for f in REVIEW_FIELDS})
            rows.append(dict(key=k, question=q, answer="", note=""))
    for r in prev_rows:
        if r["key"] not in expected_by_key and (r["answer"] or r["note"]):
            retired.append({f: r.get(f, "") for f in REVIEW_FIELDS})
    path.parent.mkdir(exist_ok=True)
    if retired:
        arch = path.with_name(path.stem + "_archive.csv")
        existing = [{f: r.get(f, "") for f in REVIEW_FIELDS} for r in read_csv(arch)[1]] if arch.exists() else []
        seen = {tuple(r[f] for f in REVIEW_FIELDS) for r in existing}
        for r in retired:
            sig = tuple(r[f] for f in REVIEW_FIELDS)
            if sig not in seen:
                seen.add(sig)
                existing.append(r)
        write_csv(arch, REVIEW_FIELDS, existing)
    write_csv(path, REVIEW_FIELDS, rows)


def run_review(ws, model, out):
    expected_map = {
        "spot_check": spot_questions(model),
        "blind_check": blind_questions(model),
    }
    for name, title, who in (("spot_check", "You looked up five numbers yourself", "the paperwork"),
                             ("blind_check", "A fresh chat reached the same numbers", "the fresh chat")):
        path = ws.review / (name + ".csv")
        rows = read_csv(path)[1] if path.exists() else []
        expected_list = expected_map[name]
        expected_keys = [k for k, _ in expected_list]
        expected_by_key = dict(expected_list)
        key_counts = Counter(r["key"] for r in rows)
        dup_keys = [k for k, n in key_counts.items() if n > 1]
        by_key = {r["key"]: r for r in rows if key_counts[r["key"]] == 1}
        answered = [r for r in rows if r["answer"] and key_counts[r["key"]] == 1
                    and (r["key"] not in expected_by_key or r["question"] == expected_by_key[r["key"]])]
        wrong = []
        if dup_keys:
            wrong.append("Duplicate key(s) in review/%s.csv: %s." % (name, ", ".join(dup_keys)))
        for r in answered:
            value = model.values.get(r["key"])
            try:
                given = parse_money(r["answer"], expected_currency=model.data.currency)
            except DataError as err:
                wrong.append("%s: %s." % (r["key"], err))
                continue
            if value is None:
                wrong.append("For '%s' %s says %s and the report says nothing." % (r["question"], who, fmt_money(given, 2)))
                continue
            expected_raw = value.raw
            if name == "spot_check" and r["key"].startswith("balance_") and expected_raw < 0 and given > 0:
                matches = abs(abs(expected_raw) - given) <= 100
            else:
                matches = abs(expected_raw - given) <= 100
            if not matches:
                wrong.append("For '%s' %s says %s and the report says %s." % (
                    r["question"], who, fmt_money(given, 2), fmt_money(expected_raw, 2)))
        missing_expected = [k for k in expected_keys
                            if k not in by_key or not by_key[k]["answer"] or by_key[k]["question"] != expected_by_key[k]]
        if wrong:
            out.add(name, title, FAIL, listing(wrong), False)
        elif expected_keys and not missing_expected:
            out.add(name, title, PASS, "All %d answers agree to within a dollar." % len(expected_keys), False)
        else:
            got = len(expected_keys) - len(missing_expected)
            out.add(name, title, UNVERIFIED, "%d of %d expected answers are in review/%s.csv." % (
                got, len(expected_keys), name), False)
