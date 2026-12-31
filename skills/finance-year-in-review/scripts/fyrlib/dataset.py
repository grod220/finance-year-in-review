"""Load and validate the household's tables. Problems are collected, never skipped silently."""

from collections import OrderedDict, defaultdict

from .common import (FACT_UNITS, FLOWS, KINDS, SCHEMAS, STANDINGS, DataError, is_date, parse_money, read_csv, set_currency, slug)


class Dataset:
    def __init__(self, ws):
        self.ws = ws
        self.state = ws.load_state()
        self.open = self.state["opening_date"]
        self.close = self.state["closing_date"]
        self.currency = self.state["currency"]
        set_currency(self.currency)
        self.issues = []            # (code, message)
        self.accounts = OrderedDict()
        self.balances = defaultdict(dict)   # account -> date -> row
        self.facts = {}
        self.transactions, self.taxes, self.holdings = [], [], []
        self._load_accounts()
        self._load_balances()
        self._load_transactions()
        self._load_facts()
        self._load_taxes()
        self._load_holdings()

    def issue(self, code, message):
        self.issues.append((code, message))

    def _rows(self, name, required=False):
        path = self.ws.table(name)
        if not path.exists():
            if required:
                self.issue("schema", "data/%s.csv is missing." % name)
            return []
        fields, rows = read_csv(path)
        missing = [f for f in SCHEMAS[name] if f not in fields]
        if missing:
            self.issue("schema", "data/%s.csv has no column called %s." % (name, ", ".join(missing)))
            return []
        return rows

    def _money(self, text, where):
        try:
            return parse_money(text, expected_currency=self.currency)
        except DataError as err:
            self.issue("schema", "%s: %s." % (where, err))
            return None

    def _standing(self, row, where):
        ok = True
        if row["standing"] not in STANDINGS:
            self.issue("schema", "%s: standing '%s' must be one of %s." % (where, row["standing"], ", ".join(STANDINGS)))
            ok = False
        if not row["source"]:
            self.issue("schema", "%s: source is blank. Say where the number came from." % where)
            ok = False
        return ok

    def _date(self, text, where):
        if not is_date(text):
            self.issue("schema", "%s: '%s' is not a YYYY-MM-DD date." % (where, text))
            return False
        return True

    def _currency(self, row, where):
        if row["currency"] != self.currency:
            self.issue("currency", "%s is in '%s' but this review is in %s. Convert it first and record the rate "
                                   "in the source column." % (where, row["currency"], self.currency))
            return False
        return True

    def _load_accounts(self):
        seen_slugs = {}
        for r in self._rows("accounts", True):
            where = "accounts.csv line %d" % r["_line"]
            if r["account"] in self.accounts:
                self.issue("schema", "%s: %s is listed twice." % (where, r["account"]))
                continue
            s = slug(r["account"])
            if s in seen_slugs:
                self.issue("schema", "%s: account '%s' has the same slug ('%s') as '%s'. Use distinct account ids."
                           % (where, r["account"], s, seen_slugs[s]))
                continue
            if r["scope"] not in ("household", "business") or r["tracking"] not in ("transactions", "valued"):
                self.issue("schema", "%s: scope must be household or business, and tracking must be "
                                     "transactions or valued." % where)
                continue
            seen_slugs[s] = r["account"]
            r["label"] = r["label"] or r["account"]
            r["kind"], r["owner"] = None, ""
            self.accounts[r["account"]] = r

    def _load_balances(self):
        for r in self._rows("balances", True):
            where = "balances.csv line %d (%s)" % (r["_line"], r["account"])
            value = self._money(r["value"], where)
            ok = self._date(r["date"], where) & self._standing(r, where) & self._currency(r, where)
            if r["kind"] not in KINDS:
                self.issue("schema", "%s: kind '%s' must be one of %s." % (where, r["kind"], ", ".join(KINDS)))
                ok = False
            if r["account"] not in self.accounts:
                self.issue("schema", "%s: this account is not in accounts.csv." % where)
                ok = False
            if value is None or not ok:
                continue
            kind, account = KINDS[r["kind"]], self.accounts[r["account"]]
            if account["tracking"] == "valued" and r["kind"] in ("cash", "card", "clearing"):
                self.issue("schema", "%s: %s accounts cannot use 'valued' tracking (reconcile transactions instead)."
                           % (where, r["kind"]))
            if r["kind"] == "clearing" and value != 0:
                self.issue("schema", "%s: clearing account '%s' must have a 0.00 balance at year-end, got %s."
                           % (where, r["account"], r["value"]))
            source = r["source"].lower()
            if kind.debt and value > 0 and "credit balance" not in source:
                self.issue("sign", "%s: a debt must be negative, but this says %s. If the lender really owes you, "
                                   "write 'credit balance' in the source." % (where, r["value"]))
            if not kind.debt and value < 0 and "overdrawn" not in source:
                self.issue("sign", "%s: something you own cannot be negative (%s). If the account was overdrawn, "
                                   "write 'overdrawn' in the source." % (where, r["value"]))
            if account["kind"] not in (None, r["kind"]) or account["owner"] not in ("", r["owner"]):
                self.issue("schema", "%s: kind or owner differs from an earlier row for this account." % where)
            if r["date"] in self.balances[r["account"]]:
                self.issue("schema", "%s: there are two balances for %s." % (where, r["date"]))
            account["kind"], account["owner"] = r["kind"], r["owner"]
            self.balances[r["account"]][r["date"]] = dict(r, cents=value)

    def _load_transactions(self):
        for r in self._rows("transactions"):
            where = "transactions.csv line %d" % r["_line"]
            cents = self._money(r["amount"], where)
            ok = self._date(r["date"], where) & self._currency(r, where)
            if r["account"] not in self.accounts:
                self.issue("schema", "%s: account '%s' is not in accounts.csv." % (where, r["account"]))
                ok = False
            if r["flow"] not in FLOWS:
                self.issue("schema", "%s: flow '%s' must be one of %s." % (where, r["flow"], ", ".join(FLOWS)))
                ok = False
            if not r["id"] or not r["source"]:
                self.issue("schema", "%s: id and source cannot be blank." % where)
            if r["flow"] in ("income", "spending", "reimbursement") and not r["purpose"]:
                self.issue("schema", "%s: %s needs a purpose." % (where, r["flow"]))
            if cents is not None and ok:
                self.transactions.append(dict(r, cents=cents))

    def _load_facts(self):
        unit_rules = {
            "planned_withdrawal": "money",
            "rmd_required": "money",
            "market_change": "money",
            "survivor_pct": "pct",
            "survivor_spending_pct": "pct",
            "rmd_factor": "number",
        }
        for r in self._rows("facts"):
            where = "facts.csv line %d (%s)" % (r["_line"], r["key"])
            ok = self._date(r["date"], where) & self._standing(r, where)
            if r["unit"] not in FACT_UNITS:
                self.issue("schema", "%s: unit must be one of %s." % (where, ", ".join(FACT_UNITS)))
                continue
            base_key, _, suffix = r["key"].partition(":")
            want_unit = unit_rules.get(base_key)
            if want_unit and r["unit"] != want_unit:
                self.issue("schema", "%s: '%s' must use unit '%s', not '%s'." % (where, r["key"], want_unit, r["unit"]))
                continue
            if suffix and base_key in ("rmd_required", "rmd_factor", "market_change", "survivor_pct") and suffix not in self.accounts:
                self.issue("schema", "%s: account '%s' is not in accounts.csv." % (where, suffix))
                continue
            value = r["value"]
            if r["unit"] == "money":
                value = self._money(value, where)
            elif r["unit"] in ("pct", "number"):
                try:
                    value = float(value.rstrip("%")) / (100 if r["unit"] == "pct" else 1)
                    if value != value or value in (float("inf"), float("-inf")):
                        raise ValueError
                except ValueError:
                    self.issue("schema", "%s: '%s' is not a number." % (where, r["value"]))
                    continue
                if r["unit"] == "pct" and not (0.0 <= value <= 1.0):
                    self.issue("schema", "%s: percentage must be between 0%% and 100%%." % where)
                    continue
                if base_key == "rmd_factor" and value <= 0:
                    self.issue("schema", "%s: rmd_factor must be positive." % where)
                    continue
            elif r["unit"] == "date":
                ok = self._date(value, where) and ok
            if ok and value is not None:
                held = self.facts.get(r["key"])
                if r["date"] <= self.close and (held is None or r["date"] >= held["date"]):
                    self.facts[r["key"]] = dict(r, parsed=value)

    def _load_taxes(self):
        for r in self._rows("taxes"):
            where = "taxes.csv line %d (%s)" % (r["_line"], r["payee"])
            cents = self._money(r["amount"], where)
            ok = self._date(r["due"], where) & self._standing(r, where)
            if r["status"] not in ("unpaid", "paid"):
                self.issue("schema", "%s: status must be unpaid or paid." % where)
                ok = False
            if cents is not None and cents < 0:
                self.issue("sign", "%s: write tax owed as a positive amount." % where)
            if ok and cents is not None:
                self.taxes.append(dict(r, cents=cents))

    def _load_holdings(self):
        for r in self._rows("holdings"):
            where = "holdings.csv line %d (%s)" % (r["_line"], r["holding"])
            cents = self._money(r["value"], where)
            ok = self._date(r["date"], where) & self._standing(r, where)
            if r["account"] not in self.accounts:
                self.issue("schema", "%s: account '%s' is not in accounts.csv." % (where, r["account"]))
                ok = False
            if ok and cents is not None:
                self.holdings.append(dict(r, cents=cents))

    # ------------------------------------------------------------ lookups

    def balance(self, account, when):
        row = self.balances.get(account, {}).get(when)
        return None if row is None else row["cents"]

    def kind(self, account):
        name = self.accounts[account]["kind"]
        return KINDS[name] if name else None

    def household(self, account):
        return self.accounts[account]["scope"] == "household"

    def between(self, start, end, account=None):
        return [t for t in self.transactions
                if start < t["date"] <= end and (account is None or t["account"] == account)]

    def fact(self, key):
        row = self.facts.get(key)
        return None if row is None else row["parsed"]
