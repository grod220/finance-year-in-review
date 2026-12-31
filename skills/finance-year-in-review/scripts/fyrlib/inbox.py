"""Look at messy exports, then turn them into one clean transactions.csv.

scan() reports shapes and counts with numbers masked, so an agent can plan
without reading a full statement. run_import() does the row-level work locally.
"""

import csv
import hashlib
import io
import json
import re
from collections import Counter, OrderedDict, defaultdict
from datetime import datetime

from . import ledger
from .common import SCHEMAS, SSN, DataError, cents_text, parse_money, read_csv, scrub, set_currency, write_csv, write_text

DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y", "%Y%m%d")
TEXT_TYPES = (".csv", ".tsv", ".txt")
ID_COL = re.compile(r"routing|account|acct|card.?no|ssn|tin|tax.?id|ref|trace|confirm|\bid$", re.I)
SUMMARY_ROW = re.compile(r"beginning balance|ending balance|total credits|total debits|summary|statement|account number|date range|\bas of\b", re.I)
SIGNED_INT = re.compile(r"^[+-]\d+$|^\(\d+\)$")


def _strip_empty_trailing_columns(lines):
    """Remove trailing columns only when they are empty across every row (e.g. Chase trailing commas)."""
    out = [list(r) for r in lines]
    while out:
        max_len = max((len(r) for r in out), default=0)
        if max_len <= 1:
            break
        if any(len(r) >= max_len and r[max_len - 1].strip() for r in out):
            break
        for r in out:
            if len(r) == max_len:
                r.pop()
    return out


def _looks_like_data(cells):
    joined = " ".join(c.strip() for c in cells if c.strip())
    if SUMMARY_ROW.search(joined):
        return False
    for c in cells:
        s = c.strip()
        if not s:
            continue
        if _date_formats([s]) or _is_decimal_amount(s) or SIGNED_INT.match(s):
            return True
    return False


def _safe_inbox_path(ws, name):
    inbox_root = ws.inbox.resolve()
    cand = (ws.inbox / name)
    if cand.is_symlink():
        raise DataError("inbox/%s is a symbolic link and will not be read." % scrub(name))
    resolved = cand.resolve()
    try:
        resolved.relative_to(inbox_root)
    except ValueError:
        raise DataError("inbox/%s points outside the inbox folder." % scrub(name))
    return resolved


def read_table(path, skip_rows=None, has_header=None):
    """Return (info, header, rows). Finds the header below any bank preamble."""
    safe_name = scrub(path.name)
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise DataError("%s could not be read as text." % safe_name)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text, encoding = raw.decode("utf-16"), "utf-16"
    sample = text[:8000]
    delimiter = max(",;\t|", key=sample.count)
    lines = _strip_empty_trailing_columns(list(csv.reader(io.StringIO(text), delimiter=delimiter)))
    widths = Counter(len(r) for r in lines if len(r) > 1 and any(c.strip() for c in r))
    if not widths:
        raise DataError("%s has no table in it." % safe_name)
    width = widths.most_common(1)[0][0]
    if skip_rows is None:
        if has_header is False:
            skip_rows = next(i for i, r in enumerate(lines) if len(r) > 1 and any(c.strip() for c in r))
        else:
            skip_rows = next(i for i, r in enumerate(lines) if len(r) >= width and any(c.strip() for c in r))
            if any(len(r) > 1 and any(c.strip() for c in r) and _looks_like_data(r) for r in lines[:skip_rows]):
                raise DataError("%s has data-like rows before line %d with different column counts. "
                                "Set skip_rows and header in data/imports.json." % (safe_name, skip_rows + 1))
    if skip_rows >= len(lines):
        raise DataError("%s has fewer than %d lines." % (safe_name, skip_rows + 1))
    first_row = [h.strip() for h in lines[skip_rows]]
    if has_header is False or (has_header is None and _looks_like_data(first_row)):
        max_cols = max((len(r) for r in lines[skip_rows:] if len(r) > 1 and any(c.strip() for c in r)), default=len(first_row))
        header = ["col%d" % (i + 1) for i in range(max(width, len(first_row), max_cols))]
        start_idx = skip_rows
        used_header = False
    else:
        header = first_row
        start_idx = skip_rows + 1
        used_header = True
    rows = []
    for number, row in enumerate(lines[start_idx:], start_idx + 1):
        if len(row) < 2 or not any(c.strip() for c in row):
            continue
        if len(row) > len(header):
            raise DataError("%s line %d has %d columns, expected %d (check unquoted commas)." % (
                safe_name, number, len(row), len(header)))
        record = {h: (row[i].strip() if i < len(row) else "") for i, h in enumerate(header)}
        record["_line"] = number
        rows.append(record)
    info = {"encoding": "utf-8 with BOM" if raw[:3] == b"\xef\xbb\xbf" else encoding.replace("-sig", ""),
            "delimiter": delimiter, "skip_rows": skip_rows, "header": used_header}
    return info, header, rows


def _date_formats(values):
    nonempty = [v for v in values if v]
    if not nonempty:
        return []
    found = []
    for fmt in DATE_FORMATS:
        try:
            for v in nonempty:
                datetime.strptime(v, fmt)
        except ValueError:
            continue
        found.append(fmt)
    return found


def _is_money(values):
    values = [v for v in values if v]
    if not values:
        return False
    try:
        for v in values[:400]:
            parse_money(v)
    except DataError:
        return False
    return True


def _is_decimal_amount(text):
    """True only for plain amounts with a decimal point or currency sign, never bare integer IDs."""
    s = (text or "").strip()
    if not s:
        return False
    if "." not in s and not any(c in s for c in "$€£"):
        return False
    try:
        parse_money(s)
        return True
    except DataError:
        return False


def describe(path):
    """Everything worth knowing about one export, without its private contents."""
    info, header, rows = read_table(path)
    out = OrderedDict(file=path.name, **info)
    out["columns"], out["rows"] = header, len(rows)
    column = {h: [r[h] for r in rows] for h in header}
    dates = {}
    for h in header:
        formats = _date_formats(column[h])
        if formats and not (formats == ["%Y%m%d"] and "date" not in h.lower()):
            dates[h] = formats
    out["date_columns"] = dates
    out["money_columns"] = [h for h in header if h not in dates and _is_money(column[h])
                            and not ID_COL.search(h) and not re.search(r"check|number|zip", h, re.I)]
    out["first"] = out["last"] = None
    if dates:
        name, formats = next(iter(dates.items()))
        parsed = sorted(datetime.strptime(v, formats[0]).date().isoformat() for v in column[name] if v)
        out["first"], out["last"] = parsed[0], parsed[-1]
        out["date_unclear"] = "%m/%d/%Y" in formats and "%d/%m/%Y" in formats
    out["_keys"] = Counter(tuple(r[h] for h in header) for r in rows)
    out["repeats"] = sum(n - 1 for n in out["_keys"].values() if n > 1)
    # Scan every non-date, non-decimal-amount cell (plus all ID columns) for sensitive numbers.
    warnings = []
    all_cells = [r[h] for r in rows for h in header if h not in dates and (ID_COL.search(h) or not _is_decimal_amount(r[h]))]
    joined = "\n".join(all_cells)
    if SSN.search(joined):
        warnings.append("holds something shaped like a Social Security number")
    if scrub(joined) != joined or any(ID_COL.search(h) for h in header):
        warnings.append("holds long numbers or identifier columns, which are masked here and removed on import")
    out["warnings"] = warnings

    def safe_cell(h, val):
        if ID_COL.search(h):
            return "[hidden]"
        if h in dates or _is_decimal_amount(val):
            return val[:40]
        return scrub(val)[:40]

    out["samples"] = [[safe_cell(h, r[h]) for h in header] for r in rows[:2]]
    return out


def suggest_mapping(d):
    """A draft entry for imports.json. A person or agent confirms account and sign."""
    lower = {c.lower(): c for c in d["columns"]}
    entry = OrderedDict(file=d["file"], account="CONFIRM", skip_rows=d["skip_rows"])
    if d.get("header") is False:
        entry["header"] = False
    dates = d["date_columns"]
    pick = next((c for c in dates if "post" in c.lower()), next(iter(dates), None))
    entry["date"] = pick
    entry["date_format"] = dates[pick][0] if pick else None
    entry["description"] = [c for c in d["columns"]
                            if re.search(r"desc|payee|memo|merchant|activity|details|name", c, re.I)][:2]
    if "debit" in lower and "credit" in lower:
        entry["debit"], entry["credit"] = lower["debit"], lower["credit"]
    else:
        money = d["money_columns"]
        entry["amount"] = next((c for c in money if "amount" in c.lower()), money[0] if money else None)
        entry["sign"] = "CONFIRM"
    status = next((c for c in d["columns"] if c.lower() == "status"), None)
    if status:
        entry["skip_if"] = {status: ["Pending"]}
    return entry


def scan(ws, write_map=False, samples=True):
    lines, described, seen = [], [], {}
    if not ws.inbox.is_dir():
        return "There is no inbox folder here yet.", []
    files = sorted(p for p in ws.inbox.rglob("*") if p.is_file() and not p.is_symlink() and not p.name.startswith("."))
    mapped = {f.get("file") for f in ws.load_imports()}
    skipped = {f.get("file") for f in ws.load_imports() if f.get("ignore")}
    if not files:
        return "The inbox is empty. Put bank, card and account downloads in it.", []
    names = {p: p.relative_to(ws.inbox).as_posix() for p in files}
    digests = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    for path in sorted(files, key=lambda p: (len(names[p]), names[p])):
        seen.setdefault(digests[path], names[path])     # the shortest name is the original, not "bank (1).csv"
    for path in files:
        name, original = names[path], seen[digests[path]]
        lines.append("")
        if name != original:
            lines.append("%s\n  Exact copy of %s. Leave it out." % (scrub(name), scrub(original)))
            continue
        if path.suffix.lower() not in TEXT_TYPES:
            advice = {
                ".pdf": "PDF statement. Extract balances or transaction tables locally (into data/ or a normalized CSV) and verify against statement totals.",
                ".xlsx": "Excel spreadsheet. Convert relevant sheets to CSV locally for import, or extract balances directly.",
                ".xls": "Spreadsheet. Convert relevant sheets to CSV locally for import, or extract balances directly.",
                ".ofx": "OFX export. Parse transactions locally into a CSV for import.",
                ".qfx": "QFX export. Parse transactions locally into a CSV for import.",
                ".qbo": "QBO export. Parse transactions locally into a CSV for import.",
                ".png": "Image/screenshot. Read figures directly into data/ tables and cite this file in source.",
                ".jpg": "Image/screenshot. Read figures directly into data/ tables and cite this file in source.",
                ".jpeg": "Image/screenshot. Read figures directly into data/ tables and cite this file in source.",
                ".heic": "Image/screenshot. Read figures directly into data/ tables and cite this file in source.",
            }
            lines.append("%s\n  %s" % (scrub(name), advice.get(path.suffix.lower(), "Non-CSV file. Extract figures or convert to CSV locally.")))
            continue
        try:
            d = describe(path)
        except DataError as err:
            lines.append("%s\n  %s" % (scrub(name), scrub(err)))
            continue
        d["file"] = name
        described.append(d)
        lines.append("%s%s" % (scrub(name), "  (ignored in imports.json)" if name in skipped
                               else "  (mapped)" if name in mapped else "  (NOT MAPPED YET)"))
        lines.append("  %d rows, %s to %s, %s, header on line %d" % (
            d["rows"], d["first"] or "no dates", d["last"] or "no dates", d["encoding"], d["skip_rows"] + 1))
        lines.append("  Columns: " + " | ".join(scrub(c) for c in d["columns"]))
        if d.get("date_unclear"):
            lines.append("  Day and month could be either way round. Confirm the date format.")
        if d["repeats"]:
            lines.append("  %d repeated row(s) inside this file. They may be genuine." % d["repeats"])
        for w in d["warnings"]:
            lines.append("  Privacy: " + w)
        if samples:
            for s in d["samples"]:
                lines.append("  Sample: " + " | ".join(s))
    overlaps = []
    for i, a in enumerate(described):
        for b in described[i + 1:]:
            if a["columns"] == b["columns"] and a["first"] and b["first"]:
                shared = sum((a["_keys"] & b["_keys"]).values())
                if shared:
                    overlaps.append("  %s and %s share %d identical rows (%s to %s). Import counts them once "
                                    "when both map to the same account." % (
                                        scrub(a["file"]), scrub(b["file"]), shared,
                                        max(a["first"], b["first"]), min(a["last"], b["last"])))
    if overlaps:
        lines += ["", "Overlaps"] + overlaps
    unmapped = [d for d in described if d["file"] not in mapped]
    if write_map and unmapped:
        entries = ws.load_imports() + [suggest_mapping(d) for d in unmapped]
        write_text(ws.imports_path, json.dumps({"files": entries}, indent=2) + "\n")
        lines += ["", "Wrote %d draft entries to data/imports.json. Replace every CONFIRM." % len(unmapped)]
    elif unmapped:
        lines += ["", "%d file(s) still need an entry in data/imports.json. "
                      "Run scan --write-map for a draft." % len(unmapped)]
    return "\n".join(lines).strip(), described


# ---------------------------------------------------------------- import

def _need(row, column, name, line):
    if column not in row:
        raise DataError("%s has no column called '%s'. Check data/imports.json." % (scrub(name), column))
    return row[column]


def read_mapped(ws, entry):
    """Yield raw legs from one mapped export: (line, date, account, cents, description)."""
    state = ws.load_state()
    expected_cur = state["currency"]
    name = entry.get("file", "")
    safe_name = scrub(name)
    path = _safe_inbox_path(ws, name)
    if not path.is_file():
        raise DataError("inbox/%s is listed in data/imports.json but is not there." % safe_name)
    if "CONFIRM" in json.dumps(entry):
        raise DataError("The entry for %s in data/imports.json still says CONFIRM." % safe_name)
    sign = entry.get("sign", "as_is")
    if sign not in ("as_is", "flip"):
        raise DataError("The sign for %s must be as_is or flip." % safe_name)
    _, _, rows = read_table(path, entry.get("skip_rows"), has_header=entry.get("header"))
    cur_col = entry.get("currency")
    for row in rows:
        line = row["_line"]
        if any(_need(row, c, name, line) in values for c, values in entry.get("skip_if", {}).items()):
            continue
        try:
            if cur_col:
                got_cur = _need(row, cur_col, name, line).strip().upper()
                if got_cur and got_cur != expected_cur:
                    raise DataError("row currency '%s' does not match workspace currency %s" % (got_cur, expected_cur))
            when = datetime.strptime(_need(row, entry["date"], name, line), entry["date_format"]).date().isoformat()
            words = " ".join(_need(row, c, name, line) for c in entry.get("description", []))
            words = re.sub(r"\s+", " ", scrub(words)).strip()
            if entry.get("legs"):
                for leg in entry["legs"]:
                    cents = parse_money(_need(row, leg["column"], name, line) or "0", expected_cur) * leg.get("sign", 1)
                    if cents:
                        yield line, when, entry["account"], cents, (leg["label"] + " " + words).strip()
                continue
            if entry.get("debit"):
                debit = _need(row, entry["debit"], name, line)
                credit = _need(row, entry["credit"], name, line)
                cents = abs(parse_money(credit or "0", expected_cur)) - abs(parse_money(debit or "0", expected_cur))
            else:
                cents = parse_money(_need(row, entry["amount"], name, line), expected_cur)
        except KeyError as err:
            raise DataError("The entry for %s in data/imports.json is missing %s." % (safe_name, err))
        except (DataError, ValueError) as err:
            raise DataError("%s line %d: %s" % (safe_name, line, err))
        yield line, when, entry["account"], -cents if sign == "flip" else cents, words or "(no description)"


def first_wanted(state, rows):
    """After a rollover last year's rows are already here, so older rows in a new download are ignored."""
    return state["opening_date"] if any(r["source"].startswith("carried:") for r in rows) else ""


def run_import(ws):
    state = ws.load_state()
    set_currency(state["currency"])
    entries = [e for e in ws.load_imports() if not e.get("ignore")]
    _, existing = read_csv(ws.table("transactions")) if ws.table("transactions").exists() else ([], [])
    rows = [r for r in existing if not r["source"].startswith(("inbox/", "mirror:"))]
    kept = len(rows)
    per_key, meta = defaultdict(lambda: defaultdict(list)), []
    late, early, floor = 0, 0, first_wanted(state, rows)
    for entry in entries:
        count = 0
        for line, when, account, cents, words in read_mapped(ws, entry):
            count += 1
            if when > state["closing_date"]:
                late += 1
                continue
            if when <= floor:
                early += 1
                continue
            per_key[(account, when, cents, words)][entry["file"]].append(line)
        meta.append((entry["file"], entry["account"], count))
    duplicates = 0
    for (account, when, cents, words), by_file in per_key.items():
        # Two identical coffees in one file are real. The same row in two overlapping files is one row.
        best = max(by_file, key=lambda f: len(by_file[f]))
        duplicates += sum(len(v) for v in by_file.values()) - len(by_file[best])
        for line in by_file[best]:
            rows.append({"date": when, "account": account, "amount": cents_text(cents),
                         "currency": state["currency"], "description": words, "merchant": "", "flow": "",
                         "purpose": "", "pair": "", "source": "inbox/%s#%d" % (scrub(best), line), "note": ""})
    rows = ledger.classify(ws, rows)
    write_csv(ws.table("transactions"), SCHEMAS["transactions"], rows)
    lines = ["%-44s %-14s %6d rows" % (scrub(f), a, c) for f, a, c in meta]
    lines.append("Kept %d rows entered by hand or carried from last year." % kept)
    lines.append("Skipped %d rows already seen in an overlapping file." % duplicates)
    if late:
        lines.append("Left out %d rows dated after %s." % (late, state["closing_date"]))
    if early:
        lines.append("Left out %d rows from last year, which was already carried over." % early)
    lines.append("transactions.csv now holds %d rows." % len(rows))
    return "\n".join(lines)
