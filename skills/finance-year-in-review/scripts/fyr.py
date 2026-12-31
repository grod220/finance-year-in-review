#!/usr/bin/env python3
"""Command line for the finance-year-in-review skill. Standard library only."""

import argparse
import sys

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 or newer is needed. This is Python %d.%d." % sys.version_info[:2])

from fyrlib import auditfile, checks, inbox, ledger, page, workspace  # noqa: E402
from fyrlib.common import DataError, Workspace, read_csv, set_currency, write_text  # noqa: E402


def show(results, everything=False):
    for i in results.items:
        if everything or i["status"] != checks.PASS:
            print("%-14s %s. %s" % (i["status"].upper(), i["title"], i["detail"]))
    print("\n" + ", ".join("%d %s" % (n, s) for s, n in results.counts().items() if n))


def examine(ws, with_page=True):
    results, model = checks.run_core(ws)
    if model and with_page:
        checks.run_page(ws, model, results)
        checks.run_review(ws, model, results)
    return results, model


def cmd_doctor(ws, args):
    lines, ok = workspace.doctor(ws)
    print("\n".join(lines))
    return 0 if ok else 1


def cmd_init(ws, args):
    made, kept = workspace.init(ws, args.year, args.title, args.retirement, args.currency)
    print("Created %d file(s). Left %d existing file(s) alone." % (len(made), len(kept)))
    print("Next step. " + workspace.next_step(ws))
    return 0


def cmd_scan(ws, args):
    ws.require()
    text, _ = inbox.scan(ws, args.write_map, not args.no_samples)
    print(text)
    workspace.update_status(ws)
    return 0


def cmd_import(ws, args):
    ws.require()
    print(inbox.run_import(ws))
    print()
    print(ledger.unsorted_groups(read_csv(ws.table("transactions"))[1]))
    workspace.update_status(ws)
    return 0


def cmd_unsorted(ws, args):
    set_currency(ws.load_state()["currency"])
    print(ledger.unsorted_groups(read_csv(ws.table("transactions"))[1], args.limit))
    return 0


def cmd_check(ws, args):
    results, _ = examine(ws)
    show(results, args.all)
    return 1 if results.failed() else 0


def cmd_audit(ws, args):
    results, model = examine(ws)
    if model:
        auditfile.write(ws, model, results)
        results, model = examine(ws)
    auditfile.write(ws, model, results)
    show(results, args.all)
    print("Saved audit.md and audit.json.")
    return 1 if results.failed() else 0


def cmd_build(ws, args):
    prev_state = ws.load_state()
    state = dict(prev_state)
    changed_stage = bool(args.stage and args.stage != prev_state["stage"])
    if changed_stage:
        state["stage"] = args.stage
        ws.save_state(state)
    results, model = checks.run_core(ws)
    text = None
    if model:
        try:
            page.compile_body(ws, model)
        except DataError as err:
            results.add("prose", "Every number in the text comes from the data", checks.FAIL, str(err))
        checks.run_review(ws, model, results)
    blocking = results.failed(blocking_only=True)
    review_failed = any(i["id"] in ("spot_check", "blind_check") and i["status"] == checks.FAIL for i in results.items)
    prose_failed = any(i["id"] == "prose" for i in blocking)
    privacy_failed = any(i["id"] == "privacy" for i in blocking)
    if model and not prose_failed and not privacy_failed and (args.draft or (not blocking and not review_failed)):
        candidate = page.render(ws, model, blocking + ([i for i in results.items if i["id"] in ("spot_check", "blind_check") and i["status"] == checks.FAIL] if args.draft else []))
        found_net = checks.NETWORK.search(candidate)
        if found_net:
            results.add("offline", "The report page makes no network requests", checks.FAIL,
                        "Found '%s'." % found_net.group(0))
        else:
            text = candidate
    if text is None:
        if changed_stage:
            ws.save_state(prev_state)
        show(results)
        if privacy_failed:
            print("index.html was NOT written. Privacy failures cannot be bypassed with --draft.")
        else:
            print("index.html was NOT written. Fix the failures, or use --draft to see a marked draft.")
        return 1
    write_text(ws.report, text)
    if not blocking and not review_failed and state["stage"] not in state["stages_done"]:
        state["stages_done"] = sorted(set(state["stages_done"]) | {state["stage"]})
        ws.save_state(state)
    code = cmd_audit(ws, args)
    print("Wrote index.html%s. Open it in any browser." % (" as a DRAFT" if (blocking or review_failed) else ""))
    return code


def cmd_rollover(ws, args):
    new, carried, dropped = workspace.rollover(ws, args.to)
    print("Started %d in %s" % (new.load_state()["year"], new.home))
    print("Carried balances, rules and %d transactions for comparison." % carried)
    if dropped:
        print("Look these up again for the new year: " + ", ".join(dropped))
    return 0


def cmd_status(ws, args):
    ws.require()
    workspace.update_status(ws)
    print((ws.home / "STATUS.md").read_text(encoding="utf-8"))
    return 0


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--home", default=".", help="the household folder (default: this folder)")
    parser = argparse.ArgumentParser(prog="fyr.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, run, text):
        p = sub.add_parser(name, parents=[common], help=text)
        p.set_defaults(run=run)
        return p
    add("doctor", cmd_doctor, "check this computer and folder")
    p = add("init", cmd_init, "set up a folder, never replacing anything")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--title")
    p.add_argument("--currency", default="USD", help="3-letter currency code such as USD, EUR or GBP")
    p.add_argument("--retirement", action="store_true", help="turn on the retirement section")
    p = add("scan", cmd_scan, "describe the files in inbox/ with numbers masked")
    p.add_argument("--write-map", action="store_true", help="draft data/imports.json entries for new files")
    p.add_argument("--no-samples", action="store_true", help="leave out the two masked sample rows")
    add("import", cmd_import, "turn inbox/ files into transactions.csv and apply rules")
    p = add("unsorted", cmd_unsorted, "list what still needs a rule")
    p.add_argument("--limit", type=int, default=25)
    p = add("check", cmd_check, "run every check without writing anything")
    p.add_argument("--all", action="store_true", help="show passes too")
    p = add("audit", cmd_audit, "run every check and save audit.md and audit.json")
    p.add_argument("--all", action="store_true", help="show passes too")
    p = add("build", cmd_build, "write index.html, then audit it")
    p.add_argument("--stage", type=int, choices=(1, 2, 3))
    p.add_argument("--draft", action="store_true", help="write a marked draft even if checks fail")
    p.add_argument("--all", action="store_true", help="show passes too")
    p = add("rollover", cmd_rollover, "start next year from this year's closing balances")
    p.add_argument("--to", required=True, help="a new folder for next year")
    add("status", cmd_status, "show where things stand")
    args = parser.parse_args(argv)
    try:
        return args.run(Workspace(args.home), args)
    except DataError as err:
        print("STOPPED. %s" % err, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
