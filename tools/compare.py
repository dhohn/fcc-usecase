#!/usr/bin/env python3
"""Compare the tracking performance of several design runs, read only from their run crates.

  compare.py RUN_CRATE... --out DIR [--no-plots] [--git-commit SHA]

Each RUN_CRATE is a run crate (tools/run_crate.py) or its directory. Writes to DIR:
comparison.json (per run: run id, detector record, detector definition, edits, headline numbers,
per-sample headlines; per design group: its runs; the like-for-like warnings), table.md,
efficiency_pt.pdf, d0_resolution_pt.pdf and z0_resolution_pt.pdf, and record.json, a product
record chained to every run's tracking record (stage_out.py --kind product). The overflow pT bin
is drawn at 75 GeV and labelled ">= 50". Efficiency: one curve per design for |cos theta| < 0.7,
counts pooled over its runs (exact). Resolutions: the 68% half-width as summary.json gives it,
one line per run and |cos theta| bin below 0.7 (line style per bin, colour per design); they
are not pooled, which would not be the half-width of the pooled residuals.

Runs are one design when their detector records have the same definition content (the same
cards), whatever the detector is called. Everything comes from the crates and the records in
them, never from folder names. matplotlib is imported only for the plots.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Analysis" / "ee" / "reana"))
import records as rec  # noqa: E402
import run_crate  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STAGE_OUT = REPO / "Analysis" / "ee" / "reana" / "stage_out.py"
COS_MAX = 0.7
OVERFLOW_X = 75.0
PLOTS = [("efficiency_pt.pdf", "efficiency", "tracking efficiency"),
         ("d0_resolution_pt.pdf", "d0_resolution_um", "d0 resolution (um)"),
         ("z0_resolution_pt.pdf", "z0_resolution_um", "z0 resolution (um)")]
COS_BINS = [(0.0, 0.5), (0.5, 0.7)]
STYLES = ["-", "--"]
BINS = ("1-2", "5-10", "20-50")


class CompareError(ValueError):
    pass


@dataclass
class Group:
    key: str                      # the definition content (digest) the detector records share
    label: str
    names: List[str] = field(default_factory=list)
    crates: List[run_crate.RunCrate] = field(default_factory=list)


def edit_short(edit: dict) -> str:
    if "set" in edit:
        s = edit["set"]
        return "%s%s=%s" % (s["module"] + "." if s.get("module") else "", s["name"], s["value"])
    if edit.get("remove") and "geometry" in edit:
        g = edit["geometry"]
        return "remove %s[%s]" % (g["label"], g["index"])
    if "replace" in edit:
        return "edit " + edit["replace"]["file"]
    return json.dumps(edit, sort_keys=True)


def edits_short(edits: list) -> str:
    return ", ".join(edit_short(e) for e in edits)


def label(detector: dict) -> str:
    """The detector's name and its edits in short form, e.g. 'IDEA_B05: B=0.5'."""
    short = edits_short(detector.get("edits") or [])
    return "%s: %s" % (detector["name"], short) if short else detector["name"]


def definition_key(detector: dict) -> str:
    """What the definition id says about the cards: its digest. The id is 'def/<name>-<digest>',
    so two detectors with identical cards under different names differ only in the name."""
    return detector["definition_id"].rsplit("-", 1)[-1]


def run_id(crate: run_crate.RunCrate) -> str:
    return tracking_record(crate)["identifier"].rsplit("/", 1)[-1]


def tracking_record(crate: run_crate.RunCrate) -> dict:
    found = crate.products("tracking-perf")
    if len(found) != 1:
        why = " (the step failed: it produced no bundle)" if "tracking-perf" in crate.missing_steps() else ""
        raise CompareError("%s has %d tracking-perf records, expected 1%s" % (crate.path, len(found), why))
    return found[0]


def summary(crate: run_crate.RunCrate) -> dict:
    files = [f for f in tracking_record(crate)["files"] if f["name"].endswith("summary.json")]
    if len(files) != 1:
        raise CompareError("%s: the tracking record has no summary.json" % crate.path)
    path = crate.file_path(files[0]["path"])
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise CompareError("%s: cannot read %s: %s" % (crate.path, files[0]["path"], e))
    if hashlib.sha256(raw).hexdigest() != files[0]["sha256"]:
        raise CompareError("%s: %s does not match the sha256 of the tracking record %s"
                           % (crate.path, files[0]["path"], tracking_record(crate)["identifier"]))
    return json.loads(raw.decode("utf-8"))


def groups(crates: List[run_crate.RunCrate]) -> List[Group]:
    """One group per detector definition content, in the order the designs first appear; a
    group's label lists the label of each name the identical cards go by."""
    out: Dict[str, Group] = {}
    labels: Dict[str, List[str]] = {}
    for c in crates:
        d = c.detector()
        g = out.setdefault(definition_key(d), Group(definition_key(d), "", [], []))
        g.crates.append(c)
        if d["name"] not in g.names:
            g.names.append(d["name"])
            labels.setdefault(g.key, []).append(label(d))
    for g in out.values():
        g.label = " = ".join(labels[g.key])
    return list(out.values())


def _level(doc: dict) -> Optional[str]:
    try:
        return json.loads(rec.definition(doc)["text"]).get("level")
    except (ValueError, TypeError, KeyError):
        return None


# what a design is allowed to change: the detector (its name is in the reco definitions, its
# cards are compared as the design) and the record chain (`inputs`), which differs through it
NOT_COMPARED = ("inputs", "detector", "step")


def _flat(content: dict) -> Dict[str, str]:
    out = {}
    for k, v in content.items():
        if k in NOT_COMPARED:
            continue
        if k in ("files", "parameters") and isinstance(v, dict):
            out.update(("%s/%s" % (k, kk), str(vv)) for kk, vv in v.items())
        else:
            out[k] = json.dumps(v, sort_keys=True) if not isinstance(v, str) else v
    return out


def _contents(crate: run_crate.RunCrate) -> Dict[str, Dict[str, str]]:
    """What a run did, by what it is called in a warning: the definition content (minus the
    chain of inputs) of every step record in the closure of the tracking record, and the
    definition id of every input record other than the detector (generator and model records)."""
    by_id = {r["identifier"]: r for r in crate.records()}
    tr = tracking_record(crate)
    out = {}
    for ident in [tr["identifier"]] + crate.based_on_closure(tr["identifier"]):
        r = by_id.get(ident)
        if r is not None and r["role"] == "product":
            out["step %s (%s)" % (r["step"], r["name"])] = _flat(json.loads(rec.definition(r["doc"])["text"]))
    for r in crate.records():
        if r["role"] == "input" and _level(r["doc"]) != "detector":
            out["input record %s" % r["name"]] = {"definition": r["definition_id"]}
    return out


def like_for_like(crates: List[run_crate.RunCrate]) -> List[str]:
    """Warnings for what makes the curves not like for like. Per step record in the closure of
    each run's tracking record (reco per sample, tracking-perf), the definition content minus
    the chain of inputs (definition files with their shas, parameters such as key4hep_release)
    must be the same in every run; so must the definition id of each generator and model input
    record. A step, sample or input that only some of the runs have is warned about too.
    The detector is the one thing allowed to differ (its cards are the design)."""
    runs = [(run_id(c), _contents(c)) for c in crates]
    everyone = [r for r, _ in runs]
    out = []
    for name in sorted({n for _, c in runs for n in c}):
        have = [r for r, c in runs if name in c]
        if len(have) < len(runs):
            out.append("not like for like: %s is only in %s, not in %s" % (
                name, ", ".join(have), ", ".join(r for r in everyone if r not in have)))
            continue
        for key in sorted({k for _, c in runs for k in c[name]}):
            values: Dict[str, List[str]] = {}
            for r, c in runs:
                values.setdefault(c[name].get(key, "(absent)"), []).append(r)
            if len(values) > 1:
                shown = "; ".join("%s: %s" % (", ".join(rs), v[:12] if key.startswith("files/") else v)
                                  for v, rs in sorted(values.items()))
                out.append("not like for like: %s differs in %s (%s)" % (name, key, shown))
    return out


def _x(row) -> float:
    lo, hi = row["pt"]
    return OVERFLOW_X if hi is None else (lo + hi) / 2.0


def efficiency_curve(summaries: List[dict]):
    """(x, y) of the efficiency over the pT bins for |cos theta| < 0.7, pooled over the summaries
    from the summed counts (exact). x is the bin centre, 75 GeV for the overflow bin."""
    acc: Dict[float, List[float]] = {}
    for s in summaries:
        for row in s["bins"]:
            if row["abs_cos_theta"][1] <= COS_MAX:
                a = acc.setdefault(row["pt"][0], [_x(row), 0.0, 0.0])
                a[1] += row["num"]
                a[2] += row["den"]
    keys = sorted(acc)
    return ([acc[k][0] for k in keys], [acc[k][1] / acc[k][2] if acc[k][2] else float("nan") for k in keys])


def resolution_curve(summary: dict, metric: str, cos_bin: tuple):
    """(x, y) of a resolution (the 68% half-width of the residuals) of one run in one |cos theta|
    bin, as summary.json gives it. Resolutions of different runs or bins are not pooled: that
    would not be the half-width of the pooled residuals."""
    rows = sorted((r for r in summary["bins"] if tuple(r["abs_cos_theta"]) == cos_bin),
                  key=lambda r: r["pt"][0])
    return [_x(r) for r in rows], [float("nan") if r.get(metric) is None else r[metric] for r in rows]


def plot(path: Path, ylabel: str, title: str, log_y: bool, lines: List[tuple]) -> None:
    """lines: (group index, group label, linestyle or None, linestyle label, x, y)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    fig, ax = plt.subplots(figsize=(7, 4.8))
    colours = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    markers = "osD^v<>"
    handles, seen = [], set()
    for gi, name, style, _, x, y in lines:
        ax.plot(x, y, color=colours[gi % len(colours)], marker=markers[gi % len(markers)],
                linestyle=style or "-")
        if gi not in seen:
            seen.add(gi)
            handles.append(Line2D([], [], color=colours[gi % len(colours)], marker=markers[gi % len(markers)],
                                  label=name))
    for style, text in sorted({(st, lab) for _, _, st, lab, _, _ in lines if st}):
        handles.append(Line2D([], [], color="black", linestyle=style, label=text))
    ax.set_xscale("log")
    if log_y:
        ax.set_yscale("log")
    ticks = sorted({v for *_, x, _ in lines for v in x})
    ax.set_xticks(ticks)
    ax.set_xticklabels([u"\u2265 50" if t == OVERFLOW_X else "%g" % t for t in ticks], rotation=45)
    ax.minorticks_off()
    ax.set_xlabel("pT (GeV), bin centre")
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=9)
    ax.grid(True, alpha=0.3)
    ax.legend(handles=handles, fontsize=8)
    fig.tight_layout()
    fig.savefig(str(path))
    plt.close(fig)


def _num(v) -> str:
    return "-" if v is None else "%.4g" % v


def table(runs: List[dict], warnings: List[str]) -> str:
    head = ["design", "run", "efficiency (barrel, pT>1)"] + \
           ["d0 %s GeV (um)" % b for b in BINS] + ["z0 %s GeV (um)" % b for b in BINS]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in runs:
        h = r["headline"]
        cells = [r["label"], r["run_id"], _num(h.get("efficiency_barrel_pt_gt_1"))]
        for k in ("d0_resolution_um", "z0_resolution_um"):
            cells += [_num(h.get(k, {}).get(b)) for b in BINS]
        lines.append("| " + " | ".join(cells) + " |")
    if warnings:
        lines += [""] + ["- " + w for w in warnings]
    return "\n".join(lines) + "\n"


def compare(crates: List[run_crate.RunCrate]) -> dict:
    runs = []
    for c in crates:
        d, s = c.detector(), summary(c)
        runs.append({"run_id": run_id(c), "tracking_record": tracking_record(c)["identifier"],
                     "detector": d["identifier"], "detector_definition": d["definition_id"],
                     "edits": edits_short(d["edits"] or []), "label": label(d),
                     "headline": s["headline"],
                     "per_sample": {k: v["headline"] for k, v in s.get("per_sample", {}).items()}})
    by_crate = {id(c): r for c, r in zip(crates, runs)}
    gs = [{"label": g.label, "names": g.names, "runs": [by_crate[id(c)]["run_id"] for c in g.crates]}
          for g in groups(crates)]
    return {"runs": runs, "groups": gs, "warnings": like_for_like(crates)}


def detectors(crates: List[run_crate.RunCrate]) -> List[dict]:
    out: Dict[str, dict] = {}
    for c in crates:
        d = c.detector()
        out.setdefault(d["identifier"], {"identifier": d["identifier"],
                                         "definitionId": d["definition_id"], "name": d["name"]})
    return list(out.values())


def write_record(out: Path, crates: List[run_crate.RunCrate], git_commit: str) -> None:
    cmd = [sys.executable, str(STAGE_OUT), "--url", "", "--kind", "product", "--name", "comparison",
           "--bundle-out", str(out), "--spec", "tools/compare.py", "--step", "compare",
           "--image", "none", "--mixed-detectors", "--git-commit", git_commit,
           "--definition-file", "tools/compare.py",
           "--physics", "detectors=" + json.dumps(detectors(crates))]
    for c in crates:
        cmd += ["--input-record", str(c.file_path(tracking_record(c)["record_path"]).resolve())]
    p = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True)
    if p.returncode != 0:
        raise CompareError("stage_out failed: " + (p.stderr.strip() or p.stdout.strip()))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("crates", nargs="+", metavar="RUN_CRATE")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-plots", action="store_true")
    ap.add_argument("--git-commit", default="")
    args = ap.parse_args(argv)
    try:
        crates = [run_crate.load(p) for p in args.crates]
        result = compare(crates)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (out / "table.md").write_text(table(result["runs"], result["warnings"]), encoding="utf-8")
        if not args.no_plots:
            gs = groups(crates)
            sums = {id(c): summary(c) for c in crates}
            for fname, metric, ylabel in PLOTS:
                lines = []
                for gi, g in enumerate(gs):
                    name = g.label + (" (%d runs)" % len(g.crates) if len(g.crates) > 1 else "")
                    if metric == "efficiency":
                        x, y = efficiency_curve([sums[id(c)] for c in g.crates])
                        lines.append((gi, name, None, "", x, y))
                        continue
                    for c in g.crates:  # one line per run and |cos theta| bin
                        for cb, style in zip(COS_BINS, STYLES):
                            x, y = resolution_curve(sums[id(c)], metric, cb)
                            lines.append((gi, name, style, "|cos \u03b8| %g-%g" % cb, x, y))
                title = (u"|cos \u03b8| < 0.7, efficiency pooled over the runs of a design" if metric == "efficiency"
                         else u"68% half-width of the residuals per |cos \u03b8| bin (one line per run)")
                plot(out / fname, ylabel, title, metric != "efficiency", lines)
        write_record(out, crates, args.git_commit)
    except (CompareError, run_crate.RunCrateError, OSError, ValueError, KeyError, ImportError) as e:
        print("compare: %s" % e, file=sys.stderr)
        return 2
    for w in result["warnings"]:
        print("compare: warning: " + w, file=sys.stderr)
    print("compare: wrote %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
