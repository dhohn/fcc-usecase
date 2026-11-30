#!/usr/bin/env python3
"""Publish a detector (Delphes card + output settings) as an RO-Crate record.

Copies the two files into DEST_DIR as delphes_card.tcl / output_settings.tcl and writes
DEST_DIR/<NAME>-ro-crate-metadata.json next to them (location ./).
Design mode (--design DESIGN.json DEST_DIR) builds the detector from a JSON edit list
against a baseline detector directory (see card_edits.py), and records the edits.
Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import List, Optional

import card_edits
import records

# Same rule as NAME_RE in tools/design_run.py (keep the two in step): the name becomes a
# REANA run name "<name>.<run_number>", so it has no "." and no leading "-" or "_".
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
CARD = "delphes_card.tcl"
SETTINGS = "output_settings.tcl"


def _resolve_baseline(ref: str, design: Path) -> Path:
    """A relative baseline is resolved against the repository root: the nearest ancestor of
    the design file that contains .git, else the working directory."""
    p = Path(ref)
    if p.is_absolute():
        return p
    for anc in design.resolve().parents:
        if (anc / ".git").exists():
            return anc / p
    return Path.cwd() / p


def _fail(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 2


def _not_a_detector_dir(dest: Path) -> Optional[str]:
    """Why an existing DEST_DIR may not be overwritten (and cleaned) by --force, or None.

    Allowed: an empty directory, or a real (not symlinked) directory holding exactly one
    *-ro-crate-metadata.json that is a detector record. Anything else (the current
    directory, the repository, a user directory) is never touched."""
    if dest.is_symlink():
        return "it is a symlink"
    if not dest.is_dir():
        return "it is not a directory"
    entries = list(dest.iterdir())
    if not entries:
        return None
    recs = [x for x in entries if x.name.endswith("-ro-crate-metadata.json") and x.is_file()
            and not x.is_symlink()]
    if len(recs) != 1:
        return "it is not an empty directory and holds %d detector records, expected 1" % len(recs)
    try:
        ident = records.dataset(records.load_record(str(recs[0]), Path("."))).get("identifier")
    except (OSError, ValueError, KeyError, TypeError):
        ident = None
    if not (isinstance(ident, str) and ident.startswith("fcc-tutorial:detector/")):
        return "%s is not a detector record" % recs[0].name
    return None


def design_mode(design: Path, dest: Path, force: bool) -> int:
    try:
        d = json.loads(design.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return _fail("design %s: cannot read: %s" % (design, e))
    if not isinstance(d, dict):
        return _fail("design %s: must be a JSON object" % design)
    for key in ("name", "baseline", "description", "edits"):
        if key not in d:
            return _fail("design %s: missing %r" % (design, key))
    if not isinstance(d["name"], str) or not NAME_RE.match(d["name"]):
        return _fail("design %s: 'name' must match %s, got %r" % (design, NAME_RE.pattern, d["name"]))
    if not isinstance(d["baseline"], str):
        return _fail("design %s: 'baseline' must be a path string, got %r" % (design, d["baseline"]))
    if not isinstance(d["edits"], list):
        return _fail("design %s: 'edits' must be a list" % design)
    if dest.name != d["name"]:
        print("warning: DEST_DIR %s is not named after the design (%s); the detector is "
              "uploaded from Analysis/ee/detectors/%s/" % (dest, d["name"], d["name"]),
              file=sys.stderr)
    if dest.exists() and not force:
        return _fail("%s exists; use --force to overwrite it" % dest)
    base = _resolve_baseline(d["baseline"], design)
    recs = sorted(base.glob("*-ro-crate-metadata.json")) if base.is_dir() else []
    if len(recs) != 1 or not all((base / f).is_file() for f in (CARD, SETTINGS)):
        return _fail("baseline %s: needs a directory with %s, %s and exactly one "
                     "*-ro-crate-metadata.json" % (base, CARD, SETTINGS))
    try:
        base_id = records.dataset(records.load_record(str(recs[0]), Path("."))).get("identifier")
    except (OSError, ValueError, KeyError) as e:
        return _fail("baseline %s: unreadable record: %s" % (recs[0], e))
    if not base_id:
        return _fail("baseline record %s has no identifier" % recs[0])
    # newline="" keeps the baseline bytes (no newline translation)
    with open(base / CARD, encoding="utf-8", newline="") as f:
        card = f.read()
    with open(base / SETTINGS, encoding="utf-8", newline="") as f:
        settings = f.read()
    try:
        new_card, new_settings = card_edits.apply(card, settings, d["edits"])
    except card_edits.EditError as e:
        print("design %s: %s" % (design, e), file=sys.stderr)
        return 1
    if d["edits"] and (new_card, new_settings) == (card, settings):
        print("design %s: the edits leave the card and output settings identical to the "
              "baseline; use \"edits\": [] to reproduce the baseline on purpose" % design,
              file=sys.stderr)
        return 1
    card, settings = new_card, new_settings
    stale = []
    if dest.exists() or dest.is_symlink():
        problem = _not_a_detector_dir(dest)
        if problem:
            print("refusing to write into %s: %s; nothing was changed" % (dest, problem),
                  file=sys.stderr)
            return 1
        stale = sorted(x for x in dest.iterdir()
                       if x.name not in (CARD, SETTINGS, "%s-ro-crate-metadata.json" % d["name"]))
    dest.mkdir(parents=True, exist_ok=True)
    for x in stale:  # only reached for a verified detector directory; symlinks are unlinked
        if x.is_dir() and not x.is_symlink():
            shutil.rmtree(str(x))
        else:
            x.unlink()
    if stale:
        print("removed from %s: %s" % (dest, ", ".join(x.name for x in stale)))
    for fname, text in ((CARD, card), (SETTINGS, settings)):
        with open(dest / fname, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    physics = {"detector": d["name"], "baseline": base_id, "edits": d["edits"]}
    if d.get("approximates"):
        physics["approximates"] = d["approximates"]
    _write_record(d["name"], d["description"], dest, physics)
    return 0


def _write_record(name: str, description: str, dest: Path, physics: dict) -> None:
    entries = []
    shas = {}
    for fname in (CARD, SETTINGS):
        p = dest / fname
        shas[fname] = records.sha256_file(p)
        entries.append(records.FileEntry(fname, p.stat().st_size, shas[fname]))
    doc = records.build_record(
        name, description, entries, [records.Location("./", False)],
        physics, {"level": "detector", "files": shas},
        identifier="fcc-tutorial:detector/" + name)
    out = dest / ("%s-ro-crate-metadata.json" % name)
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--design", type=Path, help="design file (JSON edit list against a baseline)")
    ap.add_argument("--force", action="store_true", help="design mode: overwrite an existing DEST_DIR")
    ap.add_argument("--name")
    ap.add_argument("--card", type=Path)
    ap.add_argument("--output-settings", type=Path)
    ap.add_argument("--description")
    ap.add_argument("dest", type=Path, metavar="DEST_DIR")
    args = ap.parse_args(argv)
    if args.design:
        return design_mode(args.design, args.dest, args.force)
    for opt in ("name", "card", "output_settings", "description"):
        if getattr(args, opt) is None:
            ap.error("--%s is required without --design" % opt.replace("_", "-"))

    args.dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.card, args.dest / CARD)
    shutil.copyfile(args.output_settings, args.dest / SETTINGS)
    _write_record(args.name, args.description, args.dest, {"detector": args.name})
    return 0


if __name__ == "__main__":
    sys.exit(main())
