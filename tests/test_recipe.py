import json
import re
from pathlib import Path

import pytest

import recipe

ROOT = Path(__file__).resolve().parent.parent
CRATE = ROOT / "recipe" / "ro-crate-metadata.json"


def test_defining_files_exist():
    r = recipe.load(CRATE)
    for s in r.steps():
        assert s.files, s.name
        for f in s.files:
            assert (ROOT / f).is_file(), (s.name, f)


def test_downstream_of_reco():
    r = recipe.load(CRATE)
    assert r.downstream(["reco"]) == ["reco", "stage1", "cut-variable-shapes", "stage2", "plots", "tracking-perf"]
    assert r.downstream(["stage-in-gen"])[:2] == ["stage-in-gen", "reco"]
    assert "stage-in-gen" not in r.downstream(["reco"])
    assert r.downstream(["gen-whizard"])[:3] == ["gen-whizard", "gen-pythia", "reco"]


def test_ports_and_consumers():
    r = recipe.load(CRATE)
    steps = {s.name: s for s in r.steps()}
    reco = steps["reco"]
    assert [p.name for p in reco.inputs] == [
        "card", "detector_record", "gen_sample", "output_settings", "recipe", "records",
        "samples_json", "spec", "steering", "tool_cwl", "tools", "workflow_cwl"]
    assert [(p.name, p.kind) for p in reco.outputs] == [("reco_sample", "sample")]
    out = reco.outputs[0]
    assert out.id == "#port-reco-reco_sample"
    assert {p.name: p.kind for p in reco.inputs}["gen_sample"] == "sample"
    assert {p.name: p.kind for p in reco.inputs}["detector_record"] == "record"
    assert steps["stage-in-gen"].outputs[0].kind == "sample"
    assert steps["gen-pythia"].outputs[0].kind == "sample"
    assert steps["stage1"].outputs[0].kind == "product"
    assert r.consumers(out.id) == ["stage1", "stage2", "tracking-perf"]
    assert r.consumers("#port-stage-in-gen-gen_sample") == ["reco"]
    assert r.consumers("#port-gen-pythia-gen_sample") == ["reco"]
    assert r.consumers("#port-plots-plots") == []


def test_parameters_are_the_scalar_inputs():
    r = recipe.load(CRATE)
    steps = {s.name: s for s in r.steps()}
    assert set(steps["stage1"].parameters) == {
        "git_commit", "key4hep_release", "ncpus", "stage_out_url"}
    assert "seed" in steps["gen-whizard"].parameters


def test_recipe_loads_in_rocrate_py():
    from rocrate.rocrate import ROCrate
    crate = ROCrate(str(CRATE.parent))
    main = crate.mainEntity
    assert main.id == "workflows/cwl/gentoana.cwl"
    assert "ComputationalWorkflow" in main.type
    step_ids = [e["@id"] for e in main["step"]]
    assert step_ids == ["#step-" + s.name for s in recipe.load(CRATE).steps()]
    for sid in step_ids:
        assert crate.dereference(sid) is not None


def _doc():
    return json.loads(CRATE.read_text())


def _entity(doc, eid):
    return [e for e in doc["@graph"] if e["@id"] == eid][0]


def test_dangling_connection_is_refused():
    d = _doc()
    conn = [e for e in d["@graph"] if e.get("@type") == "ParameterConnection"][0]
    conn["targetParameter"] = {"@id": "#port-stage1-typo"}
    with pytest.raises(ValueError, match="#port-stage1-typo"):
        recipe.Recipe(d)


def test_connection_from_input_port_is_refused():
    d = _doc()
    conn = _entity(d, "#conn-reco-reco_sample-stage1-reco_samples")
    conn["sourceParameter"] = {"@id": "#port-stage1-reco_samples"}
    with pytest.raises(ValueError, match="#port-stage1-reco_samples"):
        recipe.Recipe(d)


def test_duplicate_step_name_is_refused():
    d = _doc()
    _entity(d, "#step-plots")["name"] = "stage2"
    with pytest.raises(ValueError, match="stage2"):
        recipe.Recipe(d)


def test_missing_referenced_entity_is_refused():
    d = _doc()
    d["@graph"] = [e for e in d["@graph"] if e["@id"] != "#port-reco-detector_record"]
    with pytest.raises(ValueError, match="#port-reco-detector_record"):
        recipe.Recipe(d)


def test_missing_main_entity_or_position_is_refused():
    d = _doc()
    del _entity(d, "./")["mainEntity"]
    with pytest.raises(ValueError, match="mainEntity"):
        recipe.Recipe(d)
    d = _doc()
    del _entity(d, "#step-plots")["position"]
    with pytest.raises(ValueError, match="#step-plots"):
        recipe.Recipe(d)


# --- generated-crate format (bundleKind), on small fixtures ---

FIX = ROOT / "tests" / "fixtures"


def _fix(name):
    return json.loads((FIX / name).read_text())


def test_mini_kinds_and_parameters():
    r = recipe.load(FIX / "recipe-mini.json")
    gen, stage1 = r.steps()
    assert [s.name for s in r.steps()] == ["gen", "stage1"]
    assert [(p.name, p.kind) for p in gen.outputs] == [("gen_sample", "sample")]
    assert gen.parameters == ["seed"]
    assert [(p.name, p.kind) for p in stage1.inputs] == [("reco_samples", "sample")]
    assert [(p.name, p.kind) for p in stage1.outputs] == [("stage1", "product")]
    assert r.connections() == [("#port-gen-gen_sample", "#port-stage1-reco_samples")]
    assert r.consumers("#port-gen-gen_sample") == ["stage1"]
    assert r.downstream(["gen"]) == ["gen", "stage1"]


def test_design_fixture_kinds():
    r = recipe.load(FIX / "recipe-design.json")
    steps = {s.name: s for s in r.steps()}
    assert [s.name for s in r.steps()] == ["stage-in-detector", "reco", "stage1"]
    assert {p.name: p.kind for p in steps["stage-in-detector"].outputs}["record"] == "record"
    assert {p.name: p.kind for p in steps["reco"].inputs} == {
        "gen_sample": "sample", "card": "file", "output_settings": "file",
        "detector_record": "record"}
    assert steps["reco"].outputs[0].kind == "sample"
    assert steps["stage1"].outputs[0].kind == "product"
    assert len(r.connections()) == 4


def test_unknown_bundle_kind_is_refused():
    d = _fix("recipe-mini.json")
    _entity(d, "#port-gen-gen_sample")["additionalProperty"][0]["value"] = "blob"
    with pytest.raises(ValueError, match="#port-gen-gen_sample"):
        recipe.Recipe(d)


def test_port_without_bundle_kind_is_refused_in_the_generated_crate():
    d = _doc()
    del _entity(d, "#port-plots-plots")["additionalProperty"]
    with pytest.raises(ValueError, match="#port-plots-plots"):
        recipe.Recipe(d)


def test_fixture_dangling_connection_is_refused():
    d = _fix("recipe-mini.json")
    conn = [e for e in d["@graph"] if e.get("@type") == "ParameterConnection"][0]
    conn["targetParameter"] = {"@id": "#port-stage1-typo"}
    with pytest.raises(ValueError, match="#port-stage1-typo"):
        recipe.Recipe(d)


def test_fixture_connection_from_input_port_is_refused():
    d = _fix("recipe-mini.json")
    conn = [e for e in d["@graph"] if e.get("@type") == "ParameterConnection"][0]
    conn["sourceParameter"] = {"@id": "#port-stage1-reco_samples"}
    with pytest.raises(ValueError, match="#port-stage1-reco_samples"):
        recipe.Recipe(d)


def test_file_kind_in_design_fixture():
    r = recipe.load(FIX / "recipe-design.json")
    det = r.steps()[0]
    assert {p.name: p.kind for p in det.outputs} == {
        "card": "file", "output_settings": "file", "record": "record"}


def test_untagged_port_in_tagged_crate_is_refused():
    d = _fix("recipe-mini.json")
    del _entity(d, "#port-stage1-stage1")["additionalProperty"]
    with pytest.raises(ValueError, match="#port-stage1-stage1"):
        recipe.Recipe(d)
