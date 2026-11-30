"""The recipe crate is generated from the CWL (tools/make_recipe.py), never edited by hand."""
import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import recipe

ROOT = Path(__file__).resolve().parent.parent
CRATE = ROOT / "recipe" / "ro-crate-metadata.json"
MAKE = ROOT / "tools" / "make_recipe.py"
CWL = ROOT / "workflows" / "cwl"
MAIN = "workflows/cwl/gentoana.cwl"
WORKFLOWS = [MAIN, "workflows/cwl/design-from-records.cwl"]

sys.path.insert(0, str(ROOT / "tools"))
import make_recipe  # noqa: E402


@pytest.fixture(scope="module")
def uvx():
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run cwltool --pack")


def generate(base, out, main=MAIN):
    """Run the generator on the workflows under `base` (the repository root or a copy)."""
    cmd = [sys.executable, str(MAKE), "--main", main, "--out", str(out)]
    for w in WORKFLOWS:
        cmd += ["--cwl", str(Path(base) / w)]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)


def entities(path):
    return {e["@id"]: e for e in json.loads(Path(path).read_text())["@graph"]}


def test_recipe_is_generated(uvx, tmp_path):
    """Review focus 4: regenerating from the CWL gives the committed crate, byte for byte."""
    out = tmp_path / "ro-crate-metadata.json"
    r = generate(ROOT, out)
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == CRATE.read_bytes(), \
        "recipe/ro-crate-metadata.json is stale: regenerate it with tools/make_recipe.py"


def test_recipe_changes_with_cwl(uvx, tmp_path):
    """One extra output port in the CWL changes the crate by exactly that port."""
    shutil.copytree(CWL, tmp_path / "workflows" / "cwl")
    tool = tmp_path / "workflows" / "cwl" / "tools" / "stage1.cwl"
    text = tool.read_text()
    assert text.rstrip().endswith("glob: stage1")  # the last output of the tool
    tool.write_text(text.rstrip() + "\n  extra:\n    type: File\n    outputBinding:\n"
                    "      glob: extra.txt\n")
    design = tmp_path / "workflows" / "cwl" / "design.cwl"
    d = design.read_text()
    assert d.count("    out: [stage1]\n") == 1
    design.write_text(d.replace("    out: [stage1]\n", "    out: [stage1, extra]\n"))
    out = tmp_path / "changed.json"
    r = generate(tmp_path, out)
    assert r.returncode == 0, r.stderr
    old, new = entities(CRATE), entities(out)
    assert set(new) - set(old) == {"#port-stage1-extra"}
    assert set(old) - set(new) == set()
    assert {i for i in old if old[i] != new[i]} == {"#step-stage1"}
    assert new["#step-stage1"]["output"] == old["#step-stage1"]["output"] + [
        {"@id": "#port-stage1-extra"}]
    assert new["#port-stage1-extra"]["additionalProperty"] == [{"@id": "#bundleKind-file"}]
    # nothing else moved: the old step entity with the port removed is the new one
    step = copy.deepcopy(new["#step-stage1"])
    step["output"] = old["#step-stage1"]["output"]
    assert step == old["#step-stage1"]


def test_recipe_loads_in_workflow_order():
    r = recipe.load(CRATE)
    assert r.downstream(["reco"]) == ["reco", "stage1", "cut-variable-shapes", "stage2", "plots", "tracking-perf"]
    assert [s.name for s in r.steps()][:2] == ["gen-whizard", "gen-pythia"]


def test_directory_kind_for_unproduced_directory_inputs():
    steps = {s.name: s for s in recipe.load(CRATE).steps()}
    kinds = {p.name: p.kind for p in steps["stage1"].inputs}
    assert kinds["tools"] == "directory" and kinds["analysis"] == "directory"
    assert kinds["model"] == "product" and kinds["reco_samples"] == "sample"
    assert {p.name: p.kind for p in steps["stage-in-detector"].inputs}["detector"] == "directory"


def test_make_recipe_pins_cwltool():
    assert "cwltool==" in " ".join(make_recipe.PACK)


def test_output_is_byte_stable_and_ordered():
    text = CRATE.read_text()
    doc = json.loads(text)
    assert text == json.dumps(doc, indent=2, sort_keys=True) + "\n"
    steps = [e for e in doc["@graph"] if e.get("@type") == "HowToStep"]
    assert [s["position"] for s in steps] == list(range(1, len(steps) + 1))


def test_producing_tools_match_the_crate():
    """Every stage_out call of a tool names a step and an output port of the crate, with
    the kind the port has there."""
    r = recipe.load(CRATE)
    steps = {s.name: s for s in r.steps()}
    calls = 0
    for tool in sorted((CWL / "tools").glob("*.cwl")):
        for call in re.findall(r"stage_out\.py\"? [^\n]*--step[^\n]*", tool.read_text()):
            step = re.search(r"--step (\S+)", call).group(1)
            port = re.search(r"--port (\S+)", call).group(1)
            kind = re.search(r"--kind (\S+)", call).group(1)
            assert step in steps, tool.name
            ports = {p.name: p for p in steps[step].outputs}
            assert port in ports, (tool.name, step, port)
            assert ports[port].kind == kind, (tool.name, step, port)
            assert steps[step].files[0].endswith("tools/" + tool.name), tool.name
            calls += 1
    assert calls == 7


def test_every_step_of_every_workflow_is_in_the_crate():
    steps = {e["name"] for e in entities(CRATE).values() if e.get("@type") == "HowToStep"}
    assert steps == {"gen-whizard", "gen-pythia", "stage-in-detector", "stage-in-gen", "reco",
                     "stage-in-model", "stage1", "cut-variable-shapes", "stage2", "plots",
                     "tracking-perf"}


# --- the generator on packed workflows (packed once) ---------------------------------

@pytest.fixture(scope="module")
def packed(uvx):
    return {w: make_recipe.pack(str(ROOT / w)) for w in WORKFLOWS}


def test_same_step_in_two_workflows_is_one_step(packed):
    doc = json.loads(make_recipe.generate(list(packed.values())))
    names = [e["name"] for e in doc["@graph"] if e.get("@type") == "HowToStep"]
    assert names.count("stage-in-gen") == 1


def test_clashing_step_id_fails(packed):
    other = copy.deepcopy(packed[WORKFLOWS[1]])
    tool = [g for g in other["$graph"] if g["id"] == "#stage-in-gen.cwl"][0]
    tool["outputs"][0]["type"] = "File"  # same step id, a different tool
    with pytest.raises(make_recipe.RecipeError, match="stage-in-gen"):
        make_recipe.generate([packed[MAIN], other])


def test_step_id_twice_in_one_workflow_run_fails(packed):
    doubled = copy.deepcopy(packed[MAIN])
    main = [g for g in doubled["$graph"] if g["id"] == "#main"][0]
    gen = [s for s in main["steps"] if s["id"] == "#main/generate"][0]
    twin = copy.deepcopy(gen)
    twin["id"] = "#main/generate2"
    twin["in"] = [dict(i, id=i["id"].replace("#main/generate/", "#main/generate2/"))
                  for i in gen["in"]]
    twin["out"] = [o.replace("#main/generate/", "#main/generate2/") for o in gen["out"]]
    main["steps"].append(twin)
    with pytest.raises(make_recipe.RecipeError, match="occurs twice"):
        make_recipe.generate([doubled])


def test_tracking_perf_step_is_downstream_of_reco_only():
    doc = entities(CRATE)
    assert "#step-tracking-perf" in doc
    r = recipe.load(CRATE)
    assert "tracking-perf" in r.downstream(["reco"])
    assert "tracking-perf" not in r.downstream(["stage1"])
