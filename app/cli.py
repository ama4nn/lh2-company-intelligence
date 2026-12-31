"""Command line: python -m app.cli run   (add --fake-sheet /data/sheet.csv to test offline)"""

import argparse
import os
import sys
from functools import partial

import uvicorn

from app import config, db, evaluate, pipeline
from app.google_sheet import GoogleGrid
from app.sheet import FakeGrid, Sheet


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="process every waiting row in the Sheet")
    run.add_argument("--fake-sheet", metavar="CSV", help="use a CSV file instead of Google Sheets")
    run.add_argument("--trigger", default="cli")
    test = commands.add_parser("evaluate", help="compare the AI with your own labels")
    test.add_argument("labels", metavar="CSV")
    commands.add_parser("serve", help="start the API and dashboard")
    args = parser.parse_args()
    if args.command == "serve":
        # All interfaces: inside a container the host decides what is reachable.
        uvicorn.run("app.api:app", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))  # noqa: S104
        return 0
    try:
        settings = config.load()
        with db.connect(settings.database_url) as conn:
            db.migrate(conn)
            log = partial(print, flush=True)
            if args.command == "evaluate":
                print(evaluate.run(conn, settings, args.labels, log))
                return 0

            def open_sheet() -> Sheet:
                return Sheet(FakeGrid(args.fake_sheet) if args.fake_sheet
                             else GoogleGrid(settings.sheet_id, settings.sheet_tab))

            pipeline.run(conn, settings, open_sheet, args.trigger, log)
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {config.redact(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
