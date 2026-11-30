#!/usr/bin/env python3
"""Drive a detector-design run: prepare the inputs, submit, fetch.

  design_run.py prepare DESIGN.json [--force]   build the detector, write runs/<name>/
  design_run.py submit NAME                     reana-client run (never run by prepare)
  design_run.py fetch NAME DEST [--all]         download the outputs and assemble the run crate in DEST
  design_run.py compare DEST... --out DIR       compare run crates (tools/compare.py)

prepare runs Analysis/ee/reana/make_detector.py --design into Analysis/ee/detectors/<name>/,
then writes runs/<name>/design-job.yml (workflows/cwl/design-job.yml with the new detector
and git_commit) and runs/<name>/reana.yaml (reana-design.yaml pointing at that job file, with
runs/<name> uploaded). Both files are made by editing the text of the originals line by line
(keeping their comments), so no YAML library is needed: this runs on the physicist's machine,
not in a workflow step, and stays stdlib only. Python 3.9.

fetch downloads selectively (DOWNLOAD below; --all also takes the reconstruction ROOT files),
copies the run's inputs into DEST/inputs (detector directory, gen and model records, design
file and the job and spec snapshots) and runs tools/run_crate.py assemble on DEST. A declared
output that did not arrive (a failed step) is a warning; the crate marks that step.

submit and fetch need REANA_SERVER_URL and REANA_ACCESS_TOKEN in the environment; the token
reaches reana-client through the environment only, never through argv.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent.parent
JOB = ROOT / "workflows" / "cwl" / "design-job.yml"
SPEC = ROOT / "reana-design.yaml"
# no dot: REANA run names are <name>.<run_number>; keep in step with make_detector.NAME_RE
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def die(msg: str, code: int = 2) -> int:
    print("design_run: " + msg, file=sys.stderr)
    return code


def make_job(text: str, detector_dir: str, commit: str) -> str:
    """The job file with detector.location and git_commit replaced."""
    out, in_detector, found = [], False, set()
    for line in text.splitlines(keepends=True):
        if re.match(r"^detector:\s*$", line):
            in_detector = True
        elif re.match(r"^\S", line):
            in_detector = False
        if in_detector and re.match(r"^\s+location:", line):
            line = "  location: %s\n" % detector_dir
            found.add("detector")
        elif re.match(r"^git_commit:", line):
            line = 'git_commit: "%s"\n' % commit
            found.add("git_commit")
        out.append(line)
    if found != {"detector", "git_commit"}:
        raise ValueError("%s: detector.location or git_commit not found" % JOB)
    return "".join(out)


def make_spec(text: str, name: str) -> str:
    """The spec with inputs.parameters.input at the run's job file and the run directory uploaded."""
    out, found, in_dirs, last_dir, section, sub = [], set(), False, None, None, None
    for line in text.splitlines(keepends=True):
        if re.match(r"^\S", line):
            section = line.split(":")[0]
        if section == "inputs" and re.match(r"^  directories:\s*$", line):
            in_dirs = True
        elif in_dirs and not re.match(r"^    - ", line):
            in_dirs = False
        if re.match(r"^  parameters:\s*$", line):
            sub = "parameters"
        elif re.match(r"^  \S", line):
            sub = None
        if section == "inputs" and sub == "parameters" and re.match(r"^    input:", line):
            line = "    input: runs/%s/design-job.yml\n" % name
            found.add("input")
        out.append(line)
        if in_dirs and re.match(r"^    - ", line):
            last_dir = len(out)
    if last_dir is None:
        raise ValueError("%s: inputs.directories not found" % SPEC)
    out.insert(last_dir, "    - runs/%s\n" % name)
    if "input" not in found:
        raise ValueError("%s: inputs.parameters.input not found" % SPEC)
    return "".join(out)


def upload_paths(spec: str) -> List[str]:
    """inputs.files and inputs.directories of the spec text, without the run directory."""
    paths, section, sub = [], None, None
    for line in spec.splitlines():
        if re.match(r"^\S", line):
            section = line.split(":")[0]
        m = re.match(r"^  (\w+):\s*$", line)
        if m:
            sub = m.group(1)
        m = re.match(r"^    - (\S+)", line)
        if m and section == "inputs" and sub in ("files", "directories") \
                and not m.group(1).startswith("runs/"):
            paths.append(m.group(1))
    return paths


def uncommitted(paths: List[str]) -> Optional[List[str]]:
    """The uncommitted (modified or untracked) entries under paths; None without git."""
    try:
        out = subprocess.run(["git", "status", "--porcelain", "--"] + paths, cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [l[3:] for l in out.splitlines()]


def head_commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.strip()


def prepare(design: Path, force: bool) -> int:
    try:
        name = json.loads(design.read_text(encoding="utf-8"))["name"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return die("%s: cannot read the design name: %s" % (design, e))
    if not isinstance(name, str) or not NAME_RE.match(name):
        return die("%s: unusable name %r (letters, digits, _ - only; no dot)" % (design, name))
    det_rel = "Analysis/ee/detectors/" + name
    try:  # validate both templates before anything is written
        spec = make_spec(SPEC.read_text(encoding="utf-8"), name)
        make_job(JOB.read_text(encoding="utf-8"), det_rel, "")
    except (OSError, ValueError) as e:
        return die(str(e))
    cmd = [sys.executable, str(ROOT / "Analysis/ee/reana/make_detector.py"), "--design",
           str(design), det_rel] + (["--force"] if force else [])
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        return r.returncode
    # judged after the detector is written, on the paths the run uploads only
    dirty = uncommitted(upload_paths(spec))
    commit = ""
    if dirty is None:
        print("design_run: warning: not a git repository; git_commit is left empty", file=sys.stderr)
    elif dirty:
        print("design_run: warning: git_commit is left empty because uploaded paths are "
              "uncommitted: %s\ncommit them and re-run `prepare --force` (the output is "
              "byte-identical) to record the commit" % ", ".join(dirty), file=sys.stderr)
    else:
        commit = head_commit()
    run_dir = ROOT / "runs" / name
    run_dir.mkdir(parents=True, exist_ok=True)
    job = make_job(JOB.read_text(encoding="utf-8"), det_rel, commit)
    (run_dir / "design-job.yml").write_text(job, encoding="utf-8")
    (run_dir / "reana.yaml").write_text(spec, encoding="utf-8")
    print("prepared runs/%s and %s" % (name, det_rel))
    print("submit with:  reana-client run -w design-%s -f runs/%s/reana.yaml" % (name, name))
    print("or:           python3 tools/design_run.py submit %s" % name)
    return 0


def reana(args: List[str]) -> int:
    missing = [v for v in ("REANA_SERVER_URL", "REANA_ACCESS_TOKEN") if not os.environ.get(v)]
    if missing:
        return die("%s not set in the environment" % " and ".join(missing))
    try:
        return subprocess.run(["reana-client"] + args, cwd=ROOT).returncode
    except OSError as e:
        return die("cannot run reana-client: %s" % e)


# What fetch downloads from the workspace (one place; reana-client's glob support is unverified).
# Not the reconstruction ROOT files (outputs/<sample>/*.root) unless --all.
DOWNLOAD = ["outputs/*/record.json", "outputs/*/sample.json", "outputs/tracking", "outputs/plots"]
DOWNLOAD_ALL = ["outputs"]
# files copied from the detector directory next to the run's records
DESIGNS = "Analysis/ee/designs"


def job_locations(text: str, key: str) -> List[str]:
    """The `location:` values under the top-level `key` (a mapping or a list of mappings)."""
    out, inside = [], False
    for line in text.splitlines():
        if re.match(r"^\S", line):
            inside = re.match(r"^%s:" % re.escape(key), line) is not None
        m = re.match(r"^\s+(?:- )?\s*location:\s*(\S+)", line)
        if inside and m:
            out.append(m.group(1).strip("\"'"))
    return out


def detector_definition(record: Path) -> Optional[str]:
    sys.path.insert(0, str(ROOT / "Analysis" / "ee" / "reana"))
    import records
    d = records.definition(json.loads(record.read_text(encoding="utf-8")))
    return d.get("identifier") if d else None


def run_definitions(dest: Path) -> set:
    """The detectorDefinition values carried by the fetched records' physics."""
    sys.path.insert(0, str(ROOT / "Analysis" / "ee" / "reana"))
    import records
    found = set()
    for p in sorted(dest.glob("*/record.json")):
        try:
            v = records.physics(json.loads(p.read_text(encoding="utf-8"))).get("detectorDefinition")
        except (OSError, ValueError, KeyError, TypeError) as e:
            print("design_run: warning: %s/record.json is not a readable record (%s); "
                  "it is left out of the detector check" % (p.parent.name, e), file=sys.stderr)
            continue
        if v:
            found.add(v)
    return found


def write_inputs(name: str, dest: Path) -> Optional[str]:
    """Copy the run's inputs into dest/inputs; an error message, or None."""
    run_dir = ROOT / "runs" / name
    job_path = run_dir / "design-job.yml"
    det = ROOT / "Analysis/ee/detectors" / name
    design = ROOT / DESIGNS / (name + ".json")
    record = det / (name + "-ro-crate-metadata.json")
    for p in (job_path, run_dir / "reana.yaml", design, record,
              det / "delphes_card.tcl", det / "output_settings.tcl"):
        if not p.is_file():
            return "%s is missing (was the run prepared here?)" % p.relative_to(ROOT)
    defs = run_definitions(dest)
    local = detector_definition(record)
    if defs and local is None:
        return "the local detector record Analysis/ee/detectors/%s has no definition" % name
    if defs and defs != {local}:
        return ("the fetched records carry detector definition %s but Analysis/ee/detectors/%s "
                "has %s: the detector was re-prepared after the run"
                % (", ".join(sorted(defs)), name, local))
    if not defs:
        print("design_run: warning: no fetched record carries a detector definition; "
              "the local detector %s was not checked against the run" % name, file=sys.stderr)
    inputs = dest / "inputs"
    # inputs/run/ is not read as records (run_crate reads inputs/*.json and inputs/detector/ only)
    (inputs / "run").mkdir(parents=True, exist_ok=True)
    (inputs / "detector").mkdir(exist_ok=True)
    for f in (record, det / "delphes_card.tcl", det / "output_settings.tcl"):
        shutil.copyfile(f, inputs / "detector" / f.name)
    shutil.copyfile(design, inputs / "run" / (name + ".json"))
    shutil.copyfile(job_path, inputs / "run" / "design-job.yml")
    shutil.copyfile(run_dir / "reana.yaml", inputs / "run" / "reana.yaml")
    job = job_path.read_text(encoding="utf-8")
    refs = [("model", loc) for loc in job_locations(job, "model_record")] + \
           [("gen", loc) for loc in job_locations(job, "gen_records")]
    for kind, loc in refs:
        src = ROOT / loc
        if not src.is_file():
            return "%s of the job file is missing" % loc
        stem = src.name.replace("-ro-crate-metadata.json", "")
        shutil.copyfile(src, inputs / ("%s-%s.json" % (kind, stem)))
    return None


MARKER = ".fetched"
STAGING = ".download"
OWNED_NAMES = ("inputs", "records", "ro-crate-metadata.json", STAGING, MARKER)


def symlinks_in(tree: Path) -> List[str]:
    """Symbolic links anywhere under tree (not followed), as relative paths."""
    found = []
    for d, dirs, files in os.walk(tree, followlinks=False):
        for n in dirs + files:
            if os.path.islink(os.path.join(d, n)):
                found.append(os.path.relpath(os.path.join(d, n), tree))
    return found


def remove(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p)


def check_dest(dest: Path, workflow: str) -> Optional[List[str]]:
    """The names a previous fetch of this workflow left in dest (to clear); a ValueError if dest
    may not be used: it is the repository or holds it, or is not empty and not ours."""
    if dest == ROOT or dest in ROOT.parents:
        raise ValueError("%s is or contains the repository" % dest)
    if dest.exists() and not dest.is_dir():
        raise ValueError("%s is not a directory" % dest)
    if not dest.exists() or not [c for c in dest.iterdir() if c.name != STAGING]:
        return []
    try:
        marker = json.loads((dest / MARKER).read_text(encoding="utf-8"))
        owned = [n for n in marker["owned"] if isinstance(n, str) and "/" not in n and n not in ("", ".", "..")]
        same = marker["workflow"] == workflow
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("%s is not empty and was not made by design_run.py fetch (no %s); "
                         "use an empty or new directory" % (dest, MARKER))
    if not same:
        raise ValueError("%s holds the fetch of %s, not of %s" % (dest, marker["workflow"], workflow))
    return owned


def fetch(name: str, dest_arg: str, everything: bool) -> int:
    missing = [v for v in ("REANA_SERVER_URL", "REANA_ACCESS_TOKEN") if not os.environ.get(v)]
    if missing:
        return die("%s not set in the environment" % " and ".join(missing))
    # reana-client runs with cwd = repo root; symlinks are resolved so that an alias of the
    # repository or of a parent is recognised (a dangling link resolves to its target)
    dest = Path(os.path.abspath(dest_arg))
    workflow = "design-" + name
    try:
        if os.path.islink(dest) and not os.path.exists(dest):
            raise ValueError("%s is a dangling symbolic link" % dest)
        dest = Path(os.path.realpath(dest))
        owned = check_dest(dest, workflow)
    except ValueError as e:
        return die(str(e), 1)
    # the download is untrusted: it lands in a fresh staging directory, is vetted, and only then
    # moved into dest
    stage = dest / STAGING
    dest.mkdir(parents=True, exist_ok=True)
    remove(stage)
    stage.mkdir()
    try:
        return _fetch_into(name, workflow, dest, stage, owned, everything)
    finally:
        remove(stage)


def unpack_downloads(stage: Path) -> Optional[str]:
    """Unpack the zip archives reana-client sends for a glob or a directory (download_*.zip at the
    top of the staging directory), refusing members that would leave it: absolute or '..' paths,
    symbolic links.  The archives come from the server and are untrusted.  Returns an error message."""
    import stat
    import zipfile
    sys.path.insert(0, str(ROOT / "Analysis" / "ee" / "reana"))
    import records
    for archive in sorted(stage.glob("*.zip")):
        try:
            with zipfile.ZipFile(archive) as z:
                members = z.infolist()
                for m in members:
                    name = m.filename[:-1] if m.is_dir() else m.filename
                    if not records.is_safe_relpath(name):
                        return "zip %s has an unsafe member %r, refused" % (archive.name, m.filename)
                    if stat.S_ISLNK(m.external_attr >> 16):
                        return "zip %s has a symbolic link %r, refused" % (archive.name, m.filename)
                for m in members:
                    target = stage / m.filename
                    if m.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    data = z.read(m)
                    if target.exists() and target.read_bytes() != data:
                        return "zips disagree on %s, refused" % m.filename
                    target.write_bytes(data)
        except (OSError, zipfile.BadZipFile) as e:
            return "zip %s cannot be unpacked: %s" % (archive.name, e)
        archive.unlink()
    return None


def _fetch_into(name: str, workflow: str, dest: Path, stage: Path, owned: List[str],
                everything: bool) -> int:
    rc = reana(["download", "-w", workflow, "-o", str(stage)]
               + (DOWNLOAD_ALL if everything else DOWNLOAD))
    msg = unpack_downloads(stage)
    if msg:
        return die(msg, 1)
    links = symlinks_in(stage)
    if links:
        return die("the download contains symbolic links, refused: %s" % ", ".join(sorted(links)[:5]), 1)
    # reana-client keeps the workspace-relative path (outputs/<x>/...): unverified until a real
    # run. The assembler wants the bundles directly in dest; a flat layout is taken as it is.
    src = stage / "outputs" if (stage / "outputs").is_dir() else stage
    entries = sorted(src.iterdir())
    clash = [e.name for e in entries if e.name in OWNED_NAMES]
    if clash:
        return die("the download has top-level names that fetch owns, refused: %s" % ", ".join(clash), 1)
    if not [e for e in entries if (e / "record.json").is_file()]:
        return die("no record.json arrived (reana-client exit status %d)" % rc, 1)
    if rc != 0:
        print("design_run: warning: reana-client download exited with status %d: some declared "
              "outputs may be missing (a failed step?); the crate marks them" % rc, file=sys.stderr)
    for n in owned + ["inputs", "records", "ro-crate-metadata.json"]:  # a previous fetch's content
        remove(dest / n)
    names = [e.name for e in entries]
    (dest / MARKER).write_text(json.dumps({"workflow": workflow, "owned": names}), encoding="utf-8")
    for e in entries:
        shutil.move(str(e), str(dest / e.name))
    msg = write_inputs(name, dest)
    if msg:
        return die(msg, 1)
    return subprocess.run([sys.executable, str(ROOT / "tools" / "run_crate.py"), "assemble",
                           str(dest), "--recipe", str(ROOT / "recipe" / "ro-crate-metadata.json")]
                          ).returncode


def compare(crates: List[str], out: str, no_plots: bool) -> int:
    return subprocess.run([sys.executable, str(ROOT / "tools" / "compare.py"), *crates, "--out", out]
                          + (["--no-plots"] if no_plots else [])).returncode


def checked_name(name: str) -> Optional[str]:
    return name if NAME_RE.match(name) else None


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("design", type=Path)
    p.add_argument("--force", action="store_true", help="overwrite an existing detector directory")
    s = sub.add_parser("submit")
    s.add_argument("name")
    f = sub.add_parser("fetch")
    f.add_argument("name")
    f.add_argument("dest")
    f.add_argument("--all", action="store_true", help="also download the reconstruction ROOT files")
    c = sub.add_parser("compare")
    c.add_argument("crates", nargs="+", metavar="RUN_CRATE")
    c.add_argument("--out", required=True)
    c.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "compare":
        return compare(a.crates, a.out, a.no_plots)
    if a.cmd == "prepare":
        return prepare(a.design, a.force)
    if not checked_name(a.name):
        return die("unusable name %r" % a.name)
    if a.cmd == "submit":
        if not (ROOT / "runs" / a.name / "reana.yaml").is_file():
            return die("runs/%s/reana.yaml missing; run prepare first" % a.name)
        return reana(["run", "-w", "design-" + a.name, "-f", "runs/%s/reana.yaml" % a.name])
    return fetch(a.name, a.dest, a.all)


if __name__ == "__main__":
    sys.exit(main())
