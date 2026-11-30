#!/usr/bin/env python3
"""Assemble the output bundles of one design run into a Provenance Run Crate, and read it.

  run_crate.py assemble RUN_DIR [--recipe recipe/ro-crate-metadata.json] [--workflow-name NAME]

RUN_DIR is what `design_run.py fetch` downloads: the workflow's final outputs (<sample>/ reco
bundles, stage1/, shapes/, stage2/, plots/, tracking/), each with a record.json, plus inputs/
with copies of the input records the run consumed (detector, generator and model records). The
assembler reads records from inputs/*.json and inputs/detector/*-ro-crate-metadata.json only;
the files of inputs/run/ (design, job and spec snapshots) are listed in the crate as Files.
assemble writes RUN_DIR/ro-crate-metadata.json and copies every record to
RUN_DIR/records/<identifier>.json (':' and '/' replaced by '_'), so the crate is self-contained.

The crate follows the Provenance Run Crate profile 0.6 (https://w3id.org/ro/wfrun/provenance/0.6,
the current version, checked 2026-11-27): the recipe's steps and ports are the prospective
provenance (ids exactly as in the recipe, #step-<id> and #port-<step>-<port>); every product
record gives a CreateAction (what the record's own CreateAction says) and a ControlAction whose
instrument is its step. A step the recipe says produces a bundle but whose bundle is missing
gets a ControlAction with a FailedActionStatus and no CreateAction. The crate's root says
`reproducible: false` with the records' reasons unless every record claims it is reproducible.

The comparison and restart tools read the crate with load():

  crate = run_crate.load(path)       # the ro-crate-metadata.json or its directory
  crate.records()                    # every record, as a dict (see _Record fields below)
  crate.record(identifier)
  crate.products(step_id)            # records produced by a step ("reco" or "#step-reco")
  crate.detector()                   # the detector record the reco records are based on
  crate.based_on_closure(identifier) # identifiers the record is (transitively) based on
  crate.steps()                      # the recipe steps the crate holds
  crate.missing_steps()              # steps that produced no bundle

A record dict has: identifier, name, role ("product" or "input"), step, port (the output port; for an input record, of its staging step), bundle
(products: the directory), based_on, physics, definition_id, files (path, name, size, sha256),
record_path (the copy in the crate), doc (the record itself).

Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Analysis" / "ee" / "reana"))
import records as rec  # noqa: E402
import recipe as recipe_mod  # noqa: E402

# The Provenance Run Crate profile is written against RO-Crate 1.3: its context maps
# ComputationalWorkflow, FormalParameter, input and output to the terms the profile checks
# (the 1.2 context, which the records use, maps them to the Bioschemas ones).
RO_CRATE = "https://w3id.org/ro/crate/1.3"
CONTEXT = [RO_CRATE + "/context", rec.WFRUN_CONTEXT]
PROVENANCE = "https://w3id.org/ro/wfrun/provenance/0.6"
WORKFLOW_RO_CRATE = "https://w3id.org/workflowhub/workflow-ro-crate/1.1"
PROFILES = list(rec.PROFILES) + [PROVENANCE, WORKFLOW_RO_CRATE]
PROFILE_NAMES = {rec.PROFILES[0]: "Process Run Crate", rec.PROFILES[1]: "Workflow Run Crate",
                 PROVENANCE: "Provenance Run Crate", WORKFLOW_RO_CRATE: "Workflow RO-Crate"}
RECIPE = "recipe/ro-crate-metadata.json"
SCHEMA = "http://schema.org/"
FAILED = SCHEMA + "FailedActionStatus"
COMPLETED = SCHEMA + "CompletedActionStatus"
NOT_BUNDLE_DIRS = ("inputs", "records")
# a staging step is one whose tool runs stage_in.py: it copies an existing record's files in
STAGE_IN_FILE = "Analysis/ee/reana/stage_in.py"
BUNDLE_KINDS = ("sample", "product")
CRATE_NAME = "ro-crate-metadata.json"


class RunCrateError(ValueError):
    pass


def step_entity(step: str) -> str:
    return "#step-" + step


def record_file_name(identifier: str) -> str:
    return "records/%s.json" % identifier.replace(":", "_").replace("/", "_")


def _ids(value) -> List[str]:
    return [v["@id"] if isinstance(v, dict) else v for v in rec._as_list(value)]


def _ref(i: str) -> dict:
    return {"@id": i}


def _read_record(path: Path) -> Tuple[dict, bytes]:
    raw = path.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    rec.dataset(doc)  # raises if it is no record
    return doc, raw


# --- assemble ----------------------------------------------------------------------------

def tool_file(step: recipe_mod.Step) -> Optional[str]:
    tools = [f for f in step.files if f.startswith("workflows/cwl/tools/") and f.endswith(".cwl")]
    return tools[0] if tools else None


def is_staging(step: recipe_mod.Step) -> bool:
    return STAGE_IN_FILE in step.files


def _tools_of(cwl: Path, repo: Path, seen: set) -> set:
    """Repo-relative paths of the tool files a workflow runs, following nested workflows."""
    text = cwl.read_text(encoding="utf-8")
    tools, in_steps = set(), False
    for line in text.splitlines():
        if re.match(r"^steps:", line):
            in_steps = True
        elif re.match(r"^\S", line):
            in_steps = False
        m = re.match(r"^\s+run:\s*(\S+)", line) if in_steps else None
        if not m:
            continue
        target = Path(os.path.normpath(os.path.join(str(cwl.parent), m.group(1))))
        if target in seen:
            continue
        seen.add(target)
        if re.search(r"^steps:", target.read_text(encoding="utf-8"), re.M):
            tools |= _tools_of(target, repo, seen)
        else:
            tools.add(target.relative_to(repo).as_posix())
    return tools


def entry_steps(recipe: recipe_mod.Recipe, entry: Path, repo: Path) -> set:
    """Names of the recipe steps the run's entry workflow contains (nested workflows followed)."""
    entry = Path(os.path.normpath(str(entry)))
    try:
        tools = _tools_of(entry, Path(os.path.normpath(str(repo))), {entry})
    except (OSError, ValueError) as e:
        raise RunCrateError("cannot read the entry workflow %s: %s" % (entry, e))
    return {s.name for s in recipe.steps() if tool_file(s) in tools}


def _collect(run_dir: Path, warnings: List[str]) -> Tuple[List[tuple], List[tuple]]:
    """(bundle dir name, doc, raw bytes) of the product bundles; (path, doc, raw) of the inputs."""
    products, inputs = [], []
    for d in sorted(p for p in run_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if d.name in NOT_BUNDLE_DIRS:
            continue
        if not (d / "record.json").is_file():
            warnings.append("directory %s has no record.json, ignored" % d.name)
            continue
        try:
            doc, raw = _read_record(d / "record.json")
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise RunCrateError("%s/record.json is not a record: %s" % (d.name, e))
        products.append((d.name, doc, raw))
    if (run_dir / "inputs").is_dir():
        # exactly these: inputs/*.json and inputs/detector/*-ro-crate-metadata.json
        # (inputs/run/ holds the design file and job snapshots, which are not records)
        found = list((run_dir / "inputs").glob("*.json")) + \
            list((run_dir / "inputs" / "detector").glob("*-ro-crate-metadata.json"))
        for p in sorted(found):
            if p.is_symlink():
                warnings.append("inputs/%s is a symbolic link, ignored"
                                % p.relative_to(run_dir / "inputs").as_posix())
                continue
            try:
                doc, raw = _read_record(p)
            except (OSError, ValueError, KeyError, TypeError) as e:
                warnings.append("inputs/%s is not a record (%s), ignored"
                                % (p.relative_to(run_dir / "inputs").as_posix(), e))
                continue
            inputs.append((p, doc, raw))
    return products, inputs


def _level(doc: dict) -> Optional[str]:
    try:
        return json.loads(rec.definition(doc)["text"]).get("level")
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def _create_action(doc: dict) -> dict:
    found = [e for e in doc["@graph"] if e.get("@type") == "CreateAction"]
    if len(found) != 1:
        raise RunCrateError("record %s has %d CreateActions, expected one"
                            % (rec.dataset(doc)["identifier"], len(found)))
    return found[0]


def assemble(run_dir: Path, recipe_path: Path, workflow_name: Optional[str] = None
             ) -> Tuple[dict, Dict[str, bytes], List[str]]:
    """(crate document, {crate-relative record path: bytes}, warnings)."""
    warnings: List[str] = []
    recipe = recipe_mod.load(recipe_path)
    recipe_doc = json.loads(Path(recipe_path).read_text(encoding="utf-8"))
    rgraph = recipe_doc["@graph"]
    rents = {e["@id"]: e for e in rgraph}
    rroot = rents["./"]
    main_id = _ids(rroot["mainEntity"])[0]
    steps = {s.name: s for s in recipe.steps()}
    order = {s.name: i for i, s in enumerate(recipe.steps())}

    bundles, inputs = _collect(Path(run_dir), warnings)
    items = []  # (step, port, bundle, doc, raw)
    for bundle, doc, raw in bundles:
        prod = rec.producer(doc)
        if prod is None:
            raise RunCrateError("%s/record.json has no CreateAction: not a product record" % bundle)
        step = prod["step"]
        if step not in steps:
            raise RunCrateError("%s/record.json is the record of step %r, which the recipe %s "
                                "does not have" % (bundle, step, recipe_path))
        ports = [o for o in steps[step].outputs if o.kind in BUNDLE_KINDS]
        if len(ports) != 1:
            raise RunCrateError("step %s has %d bundle output ports, expected one"
                                % (step, len(ports)))
        items.append((step, ports[0], bundle, doc, raw))
    items.sort(key=lambda t: (order[t[0]], t[2]))
    ids = [rec.dataset(t[3])["identifier"] for t in items] + \
          [rec.dataset(t[1])["identifier"] for t in inputs]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise RunCrateError("record identifiers occur more than once: %s" % ", ".join(dup))

    # --- records the run's records are based on but the crate does not hold ---------------------
    known = set(ids)
    unknown = sorted({b for t in items for b in rec.based_on(t[3]) if b not in known})
    for u in unknown:
        warnings.append("record %s is referred to (isBasedOn) but is neither a bundle of the run "
                        "nor in inputs/: the run is incomplete" % u)
    reco_ids = {rec.dataset(t[3])["identifier"] for t in items if t[0] == "reco"}
    for t in items:
        used = set(rec.based_on(t[3])) & reco_ids
        if t[0] != "reco" and used and used != reco_ids:
            warnings.append("record %s is based on %d of the %d reconstruction records of the run"
                            % (rec.dataset(t[3])["identifier"], len(used), len(reco_ids)))

    # --- reproducibility, taken from the records --------------------------------------------
    reasons, commits, unverified = [], set(), []
    for step, port, bundle, doc, raw in items:
        phys = rec.physics(doc)
        ident = rec.dataset(doc)["identifier"]
        if phys.get("reproducible") is not True:
            reasons.append(phys.get("reproducibleReason") or
                           "record %s does not say it is reproducible" % ident)
        commits.add(rec.producer(doc)["commit"])
        if phys.get("basedOnVerified") is False and phys.get("basedOnNote") not in unverified:
            unverified.append(phys.get("basedOnNote"))
    reasons = sorted(set(reasons))
    commit = next(iter(commits)) if len(commits) == 1 else ""
    if items and not reasons and len(commits) > 1:
        reasons = ["the records name different git commits: %s" % ", ".join(sorted(commits))]
    # a partial run is not reproducible: say which steps and records are missing

    graph: List[dict] = []
    graph.append({"@id": CRATE_NAME, "@type": "CreativeWork", "about": _ref("./"),
                  "conformsTo": [_ref(RO_CRATE)]})
    name = workflow_name or "FCC-ee design run"
    dates = sorted(rec.dataset(t[3]).get("datePublished", "") for t in items)
    root: dict = {"@id": "./", "@type": "Dataset", "name": name,
                  "description": "A design run of the FCC-ee GenToAna workflow: the records of its "
                                 "output bundles as a Provenance Run Crate.",
                  "datePublished": dates[-1] if dates and dates[-1] else
                  rroot.get("datePublished", "1970-01-01"),
                  "license": _ref(rec.LICENSE), "conformsTo": [_ref(p) for p in PROFILES],
                  "mainEntity": _ref(main_id), "hasPart": [], "mentions": []}
    graph.append(root)
    graph.append({"@id": rec.LICENSE, "@type": "CreativeWork", "name": "CC-BY-SA-4.0",
                  "description": "Creative Commons Attribution-ShareAlike 4.0 International, the "
                                 "license of the tutorial repository"})
    for p in PROFILES:
        graph.append({"@id": p, "@type": ["CreativeWork", "Profile"], "name": PROFILE_NAMES[p],
                      "version": p.rsplit("/", 1)[1]})

    # the recipe: the prospective provenance, with its own ids, restricted to the steps of the
    # run's entry workflow (the one the records name as their spec; a step of another entry,
    # such as the generator steps of gentoana.cwl, would need a tool no action refers to, which
    # the profile refuses) and to the ones that left something: a record, or a staged-in input
    specs = {rec.producer(t[3])["spec"] for t in items}
    if len(specs) > 1:
        raise RunCrateError("the records name different entry workflows: %s" % ", ".join(sorted(specs)))
    repo = Path(recipe_path).resolve().parent.parent
    in_entry = entry_steps(recipe, repo / next(iter(specs)), repo) if specs else set()
    present = {t[0] for t in items}
    tool_of = {s.name: tool_file(s) for s in steps.values()}
    staged = {}  # input record identifier -> (staging step, output port)
    for p_, doc_, raw_ in inputs:
        ident_ = rec.dataset(doc_)["identifier"]
        kind = {"detector": "record", "generator": "sample"}.get(_level(doc_), "product")
        cands = [(s.name, o) for s in recipe.steps() if s.name in in_entry and is_staging(s)
                 for o in s.outputs if o.kind == kind]
        if len(cands) == 1:
            staged[ident_] = cands[0]
        else:
            warnings.append("input record %s fits %d staging ports of kind %s: not tied to a port"
                            % (ident_, len(cands), kind))
    missing = [s.name for s in recipe.steps() if s.name in in_entry and not is_staging(s)
               and any(o.kind in BUNDLE_KINDS for o in s.outputs) and s.name not in present]
    for m in missing:
        reasons.append("step %s produced no bundle: the run is incomplete" % m)
    for u in unknown:
        reasons.append("record %s is referred to but is not in the run: the run is incomplete" % u)
    reasons = sorted(set(reasons))
    reproducible = bool(items) and not reasons and bool(commit)
    version = commit if reproducible else "uncommitted"
    blob = "%s%s/" % (rec.SPEC_BLOB, commit if reproducible else "HEAD")
    kept = present | set(missing) | {v[0] for v in staged.values()}
    for n in sorted(kept):
        if not tool_of[n]:
            raise RunCrateError("recipe step %s lists no workflows/cwl/tools/*.cwl file" % n)
    dropped = [step_entity(n) for n in steps if n not in kept]
    gone = set(dropped)
    for sid in dropped:
        gone |= set(_ids(rents[sid].get("input"))) | set(_ids(rents[sid].get("output")))
    still_used = set()
    for n in kept:
        still_used |= set(steps[n].files)
    for sid in dropped:
        gone |= set(_ids(rents[sid].get("hasPart"))) - still_used
    for e in rgraph:  # a connection with an end on a dropped port goes too
        if "ParameterConnection" in rec._as_list(e.get("@type")) and (
                _ids(e["sourceParameter"])[0] in gone or _ids(e["targetParameter"])[0] in gone):
            gone.add(e["@id"])
    skip = {CRATE_NAME, "./", rec.LICENSE, *PROFILES} | gone
    for e in rgraph:
        if e["@id"] in skip:
            continue
        e = dict(e)
        if e["@id"] == main_id:
            e["@type"] = list(rec._as_list(e["@type"])) + (["HowTo"] if "HowTo" not in e["@type"] else [])
            for key in ("step", "connection"):
                e[key] = [r for r in rec._as_list(e.get(key)) if r["@id"] not in gone]
        graph.append(e)
    root["hasPart"] = [_ref(i) for i in _ids(rroot.get("hasPart")) if i not in gone]
    by_id = {e["@id"]: e for e in graph}
    for name_ in steps:
        if name_ in kept:
            by_id[step_entity(name_)]["workExample"] = _ref("#tool-" + name_)
            graph.append({"@id": "#tool-" + name_, "@type": "SoftwareApplication", "name": name_,
                          "url": blob + tool_of[name_], "version": version})
    by_id[main_id]["hasPart"] = [_ref("#tool-" + n) for n in steps if n in kept]
    graph.append({"@id": "#engine", "@type": "SoftwareApplication", "name": "REANA",
                  "url": "https://www.reana.io/", "version": "unknown"})

    # records: copies, files, actions
    record_files: Dict[str, bytes] = {}
    creates, controls, all_results = [], [], []

    def add_record_file(doc, raw, about=None, bundle=None, example=None):
        ident = rec.dataset(doc)["identifier"]
        path = record_file_name(ident)
        if path in record_files:
            raise RunCrateError("records %s and another one both map to the file %s" % (ident, path))
        record_files[path] = raw
        e = {"@id": path, "@type": "File", "name": path.split("/", 1)[1],
             "encodingFormat": "application/json", "identifier": ident,
             "contentSize": str(len(raw)), "sha256": hashlib.sha256(raw).hexdigest()}
        if about:
            e["about"] = _ref(about)
        if example:
            e["exampleOfWork"] = _ref(example)
        if bundle:
            e["additionalProperty"] = [_ref("#record-bundle-" + bundle)]
            graph.append({"@id": "#record-bundle-" + bundle, "@type": "PropertyValue",
                          "name": "bundle", "value": bundle})
        graph.append(e)
        root["hasPart"].append(_ref(path))
        return path

    own = {i: record_file_name(i) for i in ids[:len(items)]}  # record files of the products
    in_paths = {}
    for p, doc, raw in inputs:
        ident = rec.dataset(doc)["identifier"]
        step_, port_ = staged.get(ident, (None, None))
        in_paths[ident] = add_record_file(doc, raw, example=port_.id if port_ else None)
        if step_:  # a staging action: the input record's files were copied in, nothing generated
            sid = ident.replace(":", "_").replace("/", "_")
            graph.append({"@id": "#stage-in-" + sid, "@type": "CreateAction",
                          "name": "Staged in %s" % ident, "instrument": _ref("#tool-" + step_),
                          "result": [_ref(in_paths[ident])], "actionStatus": COMPLETED})
            graph.append({"@id": "#control-stage-in-" + sid, "@type": "ControlAction",
                          "name": "Control of step %s" % step_, "instrument": _ref(step_entity(step_)),
                          "object": _ref("#stage-in-" + sid), "actionStatus": COMPLETED})
            creates.append("#stage-in-" + sid)
            controls.append("#control-stage-in-" + sid)
    for step, port, bundle, doc, raw in items:
        ident = rec.dataset(doc)["identifier"]
        ca = _create_action(doc)
        ents = rec._entities(doc)
        cid = ca["@id"]
        if cid in creates:
            raise RunCrateError("two records have the action %s" % cid)
        file_ids = []
        for f in rec.files(doc):
            if not rec.is_safe_relpath(f.name):
                raise RunCrateError("record %s: unsafe file name %r" % (ident, f.name))
            fid = "%s/%s" % (bundle, f.name)
            entity = {"@id": fid, "@type": "File", "name": f.name, "contentSize": str(f.size),
                      "sha256": f.sha256, "exampleOfWork": _ref(port.id)}
            on_disk = Path(run_dir) / bundle / f.name
            if on_disk.is_symlink():
                raise RunCrateError("%s is a symbolic link: refused (record %s)" % (fid, ident))
            if on_disk.is_file():
                got = rec.sha256_file(on_disk)
                if got != f.sha256:
                    raise RunCrateError("%s does not match record %s: its sha256 is %s, the record "
                                        "says %s" % (fid, ident, got, f.sha256))
            else:
                entity["description"] = ("not downloaded: the file is not in this crate; the "
                                         "record's size and sha256 are kept")
            graph.append(entity)
            file_ids.append(fid)
            root["hasPart"].append(_ref(fid))
        all_results += file_ids
        add_record_file(doc, raw, about=cid, bundle=bundle)
        copied = []
        for ref in rec._as_list(ca.get("object")):
            e = ents.get(ref["@id"]) if isinstance(ref, dict) else None
            if e is not None and e.get("@type") in ("PropertyValue",):
                graph.append(dict(e))
                copied.append(e["@id"])
        image = ents.get(_ids(ca.get("containerImage"))[0]) if ca.get("containerImage") else None
        # the inputs of the action: the records it is based on, as far as they are in the crate
        based = rec.based_on(doc)
        obj = copied + [own[b] if b in own else in_paths[b] for b in based if b in own or b in in_paths]
        action = {"@id": cid, "@type": "CreateAction", "name": ca["name"],
                  "instrument": _ref("#tool-" + step),
                  "object": [_ref(o) for o in obj], "result": [_ref(f) for f in file_ids],
                  "actionStatus": COMPLETED}
        for k in ("startTime", "endTime", "agent"):
            if k in ca:
                action[k] = ca[k]
        if image is not None:
            graph.append(dict(image))
            action["containerImage"] = _ref(image["@id"])
        graph.append(action)
        creates.append(cid)
        ctl = {"@id": "#control-" + cid[len("#create-"):], "@type": "ControlAction",
               "name": "Control of step %s" % step, "instrument": _ref(step_entity(step)),
               "object": _ref(cid), "actionStatus": COMPLETED}
        graph.append(ctl)
        controls.append(ctl["@id"])

    for m in missing:
        warnings.append("step %s produced no bundle: no record of it in %s" % (m, run_dir))
        ctl = {"@id": "#control-missing-" + m, "@type": "ControlAction",
               "name": "Control of step %s" % m, "instrument": _ref(step_entity(m)),
               "actionStatus": FAILED,
               "error": "no output bundle of step %s was found in the run directory" % m}
        graph.append(ctl)
        controls.append(ctl["@id"])
    controls.sort(key=lambda c: c)  # stable, independent of discovery order

    end_times = sorted(g["endTime"] for g in graph
                       if g.get("@type") == "CreateAction" and "endTime" in g)
    run_action = {"@id": "#workflow-run", "@type": "CreateAction", "name": "Run of " + name,
                  "instrument": _ref(main_id), "object": [_ref(p) for p in in_paths.values()],
                  "result": [_ref(f) for f in all_results]}
    organize = {"@id": "#organize", "@type": "OrganizeAction", "name": "Run of REANA for " + name,
                "instrument": _ref("#engine"), "object": [_ref(c) for c in controls],
                "result": _ref("#workflow-run")}
    if end_times:
        run_action["endTime"] = organize["endTime"] = end_times[-1]
    graph += [run_action, organize]
    root["mentions"] = [_ref(i) for i in ["#workflow-run", "#organize"] + creates + controls]
    # the design file and the job and spec snapshots fetch left in inputs/run/
    run_files = Path(run_dir) / "inputs" / "run"
    for f in sorted(run_files.iterdir()) if run_files.is_dir() else []:
        if f.is_file() and not f.is_symlink():
            data = f.read_bytes()
            fid = "inputs/run/" + f.name
            graph.append({"@id": fid, "@type": "File", "name": f.name,
                          "encodingFormat": "application/json" if f.suffix == ".json" else "application/yaml",
                          "contentSize": str(len(data)), "sha256": hashlib.sha256(data).hexdigest()})
            root["hasPart"].append(_ref(fid))

    # run-level provenance claims, carried from the records
    props = []

    def prop(id_, name_, value):
        graph.append({"@id": id_, "@type": "PropertyValue", "name": name_, "value": value})
        props.append(_ref(id_))

    prop("#run-reproducible", "reproducible", reproducible)
    if reproducible:
        prop("#run-gitCommit", "gitCommit", commit)
    for i, r in enumerate(reasons):
        prop("#run-reproducibleReason-%d" % i, "reproducibleReason", r)
    if unverified:
        prop("#run-basedOnVerified", "basedOnVerified", False)
        for i, n in enumerate(unverified):
            if n:
                prop("#run-basedOnNote-%d" % i, "basedOnNote", n)
    if missing:
        for i, m in enumerate(missing):
            prop("#run-missingStep-%d" % i, "missingStep", m)
    for i, u in enumerate(unknown):
        prop("#run-missingRecord-%d" % i, "missingRecord", u)
    root["additionalProperty"] = props
    return {"@context": CONTEXT, "@graph": graph}, record_files, warnings


def write_crate(run_dir: Path, recipe_path: Path, workflow_name: Optional[str] = None) -> List[str]:
    run_dir = Path(run_dir)
    doc, record_files, warnings = assemble(run_dir, recipe_path, workflow_name)
    out = run_dir / "records"
    out.mkdir(exist_ok=True)
    keep = {Path(p).name for p in record_files}
    for old in out.glob("*.json"):
        if old.name not in keep:
            old.unlink()
    for path, raw in record_files.items():
        (run_dir / path).write_bytes(raw)
    (run_dir / CRATE_NAME).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return warnings


# --- read --------------------------------------------------------------------------------

class RunCrate:
    def __init__(self, path: Path):
        path = Path(path)
        self.path = path / CRATE_NAME if path.is_dir() else path
        self.root_dir = self.path.parent
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            self._e = {e["@id"]: e for e in doc["@graph"]}
            self._root = self._e["./"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise RunCrateError("%s is not a run crate: %s" % (self.path, e))
        steps_of = {}
        for e in self._e.values():
            if e.get("@type") == "ControlAction" and "object" in e:
                steps_of[_ids(e["object"])[0]] = _ids(e["instrument"])[0][len("#step-"):]
        self._records: List[dict] = []
        for e in self._e.values():
            if "File" not in rec._as_list(e.get("@type")) or not e["@id"].startswith("records/"):
                continue
            try:
                doc_, _ = _read_record(self.root_dir / e["@id"])
            except (OSError, ValueError, KeyError, TypeError) as err:
                raise RunCrateError("%s: record copy %s unreadable: %s" % (self.path, e["@id"], err))
            self._records.append(self._record(e, doc_, steps_of))
        self._by_id = {r["identifier"]: r for r in self._records}

    def _record(self, e: dict, doc: dict, steps_of: dict) -> dict:
        ds = rec.dataset(doc)
        d = {"identifier": ds["identifier"], "name": ds.get("name"), "role": "input", "step": None,
             "port": None, "bundle": None, "files": [], "based_on": rec.based_on(doc),
             "physics": rec.physics(doc), "definition_id": rec.definition(doc)["identifier"],
             "record_path": e["@id"], "doc": doc}
        if e.get("about"):
            cid = _ids(e["about"])[0]
            d.update(role="product", step=steps_of.get(cid))
            for prop in rec._as_list(e.get("additionalProperty")):
                p = self._e[prop["@id"]]
                if p["name"] == "bundle":
                    d["bundle"] = p["value"]
            for fid in _ids(self._e[cid].get("result")):
                f = self._e[fid]
                d["files"].append({"path": fid, "name": f["name"], "size": int(f["contentSize"]),
                                   "sha256": f["sha256"]})
                d["port"] = _ids(f["exampleOfWork"])[0]
        elif e.get("exampleOfWork"):  # an input record: the staging step's output port
            d["port"] = _ids(e["exampleOfWork"])[0]
        return d

    def records(self) -> List[dict]:
        return list(self._records)

    def record(self, identifier: str) -> dict:
        if identifier not in self._by_id:
            raise KeyError("no record %r in %s (it has: %s)"
                           % (identifier, self.path, ", ".join(sorted(self._by_id)) or "none"))
        return self._by_id[identifier]

    def products(self, step_id: str) -> List[dict]:
        step = step_id[len("#step-"):] if step_id.startswith("#step-") else step_id
        return [r for r in self._records if r["role"] == "product" and r["step"] == step]

    def steps(self) -> List[str]:
        """Names of the recipe steps the crate holds (the steps of the run's entry workflow)."""
        return [i[len("#step-"):] for i in self._e if i.startswith("#step-")]

    def missing_steps(self) -> List[str]:
        return [_ids(e["instrument"])[0][len("#step-"):] for e in self._e.values()
                if e.get("@type") == "ControlAction" and "object" not in e
                and e.get("actionStatus") == FAILED]

    def file_path(self, rel: str) -> Path:
        return self.root_dir / rel

    def property(self, name: str):
        """Values of the root's additionalProperty `name` (reproducible, reproducibleReason, ...)."""
        return [self._e[p["@id"]]["value"] for p in rec._as_list(self._root.get("additionalProperty"))
                if self._e[p["@id"]]["name"] == name]

    def detector(self) -> dict:
        """The detector record the crate's reco records are based on, as
        {identifier, name, definition_id, baseline, edits, record}."""
        found: Dict[str, dict] = {}
        reco = self.products("reco")
        if not reco:
            raise RunCrateError("%s has no reco record, so there is no detector to find" % self.path)
        for r in reco:
            for b in r["based_on"]:
                cand = self._by_id.get(b)
                if cand is None:
                    continue
                try:
                    level = json.loads(rec.definition(cand["doc"])["text"]).get("level")
                except (ValueError, TypeError, KeyError):
                    level = None
                if level == "detector":
                    found[b] = cand
        if not found:
            raise RunCrateError(
                "%s: none of the reco records is based on a detector record that the crate holds "
                "(based on: %s)" % (self.path, ", ".join(sorted({b for r in reco for b in r["based_on"]}))))
        if len(found) > 1:
            raise RunCrateError("%s: the reco records are based on several detector records: %s"
                                % (self.path, ", ".join(sorted(found))))
        r = next(iter(found.values()))
        return {"identifier": r["identifier"], "name": r["physics"].get("detector", r["name"]),
                "definition_id": r["definition_id"], "baseline": r["physics"].get("baseline"),
                "edits": r["physics"].get("edits", []), "record": r}

    def based_on_closure(self, identifier: str) -> List[str]:
        """Identifiers the record is based on, directly or not (breadth first, no duplicates).
        An identifier the crate holds no record of is a leaf."""
        self.record(identifier)
        out: List[str] = []
        todo = [identifier]
        while todo:
            cur = todo.pop(0)
            for b in (self._by_id[cur]["based_on"] if cur in self._by_id else []):
                if b not in out and b != identifier:
                    out.append(b)
                    todo.append(b)
        return out


def load(path) -> RunCrate:
    return RunCrate(Path(path))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("assemble", help="write RUN_DIR/ro-crate-metadata.json")
    a.add_argument("run_dir")
    a.add_argument("--recipe", default=RECIPE)
    a.add_argument("--workflow-name", default=None)
    args = ap.parse_args(argv)
    try:
        warnings = write_crate(Path(args.run_dir), Path(args.recipe), args.workflow_name)
    except (RunCrateError, OSError, ValueError, KeyError) as e:
        print("run_crate: %s" % e, file=sys.stderr)
        return 2
    for w in warnings:
        print("run_crate: warning: " + w, file=sys.stderr)
    print("run_crate: wrote %s" % (Path(args.run_dir) / CRATE_NAME))
    return 0


if __name__ == "__main__":
    sys.exit(main())
