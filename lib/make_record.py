#!/usr/bin/env python3
"""Write an RO-Crate record for a sample from its files (hashed locally).

Values of --prop and --def are parsed as JSON when possible, else kept as strings.
Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

import records


def parse_pairs(items: List[str]) -> dict:
    out = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise SystemExit("expected KEY=VALUE, got %r" % item)
        try:
            out[key] = json.loads(value)
        except ValueError:
            out[key] = value
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", required=True)
    ap.add_argument("--description", required=True)
    ap.add_argument("--location", action="append", default=[], help="public base URL")
    ap.add_argument("--token-location", action="append", default=[], help="base URL needing a token")
    ap.add_argument("--prop", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--def", dest="defs", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--keyword", action="append", default=[], metavar="URI")
    ap.add_argument("--based-on", action="append", default=[], metavar="IDENT",
                    help="identifier of a record this one is based on")
    ap.add_argument("--identifier", help="record identifier (default fcc-tutorial:<name>)")
    ap.add_argument("--out", required=True)
    ap.add_argument("files", nargs="+", metavar="FILE")
    args = ap.parse_args(argv)

    entries = []
    for f in args.files:
        p = Path(f)
        entries.append(records.FileEntry(p.name, p.stat().st_size, records.sha256_file(p)))
    locs = ([records.Location(u, False) for u in args.location]
            + [records.Location(u, True) for u in args.token_location])
    doc = records.build_record(args.name, args.description, entries, locs,
                               parse_pairs(args.prop), parse_pairs(args.defs),
                               keywords=args.keyword, based_on=args.based_on, identifier=args.identifier)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
