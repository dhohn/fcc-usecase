"""tools/run_crate.py: a run's output bundles become one Provenance Run Crate."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import records
from run_fixture import ROOT, SAMPLES, ZZ, build_run
from test_conformance import VALIDATOR_BUG, validate

sys.path.insert(0, str(ROOT / "tools"))
import run_crate  # noqa: E402

RECIPE = ROOT / "recipe" / "ro-crate-metadata.json"
TOOL = ROOT / "tools" / "run_crate.py"
PRODUCT_STEPS = ["reco", "stage1", "cut-variable-shapes", "stage2", "plots", "tracking-perf"]
PROVENANCE = "provenance-run-crate-0.6"
STAGING = ["stage-in-gen"] * 3 + ["stage-in-detector", "stage-in-model"]


def assemble(run, *extra):
    return subprocess.run([sys.executable, str(TOOL), "assemble", str(run), "--recipe", str(RECIPE),
                           *extra], capture_output=True, text=True)


def crate_doc(run):
    return json.loads((run / "ro-crate-metadata.json").read_text())


def graph(run):
    return {e["@id"]: e for e in crate_doc(run)["@graph"]}


def ids(value):
    return [v["@id"] for v in (value if isinstance(value, list) else [value])]


@pytest.fixture
def run(tmp_path):
    r = build_run(tmp_path)
    p = assemble(r)
    assert p.returncode == 0, p.stderr
    return r


def of_type(g, t):
    return [e for e in g.values() if e.get("@type") == t]


def test_assemble_fixture_run(run):
    g = graph(run)
    docs = {d.parent.name: json.loads(d.read_text()) for d in run.glob("*/record.json")}
    assert len(docs) == 8
    creates = {e["@id"]: e for e in of_type(g, "CreateAction")}
    controls = of_type(g, "ControlAction")
    for bundle, doc in docs.items():
        action = [e for e in doc["@graph"] if e.get("@type") == "CreateAction"][0]
        mine = creates[action["@id"]]
        want = sorted("%s/%s" % (bundle, f.name) for f in records.files(doc))
        assert sorted(ids(mine["result"])) == want
        for f in want:  # a data file is an example of its output port
            assert g[f]["exampleOfWork"]["@id"].startswith("#port-")
    # one CreateAction per product record, one per staged-in input record, and the workflow run's
    tool_actions = [c for c in creates.values() if c["instrument"]["@id"].startswith("#tool-")]
    assert len(tool_actions) == len(docs) + 5 and len(creates) == len(docs) + 6
    assert sorted(c["instrument"]["@id"] for c in controls) == sorted(
        "#step-" + s for s in ["reco"] * 3 + PRODUCT_STEPS[1:] + STAGING)
    staged = {c["@id"]: c for c in creates.values() if c["@id"].startswith("#stage-in-")}
    ports = sorted(g[ids(c["result"])[0]]["exampleOfWork"]["@id"] for c in staged.values())
    assert ports == sorted(["#port-stage-in-gen-gen_sample"] * 3 + [
        "#port-stage-in-detector-record", "#port-stage-in-model-model"])
    assert all("object" not in c and ids(c["result"])[0].startswith("records/") for c in staged.values())
    assert all(ids(c["object"])[0] in creates for c in controls)
    organize = of_type(g, "OrganizeAction")
    assert len(organize) == 1
    assert sorted(ids(organize[0]["object"])) == sorted(c["@id"] for c in controls)
    assert g["#workflow-run"]["instrument"] == g["./"]["mainEntity"]
    # ports and steps keep the recipe's ids; the data files sit at <bundle>/<file>
    assert "#step-reco" in g and "#port-reco-reco_sample" in g
    # the staging steps and their connections into reco stay; the generator steps (not in the
    # design-from-records entry workflow) are not in the crate
    assert "#step-stage-in-detector" in g and "#conn-stage-in-detector-record-reco-detector_record" in g
    assert "#step-gen-pythia" not in g and not [i for i in g if i.startswith("#conn-gen-")]
    assert g["plots/sub/mass.png"]["exampleOfWork"] == {"@id": "#port-plots-plots"}
    assert g["tracking/summary.json"]["exampleOfWork"] == {"@id": "#port-tracking-perf-tracking"}
    assert "inputs" not in json.dumps(crate_doc(run))
    # every record is copied into the crate
    assert len(list((run / "records").glob("*.json"))) == len(docs) + 5
    root = g["./"]
    assert root["conformsTo"] == [{"@id": u} for u in (
        "https://w3id.org/ro/wfrun/process/0.6", "https://w3id.org/ro/wfrun/workflow/0.6",
        "https://w3id.org/ro/wfrun/provenance/0.6", "https://w3id.org/workflowhub/workflow-ro-crate/1.1")]
    for p in root["conformsTo"]:
        assert "Profile" in g[p["@id"]]["@type"]
    assert len(g) == len(crate_doc(run)["@graph"])  # no entity twice
    assert root["license"] == {"@id": "https://spdx.org/licenses/CC-BY-SA-4.0"}
    for e in of_type(g, "SoftwareApplication"):
        assert e["url"] and e["version"]


def test_crate_validates(run):
    doc = crate_doc(run)
    for profile in (PROVENANCE, "workflow-run-crate-0.6", "process-run-crate-0.6"):
        must, msgs = validate(run.parent, doc, profile, VALIDATOR_BUG)
        assert not must, "%s:\n%s" % (profile, "\n".join(msgs))
    for profile in ("workflow-ro-crate-1.1",):
        must, msgs = validate(run.parent, doc, profile, VALIDATOR_BUG)
        assert not must, "%s:\n%s" % (profile, "\n".join(msgs))


def test_missing_step_marked(tmp_path):
    r = build_run(tmp_path)
    shutil.rmtree(r / "tracking")
    p = assemble(r)
    assert p.returncode == 0 and "tracking-perf" in p.stderr, p.stderr
    g = graph(r)
    failed = [e for e in of_type(g, "ControlAction") if e["instrument"] == {"@id": "#step-tracking-perf"}]
    assert len(failed) == 1
    assert failed[0]["actionStatus"].endswith("FailedActionStatus") and "object" not in failed[0]
    assert not [e for e in g.values() if e.get("@type") == "CreateAction"
                and e["instrument"] == {"@id": "#tool-tracking-perf"}]
    assert "#control-missing-tracking-perf" in ids(of_type(g, "OrganizeAction")[0]["object"])
    crate = run_crate.load(r)
    assert crate.missing_steps() == ["tracking-perf"] and crate.products("tracking-perf") == []
    # the profile wants every ControlAction to name the tool run it controlled (check 6.2) and every
    # tool to be the instrument of an action (2.2); a step that never ran has neither, which is
    # what the crate says, so these two checks are skipped here
    must, msgs = validate(tmp_path, crate_doc(r), PROVENANCE,
                          VALIDATOR_BUG + [PROVENANCE + "_6.2", PROVENANCE + "_2.2"])
    assert not must, "\n".join(msgs)


def test_not_reproducible_propagates(run):
    # the fixture's records were made without a git commit
    g = graph(run)
    root = g["./"]
    props = {g[p["@id"]]["name"]: g[p["@id"]]["value"] for p in root["additionalProperty"]
             if g[p["@id"]]["name"] != "reproducibleReason"}
    assert props["reproducible"] is False and "gitCommit" not in props
    reasons = [g[p["@id"]]["value"] for p in root["additionalProperty"]
               if g[p["@id"]]["name"] == "reproducibleReason"]
    assert reasons == ["no git commit given, the submitted workspace cannot be tied to a commit"]
    assert props["basedOnVerified"] is False  # the ZZ marker is carried too
    crate = run_crate.load(run)
    assert crate.property("reproducible") == [False]
    assert crate.property("reproducibleReason") == reasons
    # the software the crate names is not tied to a commit either
    assert {e["version"] for e in of_type(g, "SoftwareApplication") if e["@id"] != "#engine"} == {"uncommitted"}


def test_reproducible_records_give_a_reproducible_crate(tmp_path):
    r = build_run(tmp_path)
    for p in r.glob("*/record.json"):
        doc = json.loads(p.read_text())
        for e in doc["@graph"]:
            if e.get("name") == "reproducible":
                e["value"] = True
            if e.get("name") == "reproducibleReason":
                e["name"] = "other"
            if "codeRepository" in e:
                e["version"] = "abc1234"
        p.write_text(json.dumps(doc))
    assert assemble(r).returncode == 0
    crate = run_crate.load(r)
    assert crate.property("reproducible") == [True] and crate.property("gitCommit") == ["abc1234"]


def test_detector_found_through_records(tmp_path):
    idea = run_crate.load(self_assembled(build_run(tmp_path / "a"))).detector()
    assert idea["identifier"] == "fcc-tutorial:detector/IDEA" and idea["name"] == "IDEA"
    assert idea["edits"] == []
    b05 = run_crate.load(self_assembled(build_run(tmp_path / "b", "IDEA_B05"))).detector()
    assert b05["identifier"] == "fcc-tutorial:detector/IDEA_B05"
    assert b05["edits"] == [{"set": {"module": None, "name": "B", "value": "0.5"}}]
    assert b05["baseline"] == "fcc-tutorial:detector/IDEA"
    assert b05["definition_id"] != idea["definition_id"]


def self_assembled(run):
    assert assemble(run).returncode == 0
    return run


def test_detector_errors(tmp_path):
    r = self_assembled(build_run(tmp_path / "a"))
    # no detector record in the crate
    shutil.rmtree(r / "inputs")
    assert assemble(r).returncode == 0
    with pytest.raises(run_crate.RunCrateError, match="detector"):
        run_crate.load(r).detector()


def test_records_products_and_closure(run):
    crate = run_crate.load(run)
    assert [len(crate.products(s)) for s in PRODUCT_STEPS] == [3, 1, 1, 1, 1, 1]
    assert crate.products("#step-reco") == crate.products("reco")
    s2 = crate.products("stage2")[0]
    closure = crate.based_on_closure(s2["identifier"])
    reco = {r["identifier"] for r in crate.products("reco")}
    stage1 = crate.products("stage1")[0]["identifier"]
    assert reco <= set(closure) and stage1 in closure
    assert "fcc-tutorial:detector/IDEA" in closure and "fcc-tutorial:gen/p8_ee_ZZ_mumu_ecm240" in closure
    assert crate.based_on_closure("fcc-tutorial:detector/IDEA") == []
    assert crate.record(s2["identifier"])["port"] == "#port-stage2-stage2"
    assert s2["bundle"] == "stage2" and s2["files"][0]["path"] == "stage2/out.root"
    assert {r["role"] for r in crate.records()} == {"product", "input"}
    with pytest.raises(KeyError, match="no record"):
        crate.record("fcc-tutorial:nope")
    tracking = crate.products("tracking-perf")[0]
    summary = json.loads(crate.file_path("tracking/summary.json").read_text())
    assert summary["samples"] == list(SAMPLES) and tracking["bundle"] == "tracking"
    assert ZZ in {Path(b["path"]).parent.name for r in crate.products("reco") for b in r["files"]}


def test_assemble_is_deterministic(tmp_path):
    r = build_run(tmp_path)
    assert assemble(r).returncode == 0
    first = (r / "ro-crate-metadata.json").read_bytes()
    copies = {p.name: p.read_bytes() for p in (r / "records").glob("*.json")}
    assert assemble(r).returncode == 0
    assert (r / "ro-crate-metadata.json").read_bytes() == first
    assert {p.name: p.read_bytes() for p in (r / "records").glob("*.json")} == copies


def test_unknown_step_is_an_error(tmp_path):
    r = build_run(tmp_path)
    p = r / "plots" / "record.json"
    doc = json.loads(p.read_text())
    for e in doc["@graph"]:
        if e.get("@type") == "CreateAction":
            e["name"] = "Run of step nonsense"
    p.write_text(json.dumps(doc))
    out = assemble(r)
    assert out.returncode == 2 and "nonsense" in out.stderr


def run_props(run, name):
    g = graph(run)
    return [g[p["@id"]]["value"] for p in g["./"]["additionalProperty"] if g[p["@id"]]["name"] == name]


def test_complete_run_has_no_warning(run):
    assert "warning" not in assemble(run).stderr
    assert run_props(run, "missingRecord") == []


def test_missing_reco_bundle_is_reported(tmp_path):
    r = build_run(tmp_path)
    sample = SAMPLES[1]
    ident = json.loads((r / sample / "record.json").read_text())
    ident = records.dataset(ident)["identifier"]
    shutil.rmtree(r / sample)
    p = assemble(r)
    assert p.returncode == 0 and ident in p.stderr and "incomplete" in p.stderr, p.stderr
    assert run_props(r, "missingRecord") == [ident]
    assert len(run_crate.load(r).products("reco")) == 2


def test_missing_input_record_is_reported(tmp_path):
    r = build_run(tmp_path)
    (r / "inputs" / "detector-IDEA.json").unlink()
    p = assemble(r)
    assert p.returncode == 0 and "fcc-tutorial:detector/IDEA" in p.stderr, p.stderr
    assert run_props(r, "missingRecord") == ["fcc-tutorial:detector/IDEA"]


def test_unused_reco_record_is_warned(tmp_path):
    r = build_run(tmp_path)
    doc = json.loads((r / "tracking" / "record.json").read_text())
    ds = records.dataset(doc)
    gone = [i for i in ds["isBasedOn"] if SAMPLES[0] in i["@id"]]
    ds["isBasedOn"] = [i for i in ds["isBasedOn"] if i not in gone]
    (r / "tracking" / "record.json").write_text(json.dumps(doc))
    assert "based on 2 of the 3 reconstruction records" in assemble(r).stderr


def test_record_file_name_collision_fails(tmp_path):
    r = build_run(tmp_path)
    # two identifiers that differ only in ':' versus '_'
    other = json.loads((r / "inputs" / "model.json").read_text())  # a record that exists
    records.dataset(other)["identifier"] = "fcc-tutorial_gen_p8_ee_ZZ_mumu_ecm240"
    (r / "inputs" / "clash.json").write_text(json.dumps(other))
    p = assemble(r)
    assert p.returncode == 2 and "both map to the file" in p.stderr, p.stderr


def test_partial_run_is_not_reproducible(tmp_path):
    r = build_run(tmp_path)
    for p in r.glob("*/record.json"):  # records that all claim to be reproducible
        doc = json.loads(p.read_text())
        for e in doc["@graph"]:
            if e.get("name") == "reproducible":
                e["value"] = True
            if e.get("name") == "reproducibleReason":
                e["name"] = "other"
            if "codeRepository" in e:
                e["version"] = "abc1234"
        p.write_text(json.dumps(doc))
    shutil.rmtree(r / "tracking")
    assert assemble(r).returncode == 0
    crate = run_crate.load(r)
    assert crate.property("reproducible") == [False] and crate.property("gitCommit") == []
    assert crate.property("missingStep") == ["tracking-perf"]
    assert any("tracking-perf" in x for x in crate.property("reproducibleReason"))


def test_missing_record_makes_run_not_reproducible(tmp_path):
    r = build_run(tmp_path)
    for p in r.glob("*/record.json"):
        doc = json.loads(p.read_text())
        for e in doc["@graph"]:
            if e.get("name") == "reproducible":
                e["value"] = True
            if e.get("name") == "reproducibleReason":
                e["name"] = "other"
        p.write_text(json.dumps(doc))
    (r / "inputs" / "detector-IDEA.json").unlink()
    assert assemble(r).returncode == 0
    crate = run_crate.load(r)
    assert crate.property("reproducible") == [False]
    assert any("fcc-tutorial:detector/IDEA" in x for x in crate.property("reproducibleReason"))


def test_tampered_file_fails_assemble(tmp_path):
    r = build_run(tmp_path)
    (r / "tracking" / "summary.json").write_text('{"tampered": true}')
    p = assemble(r)
    assert p.returncode == 2 and "tracking/summary.json" in p.stderr and "sha256" in p.stderr, p.stderr


def test_absent_file_is_marked_not_failed(tmp_path):
    r = build_run(tmp_path)
    gone = next(f for f in sorted(r.glob("*/*.root")) if f.parent.name != "inputs")
    rel = "%s/%s" % (gone.parent.name, gone.name)
    gone.unlink()
    p = assemble(r)
    assert p.returncode == 0, p.stderr
    e = graph(r)[rel]
    assert "not downloaded" in e["description"] and e["sha256"] and e["contentSize"]
    present = [x for x in graph(r).values() if x.get("@type") == "File" and "sha256" in x
               and x["@id"] != rel and "description" in x and "not downloaded" in x["description"]]
    assert present == []


def test_engine_version_is_not_invented(run):
    assert graph(run)["#engine"]["version"] == "unknown"


def test_symlinked_bundle_file_is_refused(tmp_path):
    r = build_run(tmp_path)
    f = r / "tracking" / "summary.json"
    real = tmp_path / "elsewhere.json"
    real.write_bytes(f.read_bytes())
    f.unlink()
    f.symlink_to(real)
    p = assemble(r)
    assert p.returncode == 2 and "tracking/summary.json" in p.stderr and "symbolic link" in p.stderr
