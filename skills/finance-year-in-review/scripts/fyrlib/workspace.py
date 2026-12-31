"""Set up a folder, keep its place, and roll it into the next year."""

import hashlib
import json
import platform
import shutil
import sys
from pathlib import Path

from . import __version__
from .common import (ASSETS, DEFAULT_STATE, SCHEMAS, SKILL_DIR, DataError, Workspace, read_csv, scrub, write_csv, write_text)
from .inbox import TEXT_TYPES

NOTES = "## Notes\n"
STAGES = {1: "What we own and owe", 2: "Money in and out", 3: "The full review"}


def init(ws, year, title=None, retirement=False, currency="USD"):
    """Create what is missing. Never replaces a file that exists."""
    if not 1990 <= year <= 2100:
        raise DataError("The year should look like 2025.")
    cur = (currency or "USD").strip().upper()
    if len(cur) != 3 or not cur.isalpha():
        raise DataError("Currency should be a 3-letter code such as USD, EUR or GBP.")
    if ws.exists() and ws.load_state()["year"] != year:
        raise DataError("This folder already holds the %d review. Use rollover for a new year." % ws.load_state()["year"])
    made, kept = [], []

    def place(path, write):
        if path.exists():
            kept.append(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            write(path)
            made.append(path)
    for folder in (ws.inbox, ws.data, ws.review):
        folder.mkdir(parents=True, exist_ok=True)
    state = json.loads(json.dumps(DEFAULT_STATE))
    state["year"] = year
    state["title"] = title or state["title"]
    state["currency"] = cur
    state["modules"]["retirement"] = retirement
    place(ws.state_path, lambda p: ws.save_state(state))
    for name in SCHEMAS:
        place(ws.table(name), lambda p, n=name: shutil.copyfile(ASSETS / "templates" / (n + ".csv"), p))
    place(ws.imports_path, lambda p: write_text(p, '{\n  "files": []\n}\n'))
    place(ws.page, lambda p: shutil.copyfile(ASSETS / "page.html", p))
    place(ws.home / "AGENTS.md", lambda p: shutil.copyfile(ASSETS / "templates" / "AGENTS.md", p))
    place(ws.home / "CLAUDE.md", lambda p: write_text(p, "Read AGENTS.md in this folder and follow it.\n"))
    place(ws.home / ".gitignore", lambda p: write_text(p, "# Private money records. Never commit anything here.\n*\n"))
    update_status(ws)
    return made, kept


def next_step(ws):
    state, imports = ws.load_state(), ws.load_imports()
    files = [p for p in ws.inbox.rglob("*") if p.is_file() and not p.is_symlink() and not p.name.startswith(".")
             and p.suffix.lower() in TEXT_TYPES] if ws.inbox.is_dir() else []
    # Ignore exact byte copies (e.g. "bank (1).csv") when counting unmapped downloads.
    seen_sha = set()
    unique_files = []
    for p in sorted(files, key=lambda x: (len(x.name), x.name)):
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        if sha not in seen_sha:
            seen_sha.add(sha)
            unique_files.append(p)
    count = lambda name: len(read_csv(ws.table(name))[1]) if ws.table(name).exists() else 0
    known = {e.get("file") for e in imports}
    waiting = [p for p in unique_files if p.relative_to(ws.inbox).as_posix() not in known]
    txns = read_csv(ws.table("transactions"))[1] if ws.table("transactions").exists() else []
    current_txns = [r for r in txns if not r["source"].startswith("carried:")]
    if not count("balances"):
        return "Collect year-end balances for each account and enter them in data/balances.csv."
    if 1 not in state["stages_done"]:
        return "Run check, then build --stage 1."
    if not current_txns and not unique_files:
        return "The balance sheet is finished. To go further, download the year's transactions into inbox/."
    if waiting:
        return "%d file(s) in inbox/ are not mapped. Run scan --write-map." % len(waiting)
    if "CONFIRM" in json.dumps(imports):
        return "Replace every CONFIRM in data/imports.json, then run import."
    if not current_txns:
        return "Run import."
    if 2 not in state["stages_done"]:
        return "Run unsorted, add rules, run import again, then build --stage 2."
    if 3 not in state["stages_done"]:
        return "Add facts, holdings and taxes, then build --stage 3."
    return "The report is finished. Do the checks in audit.md, or start next year with rollover."


def update_status(ws, counts=None):
    """Rewrite the top of STATUS.md. Everything under Notes belongs to the household and is kept."""
    state, path = ws.load_state(), ws.home / "STATUS.md"
    notes = NOTES + "\nWrite open questions, decisions and promises here. This part is never overwritten.\n"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if NOTES in text:
            notes = NOTES + text.split(NOTES, 1)[1]
        else:
            notes += "\n" + text
    if counts is None and (ws.home / "audit.json").exists():
        counts = json.loads((ws.home / "audit.json").read_text(encoding="utf-8")).get("counts")
    lines = ["# Where we are, %d" % state["year"], ""]
    lines += ["- [%s] Stage %d. %s" % ("x" if n in state["stages_done"] else " ", n, name) for n, name in STAGES.items()]
    lines += ["", "Next step. " + next_step(ws), ""]
    if counts:
        lines += ["Last audit. " + ", ".join("%d %s" % (n, s) for s, n in counts.items() if n) + ".", ""]
    write_text(path, "\n".join(lines) + "\n" + notes)


def rollover(ws, target):
    """Start next year in a new folder. This year's closing balances become its opening balances."""
    state, new = ws.load_state(), Workspace(target)
    if new.home == ws.home:
        raise DataError("Give next year its own folder.")
    if new.home.exists() and not new.home.is_dir():
        raise DataError("%s exists and is not a folder. Nothing was changed." % new.home)
    if new.home.is_dir() and any(new.home.iterdir()):
        raise DataError("%s is not empty. Choose a new or empty folder for next year. Nothing was changed." % new.home)
    if 1 not in state["stages_done"]:
        raise DataError("Finish and build this year before starting the next one.")
    year = state["year"] + 1
    init(new, year, state["title"], state["modules"]["retirement"])
    fresh = json.loads(new.state_path.read_text(encoding="utf-8"))
    fresh.update(currency=state["currency"], modules=state["modules"], opening_date=state["closing_date"])
    new.save_state(fresh)
    for name in ("accounts", "balances", "rules"):
        shutil.copyfile(ws.table(name), new.table(name))
    # Start next year from the stock page template so last year's story never leaks forward; keep old copy for reference.
    shutil.copyfile(ws.page, new.home / "last_year_page.html")
    _, rows = read_csv(ws.table("transactions"))
    carried = [dict(r, source=r["source"] if r["source"].startswith("carried:") else "carried:%d %s" % (
        state["year"], r["source"])) for r in rows if state["opening_date"] < r["date"] <= state["closing_date"]]
    write_csv(new.table("transactions"), SCHEMAS["transactions"], carried)
    # Facts about people and pensions last. Yearly figures such as required withdrawals must be looked up again.
    _, facts = read_csv(ws.table("facts"))
    lasting = [f for f in facts if f["key"].split(":")[0] in ("survivor_pct", "survivor_spending_pct", "planned_withdrawal")]
    write_csv(new.table("facts"), SCHEMAS["facts"], lasting)
    _, taxes = read_csv(ws.table("taxes"))
    write_csv(new.table("taxes"), SCHEMAS["taxes"], [t for t in taxes if t["status"] == "unpaid"])
    mapping = [dict(e, file="CONFIRM new file like " + scrub(e["file"])) for e in ws.load_imports() if not e.get("ignore")]
    write_text(new.data / "last_year_imports.json", json.dumps({"files": mapping}, indent=2) + "\n")
    update_status(new)
    dropped = sorted({f["key"] for f in facts} - {f["key"] for f in lasting})
    return new, len(carried), dropped


def doctor(ws):
    """Check the machine and the folder. Returns (lines, ok)."""
    lines, ok = ["Engine %s on Python %s" % (__version__, platform.python_version())], True
    if sys.version_info < (3, 9):
        lines.append("PROBLEM  Python 3.9 or newer is needed.")
        ok = False
    else:
        lines.append("ok       Python is new enough. No other software is needed.")
    needed = ["page.css", "charts.js", "page_template.html", "page.html", "benchmarks.json"] + [
        "templates/%s.csv" % n for n in SCHEMAS]
    lost = [n for n in needed if not (ASSETS / n).exists()]
    lines.append("PROBLEM  The skill is missing %s." % ", ".join(lost) if lost else "ok       All skill files are present.")
    ok = ok and not lost
    where = str(ws.home).lower()
    synced = [n for n in ("icloud", "mobile documents", "dropbox", "onedrive", "google drive", "googledrive", "cloudstorage") if n in where]
    if synced:
        lines.append("note     This folder looks synced to a cloud service (%s)." % synced[0])
    elif platform.system() == "Darwin" and any(p in where for p in ("/desktop", "/documents")):
        lines.append("note     On macOS, Desktop and Documents may sync to iCloud. Check iCloud Drive settings if you want this strictly local.")
    else:
        lines.append("ok       The folder path does not look like a synced cloud folder.")
    repo = next((p for p in [ws.home] + list(ws.home.parents) if (p / ".git").exists()), None)
    if repo:
        lines.append("note     This folder sits inside a git repository. Keep real records somewhere else.")
    home_dir = Path.home().resolve()
    in_skill = ws.home == SKILL_DIR or SKILL_DIR in ws.home.parents
    if ws.exists():
        lines.append("ok       A %d review lives here." % ws.load_state()["year"])
        lines.append("next     " + next_step(ws))
    else:
        non_empty = ws.home.is_dir() and any(not p.name.startswith(".") for p in ws.home.iterdir())
        bad_spot = (bool(synced) or bool(repo) or in_skill or ws.home == home_dir
                    or ws.home.name.lower() == "downloads"
                    or (platform.system() == "Darwin" and any(p in where for p in ("/desktop", "/documents")))
                    or non_empty)
        if bad_spot:
            if in_skill:
                lines.append("note     This is the skill folder itself. Keep personal records in a separate folder.")
            elif ws.home == home_dir or ws.home.name.lower() == "downloads":
                lines.append("note     Keep money records in their own dedicated folder rather than directly in %s." % ws.home.name)
            elif non_empty:
                lines.append("note     This folder already holds other files and no review.")
            lines.append("suggest  Recommend creating a fresh private folder (such as ~/Money YYYY), or ask where they want it to live, then run init --home <folder> --year YYYY.")
        else:
            lines.append("ok       This folder is empty and looks suitable for a new review.")
            lines.append("next     Confirm using this folder (or another they prefer) and run init --year YYYY.")
    return lines, ok
