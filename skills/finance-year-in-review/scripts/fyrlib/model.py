"""Turn validated tables into the numbers, charts and tables on the page.

Every figure a person sees starts here as whole cents. Balances supply the
change in each account. Classified transactions supply the reasons. The two
routes meet in the flow and net worth identities, which checks.py tests.
"""

import json
from collections import OrderedDict, defaultdict, namedtuple
from datetime import date

from .common import (ACCESS_LABELS, ASSETS, FAMILY_LABELS, KINDS, SOFT_STANDINGS, STANDINGS, UNSORTED, UNTRACED,
                     fmt_date, fmt_money, fmt_pct, slug, year_before)
from .ledger import PAIR_DAYS

Value = namedtuple("Value", "raw unit standing")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def worst(standings):
    ranked = [s for s in standings if s in STANDINGS]
    return max(ranked, key=STANDINGS.index) if ranked else "Calculated"


def dollars(cents):
    return None if cents is None else round(cents / 100, 2)


class Summary:
    """External money in and out for a set of household accounts over one period."""

    def __init__(self, data, start, end, accounts):
        self.income, self.spent = defaultdict(int), defaultdict(int)
        self.tax = self.untraced_in = self.untraced_out = 0
        self.unsorted_in = self.unsorted_out = self.business = 0
        self.unpaired = 0
        self.valuation = defaultdict(int)
        self.rows = []
        where = {(t["pair"], t["account"]): t for t in data.between(start, end) if t["pair"]}
        partners = defaultdict(list)
        for (pair, account) in where:
            partners[pair].append(account)
        for t in data.between(start, end):
            if t["account"] not in accounts:
                continue
            c, flow = t["cents"], t["flow"]
            self.rows.append(t)
            if flow == "income":
                self.income[t["purpose"]] += c
            elif flow in ("spending", "reimbursement"):
                self.spent[t["purpose"]] -= c
            elif flow == "tax":
                self.tax -= c
            elif flow == "business":
                self.business -= c
            elif flow == "valuation":
                self.valuation[t["account"]] += c
            elif flow in ("untraced", "unsorted"):
                name = flow + ("_in" if c > 0 else "_out")
                setattr(self, name, getattr(self, name) + abs(c))
            else:
                others = [a for a in partners.get(t["pair"], []) if a != t["account"]]
                if any(not data.household(a) for a in others):
                    self.business -= c
                elif not others:
                    self.unpaired += c
        self.total_income = sum(self.income.values())
        self.total_spent = sum(self.spent.values())

    @property
    def net(self):
        """What was left over after everything, from the transactions alone."""
        return (self.total_income - self.total_spent - self.tax - self.business + self.untraced_in
                - self.untraced_out + self.unsorted_in - self.unsorted_out)


class Model:
    def __init__(self, data):
        self.data = data
        self.bench = json.loads((ASSETS / "benchmarks.json").read_text(encoding="utf-8"))
        self.values, self.charts, self.tables, self.flags = OrderedDict(), OrderedDict(), OrderedDict(), {}
        self.accounts = [a for a in data.accounts if data.accounts[a]["kind"]]
        self.home_accounts = [a for a in self.accounts if data.household(a)]
        self.modules = data.state["modules"]
        self.has_opening = all(data.balance(a, data.open) is not None for a in self.accounts) and bool(self.accounts)
        self.has_transactions = bool(data.between(data.open, data.close))
        self.has_flow = self.has_opening and self.has_transactions
        self.put("year", str(data.state["year"]), "text")
        self.put("prior_year", str(data.state["year"] - 1), "text")
        self.put("title", data.state["title"], "text")
        self.put("opening_date", data.open, "date")
        self.put("closing_date", data.close, "date")
        for key, row in data.facts.items():
            self.put("fact_" + slug(key), row["parsed"], row["unit"], row["standing"])
        self.balance_sheet()
        self.history()
        self.taxes_due()
        self.tieout = OrderedDict()
        if self.has_opening:
            self.reconcile()
        if self.has_flow:
            self.money_flow()
            self.compare_years()
            self.rankings()
            self.monthly()
        self.investments()
        if self.has_flow:
            self.gross_to_net()
            self.retirement()
        self.health_check()
        self.set_flags()

    def put(self, key, raw, unit="money", standing="Calculated"):
        self.values[key] = Value(raw, unit, standing)

    def label(self, account):
        return self.data.accounts[account]["label"]

    def family(self, account):
        return "business" if not self.data.household(account) else self.data.kind(account).family

    # -------------------------------------------------------- stage 1

    def balance_sheet(self):
        d = self.data
        totals, standings = defaultdict(int), defaultdict(list)
        access = defaultdict(int)
        soft, rows, tiles = 0, [], []
        for a in self.accounts:
            row = d.balances[a].get(d.close)
            if row is None:
                continue
            c, family = row["cents"], self.family(a)
            totals[family] += c
            standings[family].append(row["standing"])
            self.put("balance_" + slug(a), c, "money", row["standing"])
            if row["standing"] in SOFT_STANDINGS:
                soft += abs(c)
            if c < 0:
                totals["_debts"] -= c
            elif d.accounts[a]["kind"] != "clearing":
                totals["_assets"] += c
                access["business" if family == "business" else ("ready" if d.kind(a).debt else d.kind(a).access)] += c
                if c:
                    tiles.append({"label": self.label(a), "value": dollars(c), "group": FAMILY_LABELS[family],
                                  "color": family})
            if d.accounts[a]["kind"] != "clearing":
                rows.append((list(FAMILY_LABELS).index(family), -abs(c),
                             [self.label(a), row["owner"], FAMILY_LABELS[family], fmt_money(c, 2), row["standing"],
                              row["source"]]))
        every = [s for group in standings.values() for s in group]
        net = totals["_assets"] - totals["_debts"]
        self.put("net_worth", net, "money", worst(every))
        self.put("assets", totals["_assets"], "money", worst(every))
        self.put("debts", totals["_debts"], "money", worst(standings["debt"]))
        for family in FAMILY_LABELS:
            self.put("total_" + family, totals[family], "money", worst(standings[family]))
        for name in ACCESS_LABELS:
            self.put("access_" + name, access[name])
        gross = totals["_assets"] + totals["_debts"]
        self.put("estimated_share", soft / gross if gross else 0.0, "pct")
        rows.sort(key=lambda r: r[:2])
        self.tables["accounts"] = (["Account", "Owner", "Group", "Balance", "Standing", "Where it came from"],
                                   [r[2] for r in rows])
        self.chart("treemap", "assets", {"items": tiles}, ["What we own", "Group", "Value"],
                   [[t["label"], t["group"], fmt_money(round(t["value"] * 100), 2)]
                    for t in sorted(tiles, key=lambda t: -t["value"])])
        shown = [(k, access[k]) for k in ACCESS_LABELS if access[k] > 0]
        self.chart("waffle", "access", {"items": [
            {"label": ACCESS_LABELS[k], "value": dollars(v), "color": "access_" + k} for k, v in shown]},
            ["How easily it can be used", "Value", "Share"],
            [[ACCESS_LABELS[k], fmt_money(v, 2), fmt_pct(v / totals["_assets"])] for k, v in shown])

    def chart(self, kind, name, payload, columns, rows):
        self.charts[name] = {"kind": kind, "data": payload, "columns": columns, "rows": rows}

    def history(self):
        d = self.data
        dates = sorted({w for a in self.accounts for w in d.balances[a] if w <= d.close})
        years, rows, partial = [], [], []
        for w in dates:
            parts = defaultdict(int)
            missing = [a for a in self.accounts if w not in d.balances[a] and d.accounts[a]["kind"] != "clearing"]
            soft = False
            for a in self.accounts:
                row = d.balances[a].get(w)
                if row:
                    parts[self.family(a)] += row["cents"]
                    soft = soft or row["standing"] in SOFT_STANDINGS
            net = sum(parts.values())
            if missing:
                partial.append((w, missing))
            years.append({"label": w[:4] if w[4:] == d.close[4:] else w, "net": dollars(net), "partial": bool(missing),
                          "parts": [{"label": FAMILY_LABELS[f], "color": f, "value": dollars(parts[f])}
                                    for f in FAMILY_LABELS if any(self.family(a) == f for a in self.accounts)]})
            rows.append([fmt_date(w)] + [fmt_money(parts[f]) for f in FAMILY_LABELS if any(
                self.family(a) == f for a in self.accounts)] + [
                fmt_money(net), "Some accounts missing" if missing else "Includes estimates" if soft else "Complete"])
        used = [FAMILY_LABELS[f] for f in FAMILY_LABELS if any(self.family(a) == f for a in self.accounts)]
        self.history_partial = partial
        self.chart("netWorthHistory", "history", {"years": years}, ["Date"] + used + ["Net worth", "Notes"], rows)
        whole = [w for w in dates if w not in [p[0] for p in partial]]
        if len(whole) > 1:
            first = whole[0]
            start = sum(d.balances[a][first]["cents"] for a in self.accounts)
            self.put("history_first_date", first, "date")
            self.put("history_change", self.values["net_worth"].raw - start)
            self.put("history_years", len(whole) - 1, "number")

    def taxes_due(self):
        due = sorted((t for t in self.data.taxes if t["status"] == "unpaid"), key=lambda t: t["due"])
        total = sum(t["cents"] for t in due)
        self.put("taxes_due", total, "money", worst([t["standing"] for t in due]))
        self.put("net_worth_after_taxes", self.values["net_worth"].raw - total)
        if due:
            self.put("next_tax_date", due[0]["due"], "date")
            self.put("next_tax_amount", due[0]["cents"], "money", due[0]["standing"])
        self.tables["taxes_due"] = (["Due", "Paid to", "What for", "Amount", "Standing"], [
            [fmt_date(t["due"]), t["payee"], t["description"], fmt_money(t["cents"], 2), t["standing"]] for t in due])

    # -------------------------------------------------------- stage 2

    def reconcile(self):
        """Tie every account by itself, before anything is added together."""
        d, net_open = self.data, 0
        self.market = {}
        self.loan_gap = {}
        for a in self.accounts:
            opening, closing = d.balance(a, d.open), d.balance(a, d.close)
            net_open += opening
            if closing is None:
                continue
            rows = d.between(d.open, d.close, a)
            posted = sum(t["cents"] for t in rows)
            tracked = d.accounts[a]["tracking"] == "transactions"
            stated = d.fact("market_change:" + a)
            gap = closing - opening - posted
            valued = sum(t["cents"] for t in rows if t["flow"] == "valuation")
            bucket = d.kind(a).bucket
            if tracked:
                self.market[a] = valued
                self.loan_gap[a] = 0
            elif bucket in ("invest", "property"):
                self.market[a] = gap + valued
                self.loan_gap[a] = 0
                if stated is not None:
                    gap -= stated
            elif bucket == "debt":
                self.market[a] = valued
                self.loan_gap[a] = gap
            else:
                self.market[a] = valued
                self.loan_gap[a] = 0
            self.tieout[a] = {"opening": opening, "posted": posted, "closing": closing, "gap": gap,
                              "tracked": tracked, "stated": stated, "rows": len(rows)}
        self.net_open = net_open
        net = self.values["net_worth"].raw
        self.put("net_worth_open", net_open)
        self.put("net_worth_change", net - net_open)
        if net_open > 0:
            self.put("net_worth_change_pct", (net - net_open) / net_open, "pct")
        rows = []
        for a, t in self.tieout.items():
            if t["tracked"] or t["stated"] is not None:
                result = "Ties to the cent" if t["gap"] == 0 else "Off by " + fmt_money(t["gap"], 2)
            elif d.kind(a).bucket == "debt":
                result = "Ties to the cent" if t["gap"] == 0 else "Loan balance change, not itemized"
            else:
                result = "Growth worked out, not confirmed"
            rows.append([self.label(a), fmt_money(t["opening"], 2), fmt_money(t["posted"], 2, True),
                         fmt_money(0 if t["tracked"] else self.market[a], 2, True), fmt_money(t["closing"], 2), result])
        self.tables["tieout"] = (["Account", "Opening", "Money in and out", "Growth or revaluation", "Closing",
                                  "Result"], rows)

    def money_flow(self):
        d = self.data
        s = self.summary = Summary(d, d.open, d.close, set(self.home_accounts))
        soft = "Estimated" if s.unsorted_in or s.unsorted_out else "Calculated"
        put = self.put
        put("income", s.total_income)
        put("spending", s.total_spent, "money", soft)
        put("taxes_paid", s.tax)
        put("untraced", s.untraced_out - s.untraced_in)
        put("untraced_out", s.untraced_out)
        put("untraced_in", s.untraced_in)
        put("unsorted", s.unsorted_out - s.unsorted_in)
        put("unsorted_out", s.unsorted_out)
        put("unsorted_in", s.unsorted_in)
        put("business_net", -s.business)
        outgoings = s.total_spent + s.tax + s.untraced_out + s.unsorted_out
        put("outgoings", outgoings, "money", soft)
        put("left_over", s.net)
        put("monthly_spending", int(round(s.total_spent / 12)))
        put("monthly_outgoings", int(round(outgoings / 12)))
        put("unexplained_share", (s.untraced_out + s.unsorted_out) / outgoings if outgoings > 0 else 0.0, "pct")
        if s.total_income > 0:
            put("savings_rate", s.net / s.total_income, "pct")
        for purpose, c in s.spent.items():
            put("spent_" + slug(purpose), c)
        for purpose, c in s.income.items():
            put("income_" + slug(purpose), c)
        ranked = sorted(s.spent.items(), key=lambda kv: -kv[1])
        for i, (purpose, c) in enumerate(ranked[:3], 1):
            put("top%d_purpose" % i, purpose, "text")
            put("top%d_amount" % i, c)

        # The change in each kind of account, taken from balances.
        bucket = defaultdict(int)
        for a in self.home_accounts:
            t = self.tieout.get(a)
            if t:
                bucket[d.kind(a).bucket] += t["closing"] - t["opening"] - self.market[a] - self.loan_gap.get(a, 0)
        self.bucket = bucket
        # Transfers crossing year-end (payments in transit) within PAIR_DAYS of either boundary.
        yr_rows = d.between(d.open, d.close)
        by_pair_yr = defaultdict(list)
        for t in yr_rows:
            if t["flow"] == "transfer" and t["pair"]:
                by_pair_yr[t["pair"]].append(t)
        open_d, close_d = date.fromisoformat(d.open), date.fromisoformat(d.close)
        in_transit = 0
        for t in s.rows:
            if t["flow"] != "transfer":
                continue
            grp = by_pair_yr.get(t["pair"], []) if t["pair"] else []
            if len(grp) != 2:
                td = date.fromisoformat(t["date"])
                if abs((td - open_d).days) <= PAIR_DAYS or abs((close_d - td).days) <= PAIR_DAYS:
                    in_transit += t["cents"]
        self.in_transit = in_transit
        loan_change = sum(self.loan_gap.get(a, 0) for a in self.home_accounts if d.kind(a).bucket == "debt")
        inflow = [(p, c, "income") for p, c in s.income.items() if c > 0]
        outflow = [(p, c, "purpose:" + p) for p, c in ranked if c > 0]
        outflow += [(p, -c, "income") for p, c in s.income.items() if c < 0]
        inflow += [("Refunds, " + p, -c, "refund") for p, c in ranked if c < 0]
        (outflow if s.tax >= 0 else inflow).append(("Taxes", abs(s.tax), "tax"))
        (outflow if s.business >= 0 else inflow).append(
            ("To the business" if s.business >= 0 else "From the business", abs(s.business), "business"))
        if in_transit > 0:
            inflow.append(("Payments in transit", in_transit, "untraced"))
        elif in_transit < 0:
            outflow.append(("Payments in transit", -in_transit, "untraced"))
        inflow += [(UNTRACED + " money in", s.untraced_in, "untraced"), (UNSORTED + ", in", s.unsorted_in, "unsorted")]
        outflow += [(UNTRACED, s.untraced_out, "untraced"), (UNSORTED, s.unsorted_out, "unsorted")]
        names = {"cash": ("From cash balances", "Added to cash", "cash"),
                 "invest": ("From investments", "Added to investments", "investments"),
                 "debt": ("New borrowing", "Paid down debt", "debt"),
                 "property": ("From property", "Put into property", "property")}
        for b, (taken, added, color) in names.items():
            if bucket[b] < 0:
                inflow.append((taken, -bucket[b], color))
            elif bucket[b] > 0:
                outflow.append((added, bucket[b], color))
        self.flow_in, self.flow_out = sum(x[1] for x in inflow), sum(x[1] for x in outflow)
        put("flow_total", self.flow_in)
        left, right = self.limit(inflow, 8, "Other money in"), self.limit(outflow, 12, "Other spending")
        self.chart("flow", "flow", {
            "in": [{"label": n, "value": dollars(c), "color": k} for n, c, k in left],
            "out": [{"label": n, "value": dollars(c), "color": k} for n, c, k in right]},
            ["Direction", "What", "Amount"],
            [["In", n, fmt_money(c, 2)] for n, c, _ in sorted(inflow, key=lambda x: -x[1]) if c] +
            [["Out", n, fmt_money(c, 2)] for n, c, _ in sorted(outflow, key=lambda x: -x[1]) if c])

        # The bridge from opening to closing net worth.
        growth = sum(self.market[a] for a in self.home_accounts if d.kind(a).bucket == "invest")
        homes = sum(self.market[a] for a in self.home_accounts if d.kind(a).bucket == "property")
        trade = sum(t["closing"] - t["opening"] for a, t in self.tieout.items() if not d.household(a))
        put("investment_growth", growth)
        put("property_change", homes)
        put("business_change", trade)
        unknown = s.untraced_in - s.untraced_out + s.unsorted_in - s.unsorted_out
        steps = [("Income", s.total_income, "income"), ("Spending", -s.total_spent, "spending"),
                 ("Taxes paid", -s.tax, "tax"), ("Untraced and unsorted", unknown, "untraced"),
                 ("Payments in transit", in_transit, "untraced"),
                 ("Loan balance change, not itemized", loan_change, "debt"),
                 ("Investment growth", growth, "investments"), ("Home and property values", homes, "property"),
                 ("Business", trade - s.business, "business")]
        steps = [x for x in steps if x[1]]
        self.bridge_gap = self.values["net_worth"].raw - self.net_open - sum(x[1] for x in steps)
        begin, end = "Start, " + fmt_date(d.open), "End, " + fmt_date(d.close)
        self.chart("waterfall", "bridge", {"steps":
            [{"label": begin, "value": dollars(self.net_open), "total": True, "color": "total"}] +
            [{"label": n, "value": dollars(c), "color": k} for n, c, k in steps] +
            [{"label": end, "value": dollars(self.values["net_worth"].raw), "total": True, "color": "total"}]},
            ["Step", "Amount"],
            [[begin, fmt_money(self.net_open, 2)]] + [[n, fmt_money(c, 2, True)] for n, c, _ in steps] +
            [[end, fmt_money(self.values["net_worth"].raw, 2)]])

    @staticmethod
    def limit(items, most, rest_label):
        items = sorted((x for x in items if x[1]), key=lambda x: -x[1])
        if len(items) <= most:
            return items
        small = [x for x in items if x[2] == "income" or x[2].startswith("purpose:")][::-1][:len(items) - most + 1]
        rest = sum(x[1] for x in small)
        kept = [x for x in items if x not in small]
        return kept + ([(rest_label, rest, "other")] if rest else [])

    def covered(self, start, end):
        """Accounts whose records prove complete for a period, because they tie to the cent."""
        d, good = self.data, set()
        for a in self.home_accounts:
            if d.accounts[a]["tracking"] != "transactions":
                continue
            o, c = d.balance(a, start), d.balance(a, end)
            if o is not None and c is not None and c - o == sum(t["cents"] for t in d.between(start, end, a)):
                good.add(a)
        return good

    def compare_years(self):
        d, s = self.data, self.summary
        before = year_before(d.open)
        matched = self.covered(before, d.open) & self.covered(d.open, d.close)
        prior_rows = [t for t in d.between(before, d.open) if t["account"] in matched]
        self.matched = matched if prior_rows else set()
        self.unmatched = [a for a in self.home_accounts if d.accounts[a]["tracking"] == "transactions"
                          and a not in matched and any(t["flow"] in ("spending", "reimbursement")
                                                       for t in d.between(d.open, d.close, a))]
        now = then = None
        if self.matched:
            now = Summary(d, d.open, d.close, matched)
            then = Summary(d, before, d.open, matched)
            self.prior_unsorted = then.unsorted_out + then.untraced_out
            self.put("matched_spending", now.total_spent)
            self.put("matched_spending_prior", then.total_spent)
            self.put("matched_spending_change", now.total_spent - then.total_spent)
            if then.total_spent > 0:
                self.put("matched_spending_change_pct", (now.total_spent - then.total_spent) / then.total_spent, "pct")
            self.put("matched_out", ", ".join(self.label(a) for a in self.unmatched) or "none", "text")
        purposes = set(s.spent) | (set(then.spent) if then else set())
        items, rows = [], []
        for p in sorted(purposes, key=lambda p: (-s.spent.get(p, 0), p)):
            total = s.spent.get(p, 0)
            item = {"label": p, "value": dollars(total), "color": "purpose:" + p}
            row = [p, fmt_money(total, 2)]
            if then:
                item["matched"], item["prior"] = dollars(now.spent.get(p, 0)), dollars(then.spent.get(p, 0))
                row += [fmt_money(now.spent.get(p, 0), 2), fmt_money(then.spent.get(p, 0), 2),
                        fmt_money(now.spent.get(p, 0) - then.spent.get(p, 0), 2, True)]
            items.append(item)
            rows.append(row)
        for name, c, color in ((UNTRACED, s.untraced_out, "untraced"), (UNSORTED, s.unsorted_out, "unsorted")):
            if c:
                items.append({"label": name, "value": dollars(c), "color": color})
                rows.append([name, fmt_money(c, 2)] + (["", "", ""] if then else []))
        year = d.state["year"]
        columns = ["Purpose", "All of %d" % year]
        if then:
            columns += ["%d, matched accounts" % year, "%d, matched accounts" % (year - 1), "Change"]
        self.chart("spent", "spent", {"items": items, "year": str(year), "priorYear": str(year - 1) if then else None},
                   columns, rows)

    def rankings(self):
        groups, purpose = defaultdict(int), {}
        singles = []
        for t in self.summary.rows:
            if t["flow"] in ("spending", "reimbursement"):
                groups[t["merchant"] or t["description"]] -= t["cents"]
                purpose[t["merchant"] or t["description"]] = t["purpose"]
                if t["cents"] < 0:
                    singles.append(t)
        for merchant, c in groups.items():
            self.put("paid_" + slug(merchant), c)
        top = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
        self.chart("ranked", "merchants", {"items": [
            {"label": m, "value": dollars(c), "note": purpose[m], "color": "purpose:" + purpose[m]} for m, c in top]},
            ["Paid to", "Purpose", "Total"], [[m, purpose[m], fmt_money(c, 2)] for m, c in top])
        singles.sort(key=lambda t: (t["cents"], t["date"], t["id"]))
        self.largest = singles[:1]
        if singles:
            self.put("largest_payment", -singles[0]["cents"])
            self.put("largest_payment_to", singles[0]["merchant"] or singles[0]["description"], "text")
        big = singles[:8]
        self.chart("ranked", "largest", {"items": [
            {"label": t["merchant"] or t["description"], "value": dollars(-t["cents"]), "color": "purpose:" + t["purpose"],
             "note": fmt_date(t["date"])} for t in big]},
            ["Date", "Paid to", "Purpose", "Amount"],
            [[fmt_date(t["date"]), t["merchant"] or t["description"], t["purpose"], fmt_money(-t["cents"], 2)]
             for t in big])

    def monthly(self):
        d = self.data
        keys, y, m = [], int(d.open[:4]), int(d.open[5:7])
        while (y, m) < (int(d.close[:4]), int(d.close[5:7])):
            m += 1
            if m > 12:
                y, m = y + 1, 1
            keys.append("%04d-%02d" % (y, m))
        came, went = dict.fromkeys(keys, 0), dict.fromkeys(keys, 0)
        for t in self.summary.rows:
            k = t["date"][:7]
            if k not in came:
                continue
            if t["flow"] == "income":
                came[k] += t["cents"]
            elif t["flow"] in ("spending", "reimbursement", "tax", "untraced", "unsorted"):
                went[k] -= t["cents"]
        labels = [MONTHS[int(k[5:]) - 1] for k in keys]
        self.chart("lines", "monthly", {"x": labels, "series": [
            {"label": "Income", "color": "income", "values": [dollars(came[k]) for k in keys]},
            {"label": "Money out", "color": "spending", "values": [dollars(went[k]) for k in keys]}]},
            ["Month", "Income", "Money out"], [[lab, fmt_money(came[k], 2), fmt_money(went[k], 2)]
                                               for lab, k in zip(labels, keys)])

    # -------------------------------------------------------- stage 3

    def portfolio(self, when):
        d = self.data
        return sum(d.balance(a, when) or 0 for a in self.home_accounts if d.kind(a).bucket == "invest")

    def investments(self):
        d = self.data
        now = [h for h in d.holdings if h["date"] == d.close and d.household(h["account"])]
        invest_now = [h for h in now if d.kind(h["account"]).bucket == "invest"]
        self.holdings_now = now
        self.invest_holdings_now = invest_now
        self.put("portfolio", self.portfolio(d.close))
        diversified = ("fund", "etf", "index", "mutual", "target", "cash", "money market",
                       "treasury", "treasuries", "cd", "savings", "annuity", "deposit")
        classes, names, ambiguous = defaultdict(int), defaultdict(int), 0
        for h in invest_now:
            classes[h["asset_class"]] += h["cents"]
            ac = h["asset_class"].lower()
            if ac.startswith(("single", "individual", "company")):
                names[h["holding"]] += h["cents"]
            elif not any(w in ac for w in diversified):
                ambiguous += h["cents"]
        total = sum(classes.values())
        self.holdings_coverage = (total / self.values["portfolio"].raw) if self.values["portfolio"].raw > 0 else 0.0
        self.ambiguous_holdings_cents = ambiguous
        if self.values["portfolio"].raw > 0:
            self.put("holdings_coverage", self.holdings_coverage, "pct")
        tax = defaultdict(int)
        for a in self.home_accounts:
            k = d.kind(a)
            if k.bucket == "invest" and d.balance(a, d.close):
                tax[k.label] += d.balance(a, d.close)
        pies = []
        if total:
            pies.append({"title": "What it is invested in", "slices": [
                {"label": c, "value": dollars(v), "color": "class:" + c}
                for c, v in sorted(classes.items(), key=lambda kv: -kv[1])]})
        if tax:
            pies.append({"title": "How it will be taxed", "slices": [
                {"label": c, "value": dollars(v), "color": "tax:" + c}
                for c, v in sorted(tax.items(), key=lambda kv: -kv[1])]})
        rows = [[p["title"], s["label"], fmt_money(round(s["value"] * 100), 2)] for p in pies for s in p["slices"]]
        self.chart("pies", "mix", {"pies": pies}, ["Picture", "Part", "Value"], rows)
        if total:
            self.put("holdings_total", total)
            self.put("stocks_share", sum(v for c, v in classes.items() if "stock" in c.lower()) / total, "pct")
        if names and self.values["portfolio"].raw > 0:
            name, v = max(names.items(), key=lambda kv: kv[1])
            self.put("largest_holding", name, "text")
            self.put("largest_holding_amount", v)
            self.put("largest_holding_share", v / self.values["portfolio"].raw, "pct")

    def gross_to_net(self):
        """Pay and benefit statements, from the gross amount to what reached the bank."""
        d, rows = self.data, []
        totals = defaultdict(int)
        for a in self.home_accounts:
            if d.accounts[a]["kind"] != "clearing":
                continue
            ts = d.between(d.open, d.close, a)
            gross = sum(t["cents"] for t in ts if t["flow"] == "income")
            tax = -sum(t["cents"] for t in ts if t["flow"] == "tax")
            held = -sum(t["cents"] for t in ts if t["flow"] in ("spending", "reimbursement"))
            moved = -sum(t["cents"] for t in ts if t["flow"] == "transfer")
            rows.append([self.label(a), fmt_money(gross, 2), fmt_money(held, 2), fmt_money(tax, 2), fmt_money(moved, 2)])
            social = any(t["purpose"] == "Social Security" for t in ts)
            for k, v in (("gross", gross), ("held", held), ("tax", tax), ("net", moved)):
                totals[k] += v
                if social:
                    totals["ss_" + k] += v
        self.tables["gross_to_net"] = (["Source", "Before deductions", "Premiums and other deductions", "Tax withheld",
                                        "Reached our accounts"], rows)
        if rows:
            for k in ("gross", "held", "tax", "net"):
                self.put("pay_" + k, totals[k])
                self.put("ss_" + k, totals["ss_" + k])

    def retirement(self):
        d, s = self.data, self.summary
        opening = self.portfolio(d.open)
        taken = -self.bucket["invest"]
        need = max(0, -s.net)
        self.put("portfolio_open", opening)
        self.put("portfolio_withdrawal", max(0, taken))
        self.put("portfolio_added", max(0, -taken))
        self.put("funding_need", need)
        self.put("withdrawal_beyond_need", max(0, taken) - need)
        if opening > 0:
            self.put("withdrawal_rate", max(0, taken) / opening, "pct")
            self.put("need_rate", need / opening, "pct")
        by_pair = defaultdict(list)
        for t in d.transactions:
            if t["pair"] and t["flow"] == "transfer":
                by_pair[t["pair"]].append(t)
        kind = lambda a: d.accounts[a]["kind"]
        close_d = date.fromisoformat(d.close)
        rollovers = conversions = moved = distributions = withheld = 0
        self.taken_from = defaultdict(int)
        self.in_transit_from = defaultdict(int)
        for a in self.home_accounts:
            if kind(a) not in ("pretax", "annuity"):
                continue
            for t in d.between(d.open, d.close, a):
                if t["cents"] >= 0:
                    continue
                if t["flow"] == "spending":
                    # Qualified charitable distributions (QCDs) from an IRA are recorded under Family and giving.
                    if t["purpose"] == "Family and giving":
                        distributions -= t["cents"]
                        self.taken_from[a] -= t["cents"]
                    continue
                if t["flow"] not in ("transfer", "tax"):
                    continue
                if t["flow"] == "transfer":
                    td = date.fromisoformat(t["date"])
                    partners = [
                        x for x in by_pair.get(t["pair"], [])
                        if x["account"] != a and x["cents"] == -t["cents"]
                        and abs((date.fromisoformat(x["date"]) - td).days) <= PAIR_DAYS
                    ] if t["pair"] else []
                    if len(partners) != 1:
                        if abs((close_d - td).days) <= PAIR_DAYS:
                            self.in_transit_from[a] -= t["cents"]
                        continue
                    other = [kind(partners[0]["account"])]
                else:
                    other = []
                if "pretax" in other:
                    rollovers -= t["cents"]
                elif "roth" in other:
                    conversions -= t["cents"]
                else:
                    distributions -= t["cents"]
                    self.taken_from[a] -= t["cents"]
                    if t["flow"] == "tax":
                        withheld -= t["cents"]
                    if "taxable" in other:
                        moved -= t["cents"]
        self.put("rollovers", rollovers)
        self.put("conversions", conversions)
        self.put("ira_distributions", distributions)
        self.put("ira_withheld", withheld)
        self.put("ira_moved_to_taxable", moved)
        rmd = []
        for key, row in sorted(d.facts.items()):
            if key.startswith("rmd_required:"):
                a = key.split(":", 1)[1]
                if a in self.home_accounts:
                    rmd.append((a, row["parsed"], self.taken_from[a], self.in_transit_from[a]))
        self.rmd = rmd
        if rmd:
            self.put("rmd_required", sum(r[1] for r in rmd))
            self.put("rmd_taken", sum(r[2] for r in rmd))
        self.tables["rmd"] = (["Account", "Required", "Taken", "Result"], [
            [self.label(a), fmt_money(q, 2), fmt_money(t, 2),
             "Met" if t >= q else "Unconfirmed (in transit)" if t + tr >= q else "Short by " + fmt_money(q - t, 2)]
            for a, q, t, tr in rmd])
        rows = [["Spending", fmt_money(s.total_spent, 2)], ["Taxes paid", fmt_money(s.tax, 2)]]
        for name, v in (("Untraced and unsorted money out, less any in", s.untraced_out + s.unsorted_out - s.untraced_in
                         - s.unsorted_in), ("Money to the business, less any from it", s.business)):
            if v:
                rows.append([name, fmt_money(v, 2)])
        rows += [["Less income from outside our accounts", fmt_money(-s.total_income, 2)],
                 ["Gap to cover from savings" if s.net < 0 else "Left over", fmt_money(abs(s.net), 2)],
                 ["Actually taken out of investments", fmt_money(max(0, taken), 2)]]
        self.tables["funding"] = (["Step", "Amount"], rows)
        if self.modules["retirement"]:
            self.survivor()
            self.stress()

    def survivor(self):
        """Income if one person dies, using the larger Social Security benefit and each pension's survivor share."""
        d, s = self.data, self.summary
        social, pensions, wages, other = defaultdict(int), [], defaultdict(int), 0
        for t in s.rows:
            if t["flow"] != "income":
                continue
            owner = d.accounts[t["account"]]["owner"]
            if t["purpose"] == "Social Security":
                social[owner] += t["cents"]
            elif t["purpose"] == "Pension":
                pensions.append((owner, t["account"], t["cents"]))
            elif t["purpose"] == "Wages" and d.accounts[t["account"]]["kind"] == "clearing":
                wages[owner] += t["cents"]
            else:
                other += t["cents"]
        people = sorted(set(social) | set(wages) | {p[0] for p in pensions})
        self.survivor_missing = sorted({a for _, a, _ in pensions if d.fact("survivor_pct:" + a) is None})
        self.survivor_rate = None
        if len(people) != 2 or any(p.lower() in ("", "joint") for p in people) or self.survivor_missing:
            return
        share = d.fact("survivor_spending_pct")
        share = self.bench["survivor_spending_share"] if share is None else share
        self.put("survivor_spending_share", share, "pct", "Estimated")
        spending = int(round((s.total_spent + s.tax) * share))
        portfolio, rows, gaps = self.values["portfolio"].raw, [], []
        for gone in people:
            left = [p for p in people if p != gone][0]
            ss = max(social.values()) if social else 0
            pension = 0
            for owner, account, c in pensions:
                pct = d.fact("survivor_pct:" + account)
                pension += c if owner == left else int(round(c * (pct or 0)))
            income = ss + pension + wages[left] + other
            gap = max(0, spending - income)
            gaps.append(gap)
            rows.append(["%s alone" % left, fmt_money(ss), fmt_money(pension), fmt_money(wages[left] + other),
                         fmt_money(income), fmt_money(spending), fmt_money(gap)])
            self.put("survivor_income_" + slug(left), income, "money", "Estimated")
            self.put("survivor_gap_" + slug(left), gap, "money", "Estimated")
        self.put("survivor_worst_gap", max(gaps), "money", "Estimated")
        if portfolio > 0:
            self.survivor_rate = max(gaps) / portfolio
            self.put("survivor_worst_rate", self.survivor_rate, "pct", "Estimated")
        self.tables["survivor"] = (["Who is left", "Social Security", "Pension", "Other income", "Income in all",
                                    "Assumed spending and tax", "Gap to cover"], rows)

    def stress(self):
        """The same returns in two orders, with the same yearly withdrawal."""
        cfg, start = self.bench["stress"], self.values["portfolio"].raw
        planned = self.data.fact("planned_withdrawal")
        draw = planned if planned is not None else self.values["portfolio_withdrawal"].raw
        if start <= 0 or draw <= 0:
            return
        early = list(cfg["early_returns"])
        returns = early + [cfg["later_return"]] * (cfg["years"] - len(early))

        def run(sequence):
            pot, path, empty = float(start), [start], None
            for i, r in enumerate(sequence, 1):
                pot = max(0.0, (pot - draw) * (1 + r))
                if pot == 0 and empty is None:
                    empty = i
                path.append(int(round(pot)))
            return path, empty
        (bad, bad_empty), (good, good_empty) = run(returns), run(returns[::-1])
        self.put("stress_draw", draw)
        self.put("stress_years", cfg["years"], "number")
        self.put("stress_bad_end", bad[-1], "money", "Estimated")
        self.put("stress_good_end", good[-1], "money", "Estimated")
        self.put("stress_bad_low", min(bad), "money", "Estimated")
        self.stress_empty = bad_empty
        if bad_empty:
            self.put("stress_bad_empty_year", bad_empty, "number", "Estimated")
        self.chart("lines", "stress", {"x": [str(i) for i in range(len(bad))], "xTitle": "Years from now", "series": [
            {"label": "Poor years last", "color": "income", "values": [dollars(v) for v in good]},
            {"label": "Poor years first", "color": "spending", "values": [dollars(v) for v in bad]}]},
            ["Years from now", "Poor years first", "Poor years last"],
            [[str(i), fmt_money(bad[i]), fmt_money(good[i])] for i in range(len(bad))])

    # -------------------------------------------------------- health check

    def health_check(self):
        items = self.health = []
        v = lambda key: self.values[key].raw if key in self.values else None
        soft = lambda *keys: any(k in self.values and self.values[k].standing in SOFT_STANDINGS for k in keys)

        def add(name, ratio, finding, higher_is_better, shown, missing="", soft_keys=()):
            m = self.bench["measures"][name]
            if ratio is None:
                status, finding, shown = "Insufficient evidence", missing, "Not known"
            elif higher_is_better:
                status = "On track" if ratio >= m["good"] else "Worth reviewing" if ratio >= m["watch"] else "Needs attention"
            else:
                status = "On track" if ratio <= m["good"] else "Worth reviewing" if ratio <= m["watch"] else "Needs attention"
            items.append({"area": m["area"], "status": status, "finding": finding, "measure": shown, "rule": m["rule"],
                          "source": m["source"], "where": m["where"], "basis": m["basis"],
                          "estimated": soft(*soft_keys) if ratio is not None else False})

        cash = sum(self.data.balance(a, self.data.close) or 0 for a in self.home_accounts
                   if self.data.accounts[a]["kind"] == "cash")
        out = v("monthly_outgoings")
        months = cash / out if out else None
        if months is not None:
            self.put("cash_months", months, "number")
        add("cash_buffer", months, "Cash of %s covers this many months of money out." % fmt_money(cash), True,
            "%.1f months" % (months or 0), "Needs a year of transactions.")
        if self.modules["retirement"]:
            rate = v("withdrawal_rate")
            add("withdrawal_rate", rate, "%s left the investments during the year. The gap to cover was %s." % (
                fmt_money(v("portfolio_withdrawal") or 0), fmt_money(v("funding_need") or 0)), False,
                fmt_pct(rate or 0), "Needs opening investment balances and a year of transactions.")
            rmd = getattr(self, "rmd", [])
            m = self.bench["measures"]["rmd"]
            short = [r for r in rmd if r[2] + r[3] < r[1]]
            pending = [r for r in rmd if r[2] < r[1] <= r[2] + r[3]]
            items.append({"area": m["area"], "rule": m["rule"], "source": m["source"], "where": m["where"],
                          "basis": m["basis"], "estimated": False,
                          "status": "Insufficient evidence" if (not rmd or (pending and not short)) else "Needs attention" if short else "On track",
                          "measure": "Not known" if not rmd else "%s of %s" % (
                              fmt_money(v("rmd_taken")), fmt_money(v("rmd_required"))),
                          "finding": "No required amount is on file. If anyone here is 73 or older, ask the custodian."
                          if not rmd else "At least one account fell short. Call the custodian soon." if short
                          else "A late-year transfer has no matching deposit in this year's file. Confirm whether it was a distribution or a rollover." if pending
                          else "Every account with a required amount took at least that much."})
            missing = getattr(self, "survivor_missing", [])
            rate = None if missing else getattr(self, "survivor_rate", None)
            add("survivor", rate, "In the harder case, the person left would need %s a year from savings." % fmt_money(
                v("survivor_worst_gap") or 0), False, fmt_pct(rate or 0),
                "Needs the survivor share of %s." % ", ".join(self.label(a) for a in missing) if missing
                else "Needs income recorded for two people.", ("survivor_worst_gap",))
        else:
            rate = v("savings_rate")
            add("savings_rate", rate, "%s of income was kept after spending and tax." % fmt_money(v("left_over") or 0),
                True, fmt_pct(rate or 0), "Needs a year of transactions.")
        if self.has_flow:
            paid = sum(t["cents"] for t in self.data.between(self.data.open, self.data.close)
                       if t["cents"] > 0 and t["flow"] == "transfer" and t["account"] in self.home_accounts
                       and self.data.kind(t["account"]).bucket == "debt")
            if paid and v("income"):
                add("debt_load", paid / v("income"), "Loan and mortgage payments came to %s." % fmt_money(paid), False,
                    fmt_pct(paid / v("income")))
        if v("portfolio"):
            cov = getattr(self, "holdings_coverage", 0.0)
            ambiguous = getattr(self, "ambiguous_holdings_cents", 0)
            share = v("largest_holding_share")
            watch = self.bench["measures"]["concentration"]["watch"]
            if share is not None and share > watch:
                miss_msg = "Needs a list of holdings."
            elif cov < 0.995:
                share = None
                miss_msg = "Holdings cover only %s of the investment portfolio. List all investment holdings in holdings.csv." % fmt_pct(cov)
            elif ambiguous > 0:
                share = None
                miss_msg = ("Some holdings use broad labels (such as 'Stocks') without saying whether they are funds "
                            "or single companies. Use 'Stock funds' or 'Single company stock' in holdings.csv.")
            else:
                if share is None and getattr(self, "invest_holdings_now", []):
                    share = 0.0
                miss_msg = "Needs a list of holdings."
            add("concentration", share, "The largest single company holding is %s." % (v("largest_holding") or "none"),
                False, fmt_pct(share or 0), miss_msg)
        share = v("unexplained_share")
        add("records", share, "%s of money out is untraced or not sorted yet." % fmt_money(
            (v("untraced_out") or 0) + (v("unsorted_out") or 0)), False, fmt_pct(share or 0),
            "Needs a year of transactions.")
        grades = {"On track": "A", "Worth reviewing": "C", "Needs attention": "D"}
        for i in items:
            i["grade"] = grades.get(i["status"]) if self.modules["letter_grades"] else None
        self.chart("reportCard", "health", {"items": items}, ["Area", "Status", "Measure", "Finding", "Limit used", "Source"],
                   [[i["area"], i["status"], i["measure"], i["finding"], i["rule"], i["source"]] for i in items])

    def set_flags(self):
        stage, d, v = self.data.state["stage"], self.data, self.values
        self.flags = {
            "stage2": stage >= 2, "stage3": stage >= 3,
            "has_opening": self.has_opening and self.net_open > 0,
            "has_history": len(self.charts["history"]["data"]["years"]) > 1,
            "has_taxes": bool(self.tables["taxes_due"][1]),
            "has_prior": "matched_spending" in v,
            "has_unmatched": bool(getattr(self, "unmatched", [])),
            "has_unsorted": bool((v.get("unsorted_out") and v["unsorted_out"].raw) or (v.get("unsorted_in") and v["unsorted_in"].raw)),
            "has_untraced": bool((v.get("untraced_out") and v["untraced_out"].raw) or (v.get("untraced_in") and v["untraced_in"].raw)),
            "has_ranked_spending": "top1_purpose" in v,
            "has_withdrawal_rate": "withdrawal_rate" in v,
            "has_statements": bool(self.tables.get("gross_to_net", ([], []))[1]),
            "has_social": bool(v.get("ss_gross") and v["ss_gross"].raw),
            "has_portfolio": v["portfolio"].raw > 0,
            "has_holding": "largest_holding" in v,
            "holdings_complete": getattr(self, "holdings_coverage", 0.0) >= 0.995 and getattr(self, "ambiguous_holdings_cents", 0) == 0,
            "has_rmd": "rmd_required" in v,
            "has_rollover": bool(v.get("rollovers") and v["rollovers"].raw),
            "has_conversion": bool(v.get("conversions") and v["conversions"].raw),
            "has_survivor": "survivor" in self.tables,
            "has_stress": "stress" in self.charts,
            "stress_runs_out": bool(getattr(self, "stress_empty", None)),
            "has_gap": bool(v.get("funding_need") and v["funding_need"].raw),
            "retirement": self.modules["retirement"], "working": not self.modules["retirement"],
            "health_check": self.modules["health_check"],
            "has_business": any(not d.household(a) for a in self.accounts),
            "has_estimates": v["estimated_share"].raw > 0,
        }
