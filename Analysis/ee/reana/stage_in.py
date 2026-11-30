#!/usr/bin/env python3
"""Stage a sample in: turn its RO-Crate record into inputs/<name>/ files and
inputs/<name>.sample.json.

Usage: stage_in.py [--metadata-only] [--key record|gen] <samples.json> <dest-dir> [<name> ...]
       stage_in.py --record <record path or URL> <dest-dir>
       stage_in.py --bundle <record path or URL> <dest-dir> [--key record|gen]
                   [--samples <samples.json> --sample <name>]

--key names the samples.json field whose record is followed (default "record").
--record stages every file of one record into <dest-dir>/ (relative locations such as
"./" resolve next to the record).
--bundle stages one record into <dest-dir>/ like --record and also writes
<dest-dir>/record.json (a copy of the record) and, with --samples and --sample,
<dest-dir>/sample.json (the sample metadata, as stage_sample computes it; --key picks
the record the crossSection and identifier come from).

Environment:
  S4P_TOKEN        optional bearer token, sent only to locations that need one
  S4P_TOKEN_HOSTS  comma-separated host or host:port list; the token goes only to
                   https:// (or root://) locations on these hosts
  KEY4HEP_RELEASE  needed only for root:// locations (xrdcp via k4env.sh)

Standard library only, Python 3.9 (runs in the alma9 and wlcg-wn images).
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import List, Optional

import records
from records import FileEntry, Location

HERE = Path(__file__).resolve().parent


RESERVED = ("record.json", "sample.json")


class StageInError(Exception):
    pass


def _check_name(name: str) -> None:
    """Records are untrusted: a file name is a relative path of plain segments (a bundle may
    hold files in subdirectories), never absolute and never leaving the bundle."""
    if not records.is_safe_relpath(name):
        raise StageInError("unsafe file name in record: %r" % name)


def fetch(location: Location, file: FileEntry, target: Path, token: Optional[str]) -> None:
    """Download one file to `target` (any partial content is the caller's to clean up).

    The token is used only when the location needs one.
    """
    _check_name(file.name)
    if not records.is_url(location.base_url):  # a local directory (a resolved relative location)
        shutil.copyfile(Path(location.base_url) / file.name, target)
        return
    url = location.base_url + urllib.parse.quote(file.name, safe="/")
    use_token = bool(token) and location.needs_token
    if url.startswith("root://"):
        release = os.environ.get("KEY4HEP_RELEASE")
        if not release:
            raise StageInError("KEY4HEP_RELEASE is not set (needed for root:// access)")
        env = dict(os.environ)
        env.pop("BEARER_TOKEN", None)
        if use_token:
            env["BEARER_TOKEN"] = token
        cmd = ["bash", str(HERE / "k4env.sh"), release, "xrdcp", "-f", url, str(target)]
        r = subprocess.run(cmd, env=env)
        if r.returncode != 0:
            raise StageInError("xrdcp exited with %d" % r.returncode)
        return
    req = urllib.request.Request(records.http_url(url))
    if use_token:
        req.add_header("Authorization", "Bearer " + token)
    opener = records.build_opener()
    with opener.open(req, timeout=120) as r, open(target, "wb") as out:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)


def _matches(path: Path, f: FileEntry) -> bool:
    return (path.is_file() and path.stat().st_size == f.size
            and records.sha256_file(path) == f.sha256)


def _fetch_verified(loc: Location, f: FileEntry, final: Path, token: Optional[str]) -> None:
    """Fetch to <final>.part, verify, then move into place; never leave a partial file."""
    part = final.with_name(final.name + ".part")
    try:
        fetch(loc, f, part, token)
        size = part.stat().st_size
        if size != f.size:
            raise StageInError("size %d, expected %d" % (size, f.size))
        digest = records.sha256_file(part)
        if digest != f.sha256:
            raise StageInError("sha256 %s, expected %s" % (digest, f.sha256))
        os.replace(part, final)
    finally:
        if part.exists():
            part.unlink()


def _failure(doc: dict, name: str, f: FileEntry, reasons: List[str]) -> StageInError:
    ident = records.dataset(doc)["identifier"]
    lines = ["cannot stage %s (%s) of %s" % (f.name, name, ident)]
    lines += ["  " + r for r in reasons] or ["  record has no location"]
    prod = records.producer(doc)
    if prod:
        lines.append("  produced by %s at commit %s, spec %s, parameters %s" % (
            prod["repository"], prod["commit"], prod["spec"], json.dumps(prod["parameters"])))
        lines.append("  rerun that workflow to recreate the data")
    return StageInError("\n".join(lines))


def _stage_files(doc: dict, locs: List[Location], label: str, sdir: Path) -> None:
    """Fetch every file of the record into sdir (all checks run before anything is written)."""
    token = os.environ.get("S4P_TOKEN") or None
    entries = records.files(doc)
    for f in entries:
        _check_name(f.name)
        if f.name in RESERVED:  # top level only
            raise StageInError("record %s lists a file named %s, which is reserved for the "
                               "bundle's own record and sample metadata"
                               % (records.dataset(doc)["identifier"], f.name))
    names = {f.name for f in entries}
    for n in sorted(names):
        parts = n.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]) in names:
                raise StageInError("record %s lists %s both as a file and as a directory (%s)"
                                   % (records.dataset(doc)["identifier"], "/".join(parts[:i]), n))
    if entries and not locs:
        raise StageInError("cannot stage %s: record %s has no location" % (
            label, records.dataset(doc)["identifier"]))
    sdir.mkdir(parents=True, exist_ok=True)
    for f in entries:
        final = sdir / f.name
        try:
            final.resolve().relative_to(sdir.resolve())
        except ValueError:
            raise StageInError("unsafe file name in record: %r" % f.name)
        try:
            final.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise StageInError("record %s: cannot create the directory for %s: %s"
                               % (records.dataset(doc)["identifier"], f.name, e))
        if _matches(final, f):
            print("stage_in: %s/%s already present" % (label, f.name))
            continue
        if final.is_file() or final.is_symlink():
            final.unlink()  # stale or corrupt: never leave it for a later run
        reasons = []
        for loc in locs:
            if loc.needs_token and not token:
                msg = "%s: skipped, needs a token and S4P_TOKEN is not set" % loc.base_url
                print("stage_in: " + msg)
                reasons.append(msg)
                continue
            refusal = records.token_refusal(loc.base_url) if loc.needs_token else None
            if refusal:
                msg = "skipped, " + refusal
                print("stage_in: " + msg)
                reasons.append(msg)
                continue
            try:
                _fetch_verified(loc, f, final, token)
                print("stage_in: %s/%s from %s" % (label, f.name, loc.base_url))
                break
            except (StageInError, OSError, http.client.HTTPException) as e:
                reasons.append("%s: %s" % (loc.base_url, e))
        else:
            raise _failure(doc, label, f, reasons)


def _absolute(doc: dict, ref: str, base_dir: Path) -> List[Location]:
    try:
        return records.absolute_locations(doc, ref, base_dir)
    except ValueError as e:
        raise StageInError("%s: %s" % (records.dataset(doc)["identifier"], e))


def stage_record(ref: str, base_dir: Path, dest: Path) -> dict:
    """Stage every file of the record at `ref` into dest/ and return the record."""
    doc = records.load_record(ref, Path(base_dir))
    locs = _absolute(doc, ref, Path(base_dir))
    _stage_files(doc, locs, Path(dest).name or str(dest), Path(dest))
    return doc


def _sample_meta(samples_json: Path, name: str, key: str):
    """Return (record doc, record ref, base dir, sample metadata) for sample `name`."""
    with open(samples_json, encoding="utf-8") as fh:
        samples = json.load(fh)["samples"]
    if name not in samples:
        raise StageInError("sample %r not in %s" % (name, samples_json))
    entry = samples[name]
    if key not in entry:
        raise StageInError("sample %r in %s has no \"%s\"" % (name, samples_json, key))
    base = samples_json.parent
    doc = records.load_record(entry[key], base)
    ds = records.dataset(doc)
    xsec = records.physics(doc).get("crossSection")
    if xsec is None and key != "record" and "record" in entry:
        xsec = records.physics(records.load_record(entry["record"], base))["crossSection"]
    if xsec is None:
        raise StageInError("record %s has no crossSection" % ds["identifier"])
    meta = {"name": name, "role": entry["role"], "group": entry["group"],
            "crossSection": xsec,
            "record": ds["identifier"],
            "definition": records.definition(doc)["identifier"]}
    return doc, entry[key], base, meta


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def stage_sample(samples_json: Path, dest: Path, name: str, metadata_only: bool = False,
                 key: str = "record") -> None:
    samples_json = Path(samples_json)
    dest = Path(dest)
    doc, ref, base, meta = _sample_meta(samples_json, name, key)
    ds = records.dataset(doc)
    locs = [] if metadata_only else _absolute(doc, ref, base)
    if not metadata_only and records.files(doc) and not locs:
        raise StageInError("cannot stage %s: record %s has no location" % (name, ds["identifier"]))
    dest.mkdir(parents=True, exist_ok=True)
    if not metadata_only:
        _stage_files(doc, locs, name, dest / name)
    _write_json(dest / (name + ".sample.json"), meta)


def stage_bundle(ref: str, base_dir: Path, dest: Path, sample: Optional[dict] = None) -> dict:
    """Stage the record at `ref` into dest/ with dest/record.json (a copy of the record)
    and, if `sample` is given, dest/sample.json."""
    dest = Path(dest)
    doc = stage_record(ref, base_dir, dest)
    _write_json(dest / "record.json", doc)
    if sample is not None:
        _write_json(dest / "sample.json", sample)
    return doc


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    metadata_only = False
    key = "record"
    record_ref = None
    bundle_ref = None
    samples_opt = sample_opt = None
    positional = []
    while args:
        opt = args.pop(0)
        if not opt.startswith("--"):
            positional.append(opt)  # options may follow the positionals
            continue
        if opt == "--metadata-only":
            metadata_only = True
        elif opt in ("--key", "--record", "--bundle", "--samples", "--sample") and args:
            val = args.pop(0)
            if opt == "--key":
                key = val
            elif opt == "--record":
                record_ref = val
            elif opt == "--bundle":
                bundle_ref = val
            elif opt == "--samples":
                samples_opt = val
            else:
                sample_opt = val
        else:
            print(__doc__, file=sys.stderr)
            return 1
    args = positional
    try:
        if bundle_ref is not None:
            if len(args) != 1 or (samples_opt is None) != (sample_opt is None):
                print(__doc__, file=sys.stderr)
                return 1
            meta = None
            if sample_opt is not None:
                meta = _sample_meta(Path(samples_opt), sample_opt, key)[3]
            stage_bundle(bundle_ref, Path.cwd(), Path(args[0]), meta)
            return 0
        if record_ref is not None:
            if len(args) != 1:
                print(__doc__, file=sys.stderr)
                return 1
            stage_record(record_ref, Path.cwd(), Path(args[0]))
            return 0
        if len(args) < 2:
            print(__doc__, file=sys.stderr)
            return 1
        samples_json, dest, names = Path(args[0]), Path(args[1]), args[2:]
        if not names:
            with open(samples_json, encoding="utf-8") as fh:
                names = list(json.load(fh)["samples"])
        for n in names:
            stage_sample(samples_json, dest, n, metadata_only, key)
    except (StageInError, OSError, KeyError, ValueError, http.client.HTTPException) as e:
        print("stage_in: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
