"""Command-line interface.

    coiscope gui                            # desktop application (default)
    coiscope run -i Final_sample.xls -o scored.xlsx --email you@uni.edu
    coiscope discover --from 2000 --to 2015 --email you@uni.edu
    coiscope export-db -o all_scores.xlsx   # export the accumulated database
    coiscope validate                       # reproduce the benchmark scores
    coiscope score-url <edgar-url> --bank JPM --email you@uni.edu
    coiscope serve                          # browser interface (optional)
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__, RULESET_VERSION
from .config import Config
from .excel_io import read_deals, write_results
from .pipeline import Pipeline
from .server import serve, DEFAULT_PORT
from .validation import validate_benchmarks


def _config_from_args(args) -> Config:
    cfg = Config.load()
    if getattr(args, "email", None):
        cfg.contact = args.email
    if getattr(args, "rps", None):
        cfg.requests_per_second = args.rps
    if getattr(args, "strict_past_fees", False):
        cfg.count_unquantified_past_fees = False
    return cfg


def _cmd_serve(args) -> int:
    serve(port=args.port, open_browser=not args.no_browser,
          config=_config_from_args(args), db_path=args.db)
    return 0


def _cmd_gui(args) -> int:
    from .gui import launch
    launch(config=_config_from_args(args), db_path=args.db)
    return 0


def _cmd_discover(args) -> int:
    from .db import CoiDatabase
    from .discovery import DiscoveryQuery, discover_into_db
    cfg = _config_from_args(args)
    if not cfg.contact:
        print("error: --email is required for EDGAR access.", file=sys.stderr)
        return 2
    query = DiscoveryQuery(year_from=args.year_from, year_to=args.year_to,
                           forms=[f.strip() for f in args.forms.split(",")],
                           company_contains=args.company or "",
                           limit=args.limit)
    db = CoiDatabase(args.db)
    stats = discover_into_db(query, db, config=cfg, progress=print)
    print(f"\nFound {stats['found']} filings — {stats['created']} new deals "
          f"added to {args.db}, {stats['existing']} already known.")
    return 0


def _cmd_export_db(args) -> int:
    from .db import CoiDatabase
    from .excel_io import export_database
    db = CoiDatabase(args.db)
    pipeline = Pipeline(_config_from_args(args))
    out = export_database(args.output, db, pipeline.run_manifest(),
                          only_scored=args.only_scored)
    print(f"Database exported → {out}")
    return 0


def _cmd_run(args) -> int:
    cfg = _config_from_args(args)
    if not cfg.contact:
        print("error: a contact e-mail is required (--email you@university.edu); "
              "the SEC requires it in the User-Agent of automated requests.",
              file=sys.stderr)
        return 2
    deals = read_deals(args.input)
    if args.offset:
        deals = deals[args.offset:]
    if args.limit:
        deals = deals[: args.limit]
    print(f"COIScope v{__version__} (rule set {RULESET_VERSION}) — "
          f"{len(deals)} deals from {args.input}")
    db = None
    if not args.no_db:
        from .db import CoiDatabase
        db = CoiDatabase(args.db)
        db.upsert_many(deals, source="spreadsheet", source_detail=args.input)
    pipeline = Pipeline(cfg, db=db)

    def progress(i, total, result):
        if result.status == "ok":
            c = result.card
            line = (f"fees {c.fees_score}  ties {c.ties_score}  "
                    f"[{c.confidence}]" + ("  " + ",".join(c.flags) if c.flags else ""))
        else:
            line = f"{result.status.upper()}: {result.error[:100]}"
        print(f"[{i}/{total}] row {result.deal.row}  "
              f"{(result.deal.target_name or '')[:38]:38s} {line}")

    results = pipeline.run(deals, progress=progress)
    out = write_results(args.output, results, pipeline.run_manifest())
    ok = sum(1 for r in results if r.status == "ok")
    print(f"\nDone: {ok}/{len(results)} scored → {out}")
    return 0


def _cmd_validate(args) -> int:
    results = validate_benchmarks(config=_config_from_args(args))
    all_ok = True
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        all_ok &= r.passed
        print(f"{mark}  {r.name}\n      expected fees={r.expected_fees} "
              f"ties={r.expected_ties} | got fees={r.got_fees} ties={r.got_ties}")
    print("\nAll benchmarks reproduced." if all_ok
          else "\nBENCHMARK FAILURES — do not use results until resolved.")
    return 0 if all_ok else 1


def _cmd_score_url(args) -> int:
    cfg = _config_from_args(args)
    if not cfg.contact:
        print("error: --email is required for EDGAR access.", file=sys.stderr)
        return 2
    pipeline = Pipeline(cfg)
    from .pipeline import DealInput
    result = pipeline.process_deal(DealInput(row=1, url=args.url,
                                             advisor_code=args.bank or ""))
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.status == "ok" else 1


def _never_fail_on_a_character() -> None:
    """Let no character stop a run for want of a way to print it.

    The messages use "→" and "—". A Windows terminal on a legacy code page,
    or output sent to a file there, is encoded in cp1252, which has no "→":
    print() raised UnicodeEncodeError and the command ended in a traceback
    after the work was done. Such a character is now shown as "?".
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError):
                pass


def main(argv=None) -> int:
    _never_fail_on_a_character()
    parser = argparse.ArgumentParser(
        prog="coiscope",
        description="COIScope — conflict-of-interest disclosure analysis for "
                    "M&A fairness opinions (SEC EDGAR).")
    parser.add_argument("--version", action="version",
                        version=f"COIScope {__version__} (rule set {RULESET_VERSION})")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("gui", help="launch the desktop application (recommended)")
    p.add_argument("--db", default="coiscope.db", help="database file")
    p.add_argument("--email", help="contact e-mail for the SEC User-Agent")
    p.set_defaults(func=_cmd_gui)

    p = sub.add_parser("serve", help="launch the browser interface (optional)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--db", default="coiscope.db", help="database file")
    p.add_argument("--email", help="contact e-mail for the SEC User-Agent")
    p.set_defaults(func=_cmd_serve)

    p = sub.add_parser("run", help="score a deal spreadsheet headlessly")
    p.add_argument("-i", "--input", required=True,
                   help="deal list (.xlsx/.xls/.csv) with SEC links")
    p.add_argument("-o", "--output", default="coiscope_scores.xlsx")
    p.add_argument("--email", help="contact e-mail for the SEC User-Agent")
    p.add_argument("--limit", type=int, help="score at most N deals")
    p.add_argument("--offset", type=int, default=0, help="skip the first N deals")
    p.add_argument("--rps", type=float, help="EDGAR requests per second (default 5)")
    p.add_argument("--strict-past-fees", action="store_true",
                   help="require dollar amounts for the Past-Fees sub-item")
    p.add_argument("--db", default="coiscope.db",
                   help="database file to persist results into")
    p.add_argument("--no-db", action="store_true",
                   help="do not persist results to the database")
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("discover",
                       help="search EDGAR form indexes for M&A filings")
    p.add_argument("--from", dest="year_from", type=int, required=True)
    p.add_argument("--to", dest="year_to", type=int, required=True)
    p.add_argument("--forms", default="DEFM14A,SC 14D9",
                   help="comma-separated form types")
    p.add_argument("--company", help="company-name substring filter")
    p.add_argument("--limit", type=int, help="stop after N filings")
    p.add_argument("--db", default="coiscope.db")
    p.add_argument("--email", help="contact e-mail for the SEC User-Agent")
    p.set_defaults(func=_cmd_discover)

    p = sub.add_parser("export-db",
                       help="export the accumulated database to Excel")
    p.add_argument("-o", "--output", default="coiscope_database.xlsx")
    p.add_argument("--db", default="coiscope.db")
    p.add_argument("--only-scored", action="store_true")
    p.set_defaults(func=_cmd_export_db)

    p = sub.add_parser("validate", help="reproduce the published benchmark scores")
    p.add_argument("--strict-past-fees", action="store_true")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("score-url", help="score a single EDGAR filing URL")
    p.add_argument("url")
    p.add_argument("--bank", help="advisor code, e.g. JPM or HOULIHAN-LOKEY")
    p.add_argument("--email", help="contact e-mail for the SEC User-Agent")
    p.set_defaults(func=_cmd_score_url)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
