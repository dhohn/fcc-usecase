#!/usr/bin/env python3
"""Record the product of a workflow step as an RO-Crate, optionally publishing it to
Storage4PUNCH (WebDAV).

Usage: stage_out.py --url BASE --name NAME (--record-out PATH | --bundle-out DIR)
         --spec SPEC --step STEP
         --image IMAGE [--kind sample|product] [--samples SAMPLES_JSON]
         [--source-key record|gen] [--recipe RECIPE --port PORT]
         [--input-record REF ...] [--sample-json-out PATH] [--param K=V ...]
         [--definition-file PATH ...] [--git-commit SHA] [--repository URL]
         [--raw-base URL] [--run-id ID] [--inputs-dir DIR] FILE...

--url may be empty: nothing is uploaded, no token is needed, and the record has no
location (its files are named #<file>). The run id still applies.

With a URL, files go to <BASE>/<NAME>/<run-id>/ (<BASE>/gen/<NAME>/<run-id>/ for
--source-key gen), together with the record (<NAME>-ro-crate-metadata.json). The run
directory must not exist yet.

--kind sample (default): per-sample products. Physics is copied from the sample's record
  in SAMPLES_JSON (--source-key gen: its generator record, identifier
  fcc-tutorial:gen/<NAME>/<run-id>); --sample-json-out writes the <name>.sample.json that
  stage 1 and 2 read, pointing at the new record.
--kind product: analysis outputs (no physics, no samples.json); --name is free.

--recipe RECIPE --step STEP --port PORT: the step must be in the recipe (generated from
  the CWL) and have the output port PORT, the port's bundleKind must be the --kind given
  (sample or product; file, record, parameter and directory ports are refused), and the bundle
  (--bundle-out) must hold a data file (and, for sample, its sample.json), else exit 1
  naming step and port before anything is uploaded or written. The CreateAction is
  linked to its recipe step by a ControlAction.

--input-bundle DIR (repeatable): like --input-record DIR/record.json, but DIR must hold
  that record and every file it lists with the recorded sha256, else exit 1 naming DIR
  before anything is uploaded or written.

--bundle-out DIR: the product files are the files in DIR other than record.json and
  sample.json (no FILE... needed); the record goes to DIR/record.json and, for --kind
  sample, the sample metadata to DIR/sample.json. Replaces --record-out and
  --sample-json-out.

--input-record REF (repeatable): records of the inputs (generator, detector, upstream
  products). With --recipe the definition gains "step" and "inputs" (the sorted
  definition ids of those records), so it changes with any upstream definition and not
  with the order of the records; isBasedOn lists their identifiers.

Environment:
  S4P_TOKEN           required, sent as a bearer token to BASE only
  S4P_TOKEN_HOSTS     required: comma-separated host or host:port list; BASE's host must
                      be in it (https:// only), else nothing is sent
  REANA_WORKFLOW_UUID default run id
  REANA_USER          recorded as the agent of the run

Standard library only, Python 3.9 (runs in the alma9 and wlcg-wn images).
"""
from __future__ import annotations

import argparse
import datetime
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import recipe as recipe_mod
import records
from records import FileEntry, Location

REPOSITORY = records.REPOSITORY
RAW_BASE = REPOSITORY.replace("https://github.com/", "https://raw.githubusercontent.com/")
COPIED = ("crossSection", "kfactor", "matchingEfficiency", "ecm", "detector", "reaction",
          "finalStatePdgIds")
NOT_IN_DEFINITION = ("whizard_seed", "pythia_seed", "ncpus", "git_commit", "stage_out_url",
                     "detector_record")  # the detector enters through its input record


class StageOutError(Exception):
    pass


def _request(method: str, url: str, token: Optional[str] = None, data=None,
             length: Optional[int] = None, headers: Optional[dict] = None) -> Tuple[int, bytes]:
    req = urllib.request.Request(records.http_url(url), data=data, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if length is not None:
        req.add_header("Content-Length", str(length))
    try:
        with records.build_opener().open(req, timeout=300) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        # For a redirect the body carries the Location; it is reported, never followed.
        where = e.headers.get("Location") if 300 <= e.code < 400 and e.headers else None
        return e.code, (where or "").encode("utf-8")
    except (OSError, http.client.HTTPException) as e:
        raise StageOutError("%s %s: %s" % (method, url, e))


def definition_content(original: dict, definition_files: List[str],
                       params: Dict[str, str], root: Path = Path("."),
                       step: Optional[str] = None, inputs: Optional[List[str]] = None) -> dict:
    content = {k: original[k] for k in ("reaction", "ecm", "detector", "level") if k in original}
    if step is not None:
        content["step"] = step
        content["inputs"] = sorted(inputs or [])
    content["files"] = {p: records.sha256_file(Path(root) / p) for p in definition_files}
    content["parameters"] = {k: v for k, v in params.items() if k not in NOT_IN_DEFINITION}
    return content


def check_reproducible(commit: str, raw_base: str, definition_files: List[str],
                       spec: Optional[str] = None) -> Tuple[bool, str]:
    """Compare the definition files and the spec with their bytes at `commit`."""
    if not commit:
        return False, "no git commit given, the submitted workspace cannot be tied to a commit"
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
        return False, "git commit %r is not a hex commit id" % commit
    for p in list(definition_files) + ([spec] if spec else []):
        url = "%s/%s/%s" % (raw_base.rstrip("/"), commit, urllib.parse.quote(p[2:] if p.startswith("./") else p))
        try:
            status, body = _request("GET", url)
        except StageOutError as e:
            return False, "cannot fetch %s at commit %s: %s" % (p, commit, e)
        if status != 200:
            return False, "cannot fetch %s at commit %s (HTTP %d)" % (p, commit, status)
        if body != Path(p).read_bytes():
            return False, "%s differs from commit %s" % (p, commit)
    return True, ""


def _failed(what: str, status: int, body: bytes) -> StageOutError:
    if 300 <= status < 400:
        return StageOutError("%s: the server redirected (HTTP %d) to %s; not followed, so the "
                             "token is not sent there. Use that location as --url if it is "
                             "the right one." % (what, status, body.decode("utf-8") or "an "
                                                 "unknown location"))
    return StageOutError("%s failed (HTTP %d)" % (what, status))


def _mkcol(url: str, token: str, must_be_new: bool = False) -> None:
    status, body = _request("MKCOL", url, token)
    # 405: already exists, fine for a parent level, fatal for the run directory
    if status != 201 and not (status == 405 and not must_be_new):
        raise _failed("MKCOL " + url, status, body)


def _put(url: str, path: Path, token: str) -> None:
    with open(path, "rb") as f:
        status, body = _request("PUT", url, token, data=f, length=path.stat().st_size)
    if status not in (200, 201, 204):
        raise _failed("PUT " + url, status, body)


def _staged_in(inputs_dir: Path, name: str) -> List[str]:
    out = []
    for p in sorted(inputs_dir.glob("*.sample.json")):
        meta = json.loads(p.read_text(encoding="utf-8"))
        if meta.get("name") != name and meta.get("record"):
            out.append(meta["record"])
    return out


def _common_parent(paths: List[Path]) -> str:
    parents = [str(p.resolve().parent) for p in paths]
    common = Path(os.path.commonpath(parents))
    rel = os.path.relpath(common, Path.cwd())
    return rel.rstrip("/") + "/"


def check_port(recipe_path: str, step: str, port: str, files: List[Path],
               bundle: Optional[str] = None, args_kind: str = "sample") -> None:
    """Fail unless `step` has the output `port` and the output matches it.

    The port's kind decides (sample: data file and sample.json, which stage_out writes
    for --kind sample; product: a data file; file/record/parameter/directory: refused).
    """
    try:
        rec = recipe_mod.load(recipe_path)
    except (OSError, ValueError, KeyError) as e:
        raise StageOutError("cannot read recipe %s: %s" % (recipe_path, e))
    found = [s for s in rec.steps() if s.name == step]
    if not found:
        raise StageOutError("step %r is not in recipe %s" % (step, recipe_path))
    ports = [p for p in found[0].outputs if p.name == port]
    if not ports:
        raise StageOutError("step %s has no output port %r (it has: %s)"
                            % (step, port, ", ".join(p.name for p in found[0].outputs) or "none"))

    def fail(why: str) -> StageOutError:
        return StageOutError("step %s, port %s: %s" % (step, port, why))

    # kind rules: the output must be a bundle of the port's kind
    kind = ports[0].kind
    if kind not in ("sample", "product"):
        raise fail("port kind %r is not recorded by stage_out" % kind)
    if bundle is None:
        raise fail("a %s port is recorded from a bundle, give --bundle-out" % kind)
    if kind != args_kind:
        raise fail("port kind is %s but --kind %s was given%s" % (
            kind, args_kind, " (sample.json would not be written)" if kind == "sample" else ""))
    if not files:
        raise fail("bundle %s has no data file" % bundle)
    if kind == "sample" and not (Path(bundle) / "sample.json").is_file() \
            and args_kind != "sample":
        raise fail("bundle %s has no sample.json" % bundle)


BUNDLE_META = ("record.json", "sample.json")


def _bundle_walk(directory: str, what: str) -> List[str]:
    """Bundle-relative POSIX paths of all files below `directory` (sorted), except the
    top-level record.json and sample.json. Empty subdirectories are refused."""
    d = Path(directory)
    out = []
    for root, dirs, names in os.walk(str(d)):
        dirs.sort()
        rel = Path(root).relative_to(d)
        for sub in dirs:
            if (Path(root) / sub).is_symlink():
                raise StageOutError("%s %s holds a symlinked directory (%s); not allowed in a "
                                    "bundle" % (what, directory, (rel / sub).as_posix()))
        if root != str(d) and not dirs and not names:
            raise StageOutError("%s %s holds an empty subdirectory (%s)"
                                % (what, directory, rel.as_posix()))
        for n in sorted(names):
            r = (rel / n).as_posix()
            if r not in BUNDLE_META:
                out.append(r)
    return sorted(out)


def bundle_files(directory: str) -> List[Path]:
    """The product files of a bundle directory (recursive): everything but its top-level
    record.json and sample.json."""
    d = Path(directory)
    if not d.is_dir():
        raise StageOutError("bundle %s is not a directory" % directory)
    return [d / r for r in _bundle_walk(directory, "bundle")]


def check_input_bundle(directory: str) -> str:
    """Fail unless DIR/record.json exists and describes the files below it; return its path."""
    d = Path(directory)
    rec = d / "record.json"
    if not rec.is_file():
        raise StageOutError("input bundle %s has no record.json" % directory)
    try:
        doc = records.load_record(str(rec), Path.cwd())
        entries = records.files(doc)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise StageOutError("input bundle %s: cannot read record.json: %s" % (directory, e))
    for f in entries:
        if f.name in BUNDLE_META:
            raise StageOutError("input bundle %s: record.json lists %s, which is reserved for "
                                "the bundle itself" % (directory, f.name))
        if not records.is_safe_relpath(f.name):
            raise StageOutError("input bundle %s: unsafe file name in record: %r"
                                % (directory, f.name))
        path = d / f.name
        if not path.is_file():
            raise StageOutError("input bundle %s: file %s listed in record.json is missing"
                                % (directory, f.name))
        if records.sha256_file(path) != f.sha256:
            raise StageOutError("input bundle %s: file %s differs from record.json (sha256)"
                                % (directory, f.name))
    listed = {f.name for f in entries}
    present = set(_bundle_walk(directory, "input bundle"))
    if present != listed:
        extra, missing = sorted(present - listed), sorted(listed - present)
        raise StageOutError("input bundle %s: files differ from record.json (not listed: %s; "
                            "listed but missing: %s)" % (directory, ", ".join(extra) or "none",
                                                         ", ".join(missing) or "none"))
    return str(rec)


PHYSICS_ALLOWED = ("detectors",)


def publish(args: argparse.Namespace) -> None:
    name, run_id = args.name, args.run_id
    if bool(args.bundle_out) == bool(args.record_out):
        raise StageOutError("give exactly one of --record-out and --bundle-out")
    if args.bundle_out:
        if args.files:
            raise StageOutError("--bundle-out takes its files from the directory, not FILE...")
        if args.sample_json_out:
            raise StageOutError("--bundle-out writes sample.json itself, drop --sample-json-out")
        args.files = [str(p) for p in bundle_files(args.bundle_out)]
        args.record_out = str(Path(args.bundle_out) / "record.json")
        if args.kind == "sample":
            args.sample_json_out = str(Path(args.bundle_out) / "sample.json")
    # input bundles are checked before anything is sent or written
    args.input_record = list(args.input_record) + [check_input_bundle(d)
                                                   for d in args.input_bundle]
    for label, v in (("name", name), ("run id", run_id)):
        if not v or "/" in v or v in (".", ".."):
            raise StageOutError("unsafe %s: %r" % (label, v))
    paths = [Path(f) for f in args.files]
    # product file names: bundle-relative paths for a bundle, plain names otherwise
    if args.bundle_out:
        names = [p.relative_to(args.bundle_out).as_posix() for p in paths]
    else:
        names = [p.name for p in paths]
    for p, n in zip(paths, names):
        if not p.is_file():
            raise StageOutError("not a file: %s" % p)
        if n in BUNDLE_META:
            raise StageOutError("a product file may not be named %s (reserved for the bundle)"
                                % n)
        if not records.is_safe_relpath(n):
            raise StageOutError("unsafe file name: %r" % n)
    if len(set(names)) != len(names):
        raise StageOutError("file names are not unique")
    if bool(args.recipe) != bool(args.port):
        raise StageOutError("--recipe and --port go together")
    if args.recipe:
        check_port(args.recipe, args.step, args.port, paths, args.bundle_out, args.kind)
    sample = args.kind == "sample"
    if args.mixed_detectors and sample:
        raise StageOutError("--mixed-detectors applies to --kind product only (a sample record "
                            "would copy one misleading detector name)")
    extra_physics = {}
    for kv in args.physics:
        k, sep, v = kv.partition("=")
        if k not in PHYSICS_ALLOWED:
            raise StageOutError("--physics %r is not allowed; the allowed names are: %s (the "
                                "record's own provenance fields cannot be set from outside)"
                                % (k, ", ".join(PHYSICS_ALLOWED)))
        try:
            extra_physics[k] = json.loads(v)
        except ValueError as e:
            raise StageOutError("--physics %s: not JSON: %s" % (k, e))
    if sample and not args.samples:
        raise StageOutError("--samples is required for --kind sample")
    if not sample and args.source_key != "record":
        raise StageOutError("--source-key applies to --kind sample only")
    params = {}
    for kv in args.param:
        k, sep, v = kv.partition("=")
        if not sep:
            raise StageOutError("--param needs K=V: %r" % kv)
        params[k] = v

    token = None
    base = args.url.rstrip("/") if args.url else None
    if base:
        token = os.environ.get("S4P_TOKEN")
        if not token:
            raise StageOutError("S4P_TOKEN is not set")
        refusal = records.token_refusal(args.url)
        if refusal:
            raise StageOutError("refusing to upload: " + refusal)
    gen = args.source_key == "gen"
    store_name = ("gen/" if gen else "") + name
    name_url = run_url = None
    if base:
        name_url = "%s/%s" % (base, "/".join(urllib.parse.quote(x) for x in store_name.split("/")))
        run_url = "%s/%s" % (name_url, urllib.parse.quote(run_id))
        # Refuse before anything is written: a published record must keep its files.
        status, answer = _request("PROPFIND", run_url, token, headers={"Depth": "0"})
        if status in (200, 207):
            raise StageOutError("run directory %s/ already exists, refusing to write" % run_url)
        if status != 404:
            raise _failed("PROPFIND " + run_url, status, answer)

    # Input records: their identifiers and definition ids chain into this definition.
    inputs, input_defs, input_phys = [], [], []
    detectors = {}  # detectorDefinition -> detector name, over the input records
    for ref in args.input_record:
        try:
            doc = records.load_record(ref, Path.cwd())
            ident = records.dataset(doc)["identifier"]
            idef = records.definition(doc)["identifier"]
            input_phys.append(records.physics(doc))
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as e:
            raise StageOutError("cannot use input record %s: %s" % (ref, e))
        inputs.append(ident)
        input_defs.append(idef)
        if ident.startswith(records.PREFIX + "detector/"):  # the detector record itself
            detectors.setdefault(idef, ident.rsplit("/", 1)[1])
        elif input_phys[-1].get("detectorDefinition"):  # carried down from a reco record
            detectors.setdefault(input_phys[-1]["detectorDefinition"],
                                 input_phys[-1].get("detector"))
    chained = bool(args.recipe)

    physics: dict = {}
    base_content: dict = {}
    orig_def = original = None
    entry: dict = {}
    samples_json = Path(args.samples) if args.samples else None
    if sample:
        entry = json.loads(samples_json.read_text(encoding="utf-8"))["samples"][name]
        original = records.load_record(entry[args.source_key], samples_json.parent)
        orig_phys = records.physics(original)
        physics = {k: orig_phys[k] for k in COPIED if k in orig_phys}
        orig_def = records.definition(original)
        if orig_def is None:
            raise StageOutError("record %s has no sample definition (exampleOfWork)"
                                % entry[args.source_key])
        base_content = dict(physics)
        if gen:
            old = json.loads(orig_def["text"])
            base_content = {k: old[k] for k in ("reaction", "ecm", "level") if k in old}
        for ident in inputs:
            if ident.startswith(records.PREFIX + "detector/"):
                # a swapped detector must not keep the original record's detector name
                physics["detector"] = base_content["detector"] = ident.rsplit("/", 1)[1]

    # an unverified link on the source or on any input record (an input bundle's record
    # included) stays marked as unverified, through every product downstream
    for src in ([orig_phys] if sample else []) + input_phys:
            if src.get("basedOnVerified") is False:
                physics["basedOnVerified"] = False
                if "basedOnNote" in src:
                    physics["basedOnNote"] = src["basedOnNote"]
                break

    # the detector identity (definition id and name) reaches every record downstream of reco;
    # a run that mixes two detectors is refused
    if args.mixed_detectors:  # a comparison across designs has no single detector
        detectors = {}
    if len(detectors) > 1:
        raise StageOutError("the input records mix detectors (definitions %s); a run uses one "
                            "detector" % ", ".join(sorted(detectors)))
    for det_def, det_name in detectors.items():
        physics["detectorDefinition"] = det_def
        if det_name:
            physics["detector"] = det_name

    content = definition_content(base_content, args.definition_file, params,
                                 step=args.step if chained else None,
                                 inputs=input_defs if chained else None)
    def_id = records.definition_id(name, content)
    ok, reason = check_reproducible(args.git_commit, args.raw_base, args.definition_file,
                                    args.spec)
    physics.update(extra_physics)
    physics["reproducible"] = ok
    if not ok:
        physics["reproducibleReason"] = reason

    identifier = "%s%s%s/%s" % (records.PREFIX, "gen/" if gen else "", name, run_id)
    meta = None
    if args.sample_json_out and sample:
        # computed before anything is uploaded or written: a malformed samples.json entry
        # must not leave a record without its sample.json
        absent = [k for k in ("role", "group") if k not in entry]
        if absent:
            raise StageOutError("samples.json entry of sample %s has no %s"
                                % (name, " and ".join(absent)))
        meta = {"name": name, "role": entry["role"], "group": entry["group"],
                "crossSection": records.physics(original).get("crossSection"),
                "record": identifier, "definition": def_id}

    entries = [FileEntry(n, p.stat().st_size, records.sha256_file(p))
               for p, n in zip(paths, names)]
    relation = None
    if sample and def_id == orig_def["identifier"]:
        orig_id = records.dataset(original)["identifier"]
        same = sorted((f.name, f.sha256) for f in records.files(original)) == \
            sorted((f.name, f.sha256) for f in entries)
        relation = ("IsIdenticalTo" if same else "IsVariantFormOf", orig_id)

    if inputs:
        based_on = inputs
    elif sample:
        inputs_dir = Path(args.inputs_dir) if args.inputs_dir else samples_json.parent / "inputs"
        based_on = _staged_in(inputs_dir, name)
    else:
        based_on = []
    action = {"repository": args.repository, "commit": args.git_commit, "spec": args.spec,
              "step": args.step, "output_path": (args.location if args.location
                              else _common_parent([Path(args.bundle_out) / "x"]) if args.bundle_out
                              else _common_parent(paths)), "image": args.image,
              "parameters": params,
              "end_time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if args.recipe:
        action["step_ref"] = "%s%s/%s#step-%s" % (
            records.SPEC_BLOB, args.git_commit,
            args.recipe[2:] if args.recipe.startswith("./") else args.recipe, args.step)
    if os.environ.get("REANA_USER"):
        action["agent"] = os.environ["REANA_USER"]
    what = "Generated" if gen else ("Simulated" if sample else "Product")
    doc = records.build_record(
        name, "%s %s, recorded by step %s of run %s" % (what, name, args.step, run_id), entries,
        [Location(run_url + "/", True)] if run_url else [], physics, content,
        create_action=action, based_on=based_on, relation=relation, identifier=identifier)
    ds = records.dataset(doc)
    for i, text in enumerate(args.fixed_seed):
        pid = "#%s-fixedSeed-%d" % (name, i)
        doc["@graph"].append({"@id": pid, "@type": "PropertyValue", "name": "fixedSeed",
                              "value": text})
        ds["additionalProperty"].append({"@id": pid})
    # The location above keeps the URL scheme as given (davs:// or https://).
    record_name = name + "-ro-crate-metadata.json"
    body = (json.dumps(doc, indent=2) + "\n").encode("utf-8")

    if run_url:
        if gen:
            _mkcol("%s/gen" % base, token)
        _mkcol(name_url, token)
        _mkcol(run_url, token, must_be_new=True)
        made = set()
        for p, n in zip(paths, names):
            parts = n.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                sub = "/".join(parts[:i])
                if sub not in made:
                    _mkcol("%s/%s" % (run_url, urllib.parse.quote(sub)), token, must_be_new=True)
                    made.add(sub)
            _put("%s/%s" % (run_url, urllib.parse.quote(n)), p, token)
            print("stage_out: %s -> %s/" % (p, run_url))
        status, answer = _request("PUT", "%s/%s" % (run_url, record_name), token, data=body,
                                  length=len(body))
        if status not in (200, 201, 204):
            raise _failed("PUT of the record", status, answer)
    else:
        print("stage_out: no --url, nothing uploaded")
    out = Path(args.record_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if meta is not None:  # sample.json before record.json
        sj = Path(args.sample_json_out)
        sj.parent.mkdir(parents=True, exist_ok=True)
        tmp = sj.with_name(sj.name + ".part")
        tmp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, sj)
        print("stage_out: sample metadata %s" % sj)
    out.write_bytes(body)
    print("stage_out: record %s" % out)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", required=True, help="may be empty: no upload")
    ap.add_argument("--name", required=True)
    ap.add_argument("--samples", default=None)
    ap.add_argument("--kind", choices=("sample", "product"), default="sample")
    ap.add_argument("--source-key", choices=("record", "gen"), default="record")
    ap.add_argument("--recipe", default=None)
    ap.add_argument("--port", default=None)
    ap.add_argument("--input-record", action="append", default=[])
    ap.add_argument("--sample-json-out", default=None)
    ap.add_argument("--input-bundle", action="append", default=[])
    ap.add_argument("--record-out", default=None)
    ap.add_argument("--bundle-out", default=None)
    ap.add_argument("--location", default=None,
                    help="where the output ends up in the run's workspace, if it is written elsewhere "
                         "first (the CWL tools build in a scratch directory and move it there)")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--step", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--param", action="append", default=[])
    ap.add_argument("--definition-file", action="append", default=[])
    ap.add_argument("--fixed-seed", action="append", default=[],
                    help="a seed that cannot be set from the spec, e.g. 'Delphes RandomSeed 123 (card)'")
    ap.add_argument("--mixed-detectors", action="store_true",
                    help="the input records may use different detectors (a comparison): the "
                         "product records no detector identity")
    ap.add_argument("--physics", action="append", default=[],
                    help="NAME=JSON: an extra property of the record (e.g. the detectors of a comparison)")
    ap.add_argument("--git-commit", default="")
    ap.add_argument("--repository", default=REPOSITORY)
    ap.add_argument("--raw-base", default=RAW_BASE)
    ap.add_argument("--inputs-dir", default=None)
    ap.add_argument("--run-id", default=os.environ.get("REANA_WORKFLOW_UUID") or
                    datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)
    try:
        publish(args)
    except (StageOutError, OSError, KeyError, ValueError, http.client.HTTPException) as e:
        print("stage_out: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
