"""Shared vocabulary, money parsing, formatting and workspace file access.

Money is held as whole cents (int) everywhere. Floats appear only when a value
is written into the page for a chart to draw.
"""

import csv
import hashlib
import json
import re
from collections import OrderedDict, namedtuple
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[2]
ASSETS = SKILL_DIR / "assets"

STANDINGS = ("Matched", "Observed", "Calculated", "Estimated", "Rough")
SOFT_STANDINGS = ("Estimated", "Rough")
FLOWS = (
    "income", "spending", "tax", "reimbursement", "transfer",
    "business", "valuation", "untraced", "unsorted",
)
UNSORTED = "Not sorted yet"
UNTRACED = "Untraced"

# family: grouping on the balance sheet. access: how easily it turns into spending money.
# bucket: which side of the money-flow identity the account belongs to.
Kind = namedtuple("Kind", "family debt access bucket label")
KINDS = {
    "cash": Kind("cash", False, "ready", "cash", "Cash"),
    "clearing": Kind("cash", False, "ready", "cash", "Pay or benefit statement"),
    "taxable": Kind("investments", False, "sell", "invest", "Taxable investments"),
    "pretax": Kind("retirement", False, "taxed", "invest", "Pre-tax retirement"),
    "annuity": Kind("retirement", False, "taxed", "invest", "Annuity"),
    "roth": Kind("retirement", False, "roth", "invest", "Roth"),
    "hsa": Kind("retirement", False, "purpose", "invest", "Health savings"),
    "education": Kind("investments", False, "purpose", "invest", "Education savings"),
    "property": Kind("property", False, "fixed", "property", "Home or land"),
    "vehicle": Kind("property", False, "fixed", "property", "Vehicle"),
    "other": Kind("property", False, "fixed", "property", "Other asset"),
    "card": Kind("debt", True, None, "cash", "Credit card"),
    "loan": Kind("debt", True, None, "debt", "Loan"),
    "mortgage": Kind("debt", True, None, "debt", "Mortgage"),
}
FAMILY_LABELS = OrderedDict([
    ("cash", "Cash"),
    ("investments", "Investments"),
    ("retirement", "Retirement and health accounts"),
    ("property", "Home and property"),
    ("business", "Business"),
    ("debt", "Debts"),
])
ACCESS_LABELS = OrderedDict([
    ("ready", "Ready now"),
    ("sell", "Days away, may owe tax on gains"),
    ("roth", "Roth, usually tax free"),
    ("taxed", "Taxed when withdrawn"),
    ("purpose", "Set aside for health or school"),
    ("fixed", "Only by selling or borrowing"),
    ("business", "Belongs to the business"),
])

SCHEMAS = {
    "accounts": ["account", "label", "scope", "tracking", "note"],
    "balances": ["date", "account", "owner", "kind", "currency", "value", "standing", "source"],
    "transactions": ["id", "date", "account", "amount", "currency", "description", "merchant",
                     "flow", "purpose", "pair", "source", "note"],
    "rules": ["match", "pattern", "account", "sign", "flow", "purpose", "merchant", "counter", "note"],
    "facts": ["key", "date", "value", "unit", "standing", "source", "note"],
    "taxes": ["due", "payee", "description", "amount", "status", "standing", "source"],
    "holdings": ["date", "account", "holding", "asset_class", "value", "standing", "source"],
}
FACT_UNITS = ("money", "pct", "number", "text", "date")


class DataError(Exception):
    """A problem in the household's files, worded for a person to fix."""


# ---------------------------------------------------------------- money

_PLAIN = re.compile(r"^\d+(\.\d+)?$|^\.\d+$")
_GROUPED = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")
CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "CA$", "AUD": "A$", "CHF": "CHF "}
SYMBOL_CURRENCIES = {"$": {"USD", "CAD", "AUD", "NZD", "MXN"}, "€": {"EUR"}, "£": {"GBP"}}
_ACTIVE_SYMBOL = "$"


def currency_symbol(code):
    c = (code or "USD").strip().upper()
    return CURRENCY_SYMBOLS.get(c, c + " ")


def set_currency(code):
    global _ACTIVE_SYMBOL
    _ACTIVE_SYMBOL = currency_symbol(code)
    return _ACTIVE_SYMBOL


def parse_money(text, expected_currency=None):
    """Turn bank-style text into cents. Refuses ambiguous or conflicting signs."""
    raw = str(text).strip()
    if not raw:
        raise DataError("an amount is blank")
    s = raw.replace("\u2212", "-").replace(" ", "")
    if expected_currency:
        exp = expected_currency.strip().upper()
        for sym, codes in SYMBOL_CURRENCIES.items():
            if sym in s and exp not in codes:
                raise DataError("'%s' uses %s, which does not match workspace currency %s" % (raw, sym, exp))
    s = s.replace("$", "").replace("€", "").replace("£", "")
    signs = 0
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s, signs = True, s[1:-1], signs + 1
    if s.endswith("-"):
        negative, s, signs = True, s[:-1], signs + 1
    if s and s[0] in "+-":
        if s[0] == "-":
            negative = True
        s, signs = s[1:], signs + 1
    if signs > 1:
        raise DataError("'%s' has conflicting signs" % raw)
    if not s or not (_PLAIN.match(s) or _GROUPED.match(s)):
        raise DataError("'%s' is not a plain amount such as 1234.56" % raw)
    try:
        cents = Decimal(s.replace(",", "")) * 100
    except InvalidOperation:
        raise DataError("'%s' is not a number" % raw)
    if cents != cents.to_integral_value():
        raise DataError("'%s' has fractions of a cent" % raw)
    return -int(cents) if negative else int(cents)


def cents_text(cents):
    """Plain CSV form, such as -1234.50."""
    sign = "-" if cents < 0 else ""
    return "%s%d.%02d" % (sign, abs(cents) // 100, abs(cents) % 100)


def _round(value, places):
    return Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def fmt_money(cents, places=0, signed=False, symbol=None):
    sym = _ACTIVE_SYMBOL if symbol is None else symbol
    amount = _round(Decimal(abs(cents)) / 100, places)
    body = "%s%s" % (sym, format(amount, ",.%df" % places))
    if amount == 0:
        return body
    return ("-" if cents < 0 else "+" if signed else "") + body


def fmt_short(cents, symbol=None):
    """Matches FYR.short in charts.js: $820, $9.4k, $125k, $1.32M."""
    sym = _ACTIVE_SYMBOL if symbol is None else symbol
    a = Decimal(abs(cents)) / 100
    if a < Decimal("999.5"):
        body = "%s%s" % (sym, _round(a, 0))
    elif a < 9950:
        body = "%s%sk" % (sym, _round(a / 1000, 1))
    elif a < 999500:
        body = "%s%sk" % (sym, _round(a / 1000, 0))
    else:
        body = "%s%sM" % (sym, _round(a / 1000000, 2 if a < 9995000 else 1))
    zero = _round(a, 0) == 0
    return body if cents >= 0 or zero else "-" + body


def fmt_pct(ratio, places=1):
    value = _round(Decimal(str(ratio)) * 100, places)
    return "%s%%" % (abs(value) if value == 0 else value)


def fmt_date(iso):
    d = date.fromisoformat(iso)
    return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "blank"


def is_date(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d") == text
    except (TypeError, ValueError):
        return False


def year_before(iso):
    d = date.fromisoformat(iso)
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:
        return d.replace(year=d.year - 1, day=28).isoformat()


# ---------------------------------------------------------------- privacy

SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
# Seven or more digits (even adjacent to letters like ACCT1234567890), excluding ISO dates 2025-06-30.
LONG_NUMBER = re.compile(r"(?<!\d)(?!\d{4}-\d{2}-\d{2}(?!\d))(?:\d[ -]?){6,}\d(?!\d)")
_SEP_DATE = re.compile(
    r"(?<!\d)(?:"
    r"(?P<iso_y>\d{4})-(?P<iso_m>\d{2})-(?P<iso_d>\d{2})(?:[ T_-](?P<iso_h>\d{2})[: -]?(?P<iso_mi>\d{2})[: -]?(?P<iso_s>\d{2}))?"
    r"|(?P<mdy_a>\d{1,2})-(?P<mdy_b>\d{1,2})-(?P<mdy_y>\d{4})(?:[ T_-](?P<mdy_h>\d{2})[: -]?(?P<mdy_mi>\d{2})[: -]?(?P<mdy_s>\d{2}))?"
    r"|(?P<yr1>\d{4})-(?P<yr2>\d{4})"
    r")(?!\d)"
)
_COMPACT_DATE = re.compile(
    r"(?<!\d)(?P<ymd_y>\d{4})(?P<ymd_m>\d{2})(?P<ymd_d>\d{2})"
    r"(?:[ T_-]?(?P<ymd_h>\d{2})(?P<ymd_mi>\d{2})(?P<ymd_s>\d{2})(?:\d{3})?)?(?!\d)"
)
_ACCT_PREFIX = re.compile(r"(?:acct|account|card|routing|ssn|tin|tax.?id|ref|trace|confirm|num|no\.?|\bid|#)[ _:-]*$", re.I)


def _valid_date(y, m, d):
    try:
        yi, mi, di = int(y), int(m), int(d)
        return 1900 <= yi <= 2100 and date(yi, mi, di) is not None
    except ValueError:
        return False


def _valid_hms(h, mi, s):
    if h is None:
        return True
    return 0 <= int(h) <= 23 and 0 <= int(mi) <= 59 and 0 <= int(s) <= 59


def _mask_safe_dates(text, allow_compact_dates=False):
    """Replace valid calendar dates with underscores of the same length."""
    s = str(text)

    def mask_sep(m):
        g = m.groupdict()
        if g["iso_y"]:
            ok = _valid_date(g["iso_y"], g["iso_m"], g["iso_d"]) and _valid_hms(g["iso_h"], g["iso_mi"], g["iso_s"])
        elif g["mdy_y"]:
            ok = (_valid_date(g["mdy_y"], g["mdy_a"], g["mdy_b"]) or _valid_date(g["mdy_y"], g["mdy_b"], g["mdy_a"])) \
                and _valid_hms(g["mdy_h"], g["mdy_mi"], g["mdy_s"])
        else:
            y1, y2 = int(g["yr1"]), int(g["yr2"])
            ok = 1900 <= y1 <= 2099 and y2 == y1 + 1
        return "_" * len(m.group(0)) if ok else m.group(0)

    s = _SEP_DATE.sub(mask_sep, s)
    if allow_compact_dates:
        def mask_compact(m):
            g = m.groupdict()
            if _ACCT_PREFIX.search(s[:m.start()]):
                return m.group(0)
            ok = _valid_date(g["ymd_y"], g["ymd_m"], g["ymd_d"]) and _valid_hms(g["ymd_h"], g["ymd_mi"], g["ymd_s"])
            return "_" * len(m.group(0)) if ok else m.group(0)
        s = _COMPACT_DATE.sub(mask_compact, s)
    return s


def has_long_number(text, allow_compact_dates=False):
    """True when text contains a 7+ digit sequence that is not an allowed calendar date."""
    return bool(LONG_NUMBER.search(_mask_safe_dates(text, allow_compact_dates=allow_compact_dates)))


def scrub(text):
    """Hide Social Security and account numbers. Short numbers and separated dates stay."""
    s = SSN.sub("[hidden]", str(text))
    masked = _mask_safe_dates(s, allow_compact_dates=False)
    spans = [m.span() for m in LONG_NUMBER.finditer(masked)]
    if not spans:
        return s
    parts, pos = [], 0
    for start, end in spans:
        parts.append(s[pos:start])
        parts.append("[number]")
        pos = end
    parts.append(s[pos:])
    return "".join(parts)


# ---------------------------------------------------------------- files

def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = []
        for row in reader:
            clean = {(k or "").strip(): (v or "").strip() if not isinstance(v, list) else ""
                     for k, v in row.items()}
            if any(clean.values()):
                clean["_line"] = reader.line_num
                rows.append(clean)
        return [(f or "").strip() for f in (reader.fieldnames or [])], rows


def write_csv(path, fields, rows):
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def write_text(path, text):
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    tmp.replace(path)


DEFAULT_STATE = OrderedDict([
    ("schema", 1),
    ("year", None),
    ("title", "Our year in money"),
    ("currency", "USD"),
    ("opening_date", None),
    ("closing_date", None),
    ("stage", 1),
    ("modules", OrderedDict([("retirement", False), ("health_check", False), ("letter_grades", False)])),
    ("stages_done", []),
])


class Workspace:
    """One household, one year, one folder."""

    def __init__(self, home):
        self.home = Path(home).expanduser().resolve()
        self.inbox = self.home / "inbox"
        self.data = self.home / "data"
        self.review = self.home / "review"
        self.state_path = self.home / "state.json"
        self.page = self.home / "page.html"
        self.report = self.home / "index.html"

    def table(self, name):
        return self.data / (name + ".csv")

    @property
    def imports_path(self):
        return self.data / "imports.json"

    def exists(self):
        return self.state_path.exists()

    def require(self):
        if not self.exists():
            raise DataError("No review was found in this folder. Run 'init' first, or pass --home "
                            "with the folder that holds state.json.")

    def load_state(self):
        self.require()
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except ValueError as err:
            raise DataError("state.json is damaged (%s)." % err)
        merged = json.loads(json.dumps(DEFAULT_STATE))
        modules = dict(merged["modules"], **state.get("modules", {}))
        merged.update(state)
        merged["modules"] = modules
        if not isinstance(merged["year"], int):
            raise DataError("state.json needs a year, such as 2025.")
        merged["closing_date"] = merged["closing_date"] or "%d-12-31" % merged["year"]
        merged["opening_date"] = merged["opening_date"] or year_before(merged["closing_date"])
        for key in ("opening_date", "closing_date"):
            if not is_date(merged[key]):
                raise DataError("state.json has a %s that is not YYYY-MM-DD." % key)
        return merged

    def save_state(self, state):
        write_text(self.state_path, json.dumps(state, indent=2) + "\n")

    def load_imports(self):
        if not self.imports_path.exists():
            return []
        try:
            return json.loads(self.imports_path.read_text(encoding="utf-8")).get("files", [])
        except (ValueError, AttributeError) as err:
            raise DataError("data/imports.json is damaged (%s)." % err)

    def fingerprint(self):
        """Changes whenever anything that shapes the report changes."""
        digest = hashlib.sha256()
        for name in sorted(SCHEMAS):
            path = self.table(name)
            digest.update(name.encode())
            digest.update(path.read_bytes().replace(b"\r\n", b"\n") if path.exists() else b"")
        if self.page.exists():
            digest.update(self.page.read_bytes().replace(b"\r\n", b"\n"))
        state = self.load_state()
        keep = {k: state[k] for k in ("year", "title", "currency", "opening_date", "closing_date", "modules")}
        digest.update(json.dumps(keep, sort_keys=True).encode())
        return digest.hexdigest()[:16]
