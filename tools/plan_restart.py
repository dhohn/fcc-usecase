#!/usr/bin/env python3
"""Plan a restart from the recipe and a run crate: which steps re-run when an input changes.

  plan_restart.py RUN_CRATE --recipe recipe/ro-crate-metadata.json --change PORT=REF [--json]

The stand-in for DRPHub's restart. PORT is an input port of a step the run holds, as a port id
(#port-stage-in-detector-detector) or as step:port (stage-in-detector:detector); REF is what
replaces it (a record or a file or directory path; a record's identifier is reported).
--change can be repeated. Output (JSON with --json):

  rerun     the steps owning a changed port and everything downstream of them, in recipe order,
            restricted to the steps of the run (its entry workflow)
  reuse     output port id -> identifiers of the run's records that the re-run steps read from
            steps that do not re-run: they are reused as they are
  stage_in  input port id of a re-run step -> the same identifiers, to be staged in for it
  changed   changed port id -> the identifier of what replaces it (REF when it is no record)
  notes     remarks, e.g. a step the run lacks a record of (it failed) that must re-run too

A port the run never consumed fails, naming the available ports.

Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_crate  # noqa: E402  (puts Analysis/ee/reana on the path)
import recipe as recipe_mod  # noqa: E402
import records  # noqa: E402


def _identifier(ref: str) -> str:
    """The identifier of the record REF names (a record file, or a directory holding one);
    REF itself when it is not a local record."""
    p = Path(ref)
    if p.is_dir():
        found = sorted(p.glob("*-ro-crate-metadata.json"))
        p = found[0] if len(found) == 1 else p
    try:
        return records.dataset(json.loads(p.read_text(encoding="utf-8")))["identifier"]
    except (OSError, ValueError, KeyError, TypeError):
        if "/" in ref or ref.endswith(".json"):
            print("plan_restart: warning: %s looks like a path but is not a record; it is "
                  "reported as given" % ref, file=sys.stderr)
        return ref


def plan(recipe: recipe_mod.Recipe, crate: run_crate.RunCrate, changes: Dict[str, str]) -> dict:
    held = set(crate.steps())
    steps = [s for s in recipe.steps() if s.name in held]
    in_ports = {p.id: "%s:%s" % (s.name, p.name) for s in steps for p in s.inputs}
    by_short = {v: k for k, v in in_ports.items()}

    changed: Dict[str, str] = {}
    for key, ref in changes.items():
        pid = key if key in in_ports else by_short.get(key)
        if pid is None:
            raise ValueError("unknown port %r: the run never consumed it; available ports: %s"
                             % (key, ", ".join(sorted(by_short))))
        changed[pid] = _identifier(ref)

    # a reused source step that is held but produced no record (it failed) cannot be reused
    notes: List[str] = []
    failed = [m for m in crate.missing_steps() if m in held]
    again_from = {recipe.step_of(p) for p in changed}
    lost: set = set()
    while True:  # a failed step that must re-run may itself read from a failed step
        probe = {n for n in recipe.downstream(sorted(again_from | lost)) if n in held}
        more = {recipe.step_of(src) for src, dst in recipe.connections()
                if recipe.step_of(dst) in probe and recipe.step_of(src) not in probe
                and recipe.step_of(src) in failed and dst not in changed}
        if not more:
            break
        lost |= more
    for n in sorted(lost):
        notes.append("step %s produced no record in the run, so it re-runs (with its downstream)" % n)
    rerun = [n for n in recipe.downstream(sorted(again_from | lost)) if n in held]
    again = set(rerun)
    reuse: Dict[str, List[str]] = {}
    stage_in: Dict[str, List[str]] = {}
    for src, dst in recipe.connections():
        if recipe.step_of(dst) not in again or recipe.step_of(src) in again \
                or recipe.step_of(src) not in held or dst in changed:
            continue
        ids = sorted(r["identifier"] for r in crate.records() if r["port"] == src)
        if ids:
            reuse[src] = ids
            stage_in[dst] = ids
    return {"rerun": rerun, "reuse": reuse, "stage_in": stage_in, "changed": changed, "notes": notes}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_crate")
    ap.add_argument("--recipe", default=recipe_mod.DEFAULT)
    ap.add_argument("--change", action="append", default=[], metavar="PORT=REF")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    changes: Dict[str, str] = {}
    for c in args.change:
        if "=" not in c:
            ap.error("--change needs PORT=REF, got %r" % c)
        port, ref = c.split("=", 1)
        changes[port] = ref
    if not changes:
        ap.error("give at least one --change PORT=REF")
    try:
        out = plan(recipe_mod.load(args.recipe), run_crate.load(args.run_crate), changes)
    except (ValueError, OSError, KeyError) as e:
        print("plan_restart: %s" % e, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print("re-run:   " + ", ".join(out["rerun"]))
        for n in out["notes"]:
            print("note:     " + n)
        for title in ("changed", "reuse", "stage_in"):
            for port, val in out[title].items():
                print("%-9s %s: %s" % (title, port, val if isinstance(val, str) else ", ".join(val)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
