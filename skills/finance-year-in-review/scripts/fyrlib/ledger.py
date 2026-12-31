"""Apply rules.csv, pair transfers, and list what is still unsorted."""

import hashlib
import re
from collections import defaultdict
from datetime import date

from .common import FLOWS, UNSORTED, UNTRACED, DataError, cents_text, fmt_money, parse_money, read_csv

PAIR_DAYS = 7


def load_rules(ws):
    if not ws.table("rules").exists():
        return []
    _, rows = read_csv(ws.table("rules"))
    for r in rows:
        where = "rules.csv line %d" % r["_line"]
        if r["match"] not in ("contains", "exact", "regex", "id"):
            raise DataError("%s: match must be contains, exact, regex or id." % where)
        if r["flow"] not in FLOWS:
            raise DataError("%s: '%s' is not a known flow. Use one of %s." % (where, r["flow"], ", ".join(FLOWS)))
        if r["sign"] not in ("", "+", "-"):
            raise DataError("%s: sign must be +, - or blank." % where)
        if not r["pattern"]:
            raise DataError("%s: pattern is blank." % where)
        if r["flow"] in ("income", "spending", "reimbursement") and not r["purpose"]:
            raise DataError("%s: %s needs a purpose." % (where, r["flow"]))
        if r["match"] == "regex":
            try:
                r["_regex"] = re.compile(r["pattern"], re.I)
            except re.error as err:
                raise DataError("%s: the regex does not work (%s)." % (where, err))
    return rows


def rule_matches(rule, row, cents):
    if rule["account"] and rule["account"] != row["account"]:
        return False
    if rule["sign"] and (rule["sign"] == "+") != (cents > 0):
        return False
    words, pattern = row["description"].lower(), rule["pattern"].lower()
    if rule["match"] == "contains":
        return pattern in words
    if rule["match"] == "exact":
        return pattern == words
    if rule["match"] == "id":
        return pattern == row["id"]
    return bool(rule["_regex"].search(row["description"]))


def assign_ids(rows):
    """Stable ids: the same export always yields the same id, so rules can point at one row."""
    seen = defaultdict(int)
    for r in sorted(rows, key=lambda r: (r["date"], r["account"], r["source"])):
        if r.get("id"):
            continue
        key = "|".join((r["account"], r["date"], r["amount"], r["description"]))
        seen[key] += 1
        r["id"] = "t" + hashlib.sha256(("%s|%d" % (key, seen[key])).encode()).hexdigest()[:11]


def classify(ws, rows):
    rules = load_rules(ws)
    tracking = {}
    if ws.table("accounts").exists():
        tracking = {a["account"]: a["tracking"] for a in read_csv(ws.table("accounts"))[1]}
    assign_ids(rows)
    # Keep manual pair ids when both sides are present, manual/carried, and balanced.
    manual_groups = defaultdict(list)
    for r in rows:
        if r.get("pair") and not r["source"].startswith("inbox/"):
            manual_groups[r["pair"]].append(r)
    keep_pairs = {
        pid for pid, grp in manual_groups.items()
        if len(grp) == 2 and grp[0]["account"] != grp[1]["account"]
        and sum(parse_money(x["amount"]) for x in grp) == 0
    }
    counters = {}
    for r in rows:
        if r["source"].startswith("carried:"):
            if r.get("pair") and r["pair"] not in keep_pairs:
                # Keep carried pair intact if both legs are carried; otherwise let it pair across year-end.
                carried_legs = [x for x in rows if x.get("pair") == r["pair"]]
                if len(carried_legs) != 2:
                    r["pair"] = ""
            continue
        cents = parse_money(r["amount"])
        rule = next((x for x in rules if rule_matches(x, r, cents)), None)
        if rule:
            r["flow"], r["merchant"] = rule["flow"], rule["merchant"] or r["description"]
            r["purpose"] = rule["purpose"] or {"untraced": UNTRACED, "unsorted": UNSORTED}.get(rule["flow"], "")
            if rule["counter"]:
                counters[r["id"]] = rule["counter"]
        elif not r["flow"] or r["source"].startswith("inbox/"):
            r["flow"], r["purpose"], r["merchant"] = "unsorted", UNSORTED, r["description"]
        if r.get("pair") not in keep_pairs:
            r["pair"] = ""
    pair_transfers(rows, counters)
    # The other side of a transfer into an account we only know by its statement balance.
    mirrors = []
    for r in rows:
        other = counters.get(r["id"])
        if r["flow"] == "transfer" and not r["pair"] and other and tracking.get(other) == "valued":
            twin = dict(r, account=other, amount=cents_text(-parse_money(r["amount"])),
                        source="mirror:" + r["id"], note="Other side of a transfer seen in " + r["account"])
            twin["id"] = "m" + r["id"][1:]
            r["pair"] = twin["pair"] = "p" + r["id"][1:]
            mirrors.append(twin)
    rows = rows + mirrors
    rows.sort(key=lambda r: (r["date"], r["account"], r["id"]))
    return rows


def pair_transfers(rows, counters):
    """Match equal and opposite legs in different accounts in chronological order (avoids weekly mispairing)."""
    open_legs = [r for r in rows if r["flow"] == "transfer" and not r["pair"]]
    by_amount = defaultdict(lambda: ([], []))
    for r in open_legs:
        cents = parse_money(r["amount"])
        by_amount[abs(cents)][0 if cents < 0 else 1].append(r)
    for outs, ins in by_amount.values():
        outs.sort(key=lambda r: (r["date"], r["account"], r["id"]))
        ins.sort(key=lambda r: (r["date"], r["account"], r["id"]))
        for a in outs:
            if a["pair"]:
                continue
            da = date.fromisoformat(a["date"])
            candidates = []
            for b in ins:
                if b["pair"] or b["account"] == a["account"]:
                    continue
                db = date.fromisoformat(b["date"])
                gap = abs((da - db).days)
                if gap > PAIR_DAYS:
                    continue
                named = [(counters.get(x["id"]), y["account"]) for x, y in ((a, b), (b, a))]
                if any(want and want != got for want, got in named):
                    continue
                # Prefer posting on or after outgoing date, then smallest date gap, then earliest date.
                candidates.append((0 if db >= da else 1, gap, b["date"], b["id"], b))
            if candidates:
                best = sorted(candidates, key=lambda o: o[:4])[0][4]
                a["pair"] = best["pair"] = "p" + a["id"][1:]


def unsorted_groups(rows, limit=25):
    """Merchant names, counts and totals only. Enough to write rules without reading every row."""
    groups = defaultdict(lambda: [0, 0, set()])
    for r in rows:
        if r["flow"] == "unsorted":
            name = re.sub(r"[\d#*]+", " ", r["description"]).strip()
            g = groups[re.sub(r"\s+", " ", name)[:40] or r["description"]]
            g[0] += 1
            g[1] += parse_money(r["amount"])
            g[2].add(r["account"])
    ranked = sorted(groups.items(), key=lambda kv: -abs(kv[1][1]))
    if not ranked:
        return "Everything is sorted."
    lines = ["%-42s %5s %14s  %s" % ("Description", "Rows", "Total", "Accounts")]
    for name, (n, total, accounts) in ranked[:limit]:
        lines.append("%-42s %5d %14s  %s" % (name, n, fmt_money(total, 2), ", ".join(sorted(accounts))))
    if len(ranked) > limit:
        lines.append("and %d smaller groups" % (len(ranked) - limit))
    return "\n".join(lines)
