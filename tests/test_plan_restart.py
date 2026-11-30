"""tools/plan_restart.py: which steps re-run, which products are reused when an input changes."""
import json
import subprocess
import sys

import pytest

from run_fixture import FROM_RECORDS, ROOT, build_run

sys.path.insert(0, str(ROOT / "tools"))
import plan_restart  # noqa: E402
import run_crate  # noqa: E402
sys.path.insert(0, str(ROOT / "Analysis/ee/reana"))
import recipe as recipe_mod  # noqa: E402

RECIPE = ROOT / "recipe" / "ro-crate-metadata.json"
TOOL = ROOT / "tools" / "plan_restart.py"
DETECTOR_RERUN = ["stage-in-detector", "reco", "stage1", "cut-variable-shapes", "stage2",
                  "plots", "tracking-perf"]
GEN = ["fcc-tutorial:gen/%s" % s for s in
       ("p8_ee_WW_mumu_ecm240", "p8_ee_ZZ_mumu_ecm240", "wzp8_ee_mumuH_Hbb_ecm240")]


@pytest.fixture(scope="module")
def crate(tmp_path_factory):
    run = build_run(tmp_path_factory.mktemp("plan"), run_id="r1")
    run_crate.write_crate(run, RECIPE)
    return run_crate.load(run)


@pytest.fixture(scope="module")
def recipe():
    return recipe_mod.load(RECIPE)


def test_detector_change(recipe, crate):
    new = ROOT / "Analysis/ee/detectors/IDEA_B05"
    out = plan_restart.plan(recipe, crate, {"stage-in-detector:detector": str(new)})
    assert out["rerun"] == DETECTOR_RERUN
    assert out["changed"] == {"#port-stage-in-detector-detector": "fcc-tutorial:detector/IDEA_B05"}
    assert sorted(out["reuse"]["#port-stage-in-gen-gen_sample"]) == GEN
    assert out["reuse"]["#port-stage-in-model-model"] == ["fcc-tutorial:m"]
    assert sorted(out["stage_in"]["#port-reco-gen_sample"]) == GEN
    assert out["stage_in"]["#port-stage1-model"] == ["fcc-tutorial:m"]


def test_tracking_script_change(recipe, crate):
    out = plan_restart.plan(recipe, crate, {"tracking-perf:tool_cwl": "other/tracking-perf.cwl"})
    assert out["rerun"] == ["tracking-perf"]
    assert out["changed"] == {"#port-tracking-perf-tool_cwl": "other/tracking-perf.cwl"}
    reco = sorted(r["identifier"] for r in crate.products("reco"))
    assert sorted(out["reuse"]["#port-reco-reco_sample"]) == reco
    assert sorted(out["stage_in"]["#port-tracking-perf-reco_samples"]) == reco


def test_unknown_port_fails(recipe, crate):
    with pytest.raises(ValueError) as e:
        plan_restart.plan(recipe, crate, {"reco:typo": "x"})
    msg = str(e.value)
    assert "reco:typo" in msg
    assert "stage-in-detector:detector" in msg and "tracking-perf:tool_cwl" in msg
    # a port of a step the run does not hold (the generator of gentoana.cwl) is not available
    with pytest.raises(ValueError):
        plan_restart.plan(recipe, crate, {"#port-nonexistent": "x"})


def test_plan_matches_design_entry(recipe, crate):
    out = plan_restart.plan(recipe, crate, {"stage-in-detector:detector": "IDEA_B05"})
    staged = {recipe.step_of(p) for p in out["reuse"]}
    assert staged == {"stage-in-gen", "stage-in-model"}
    assert set(out["rerun"]) | staged == run_crate.entry_steps(recipe, FROM_RECORDS, ROOT)


def test_cli(crate):
    r = subprocess.run([sys.executable, str(TOOL), str(crate.path), "--recipe", str(RECIPE),
                        "--change", "tracking-perf:tool_cwl=x.cwl", "--json"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["rerun"] == ["tracking-perf"]
    r = subprocess.run([sys.executable, str(TOOL), str(crate.path), "--recipe", str(RECIPE),
                        "--change", "reco:typo=x"], capture_output=True, text=True)
    assert r.returncode == 2 and "available" in r.stderr


def test_failed_source_step_reruns(tmp_path):
    import shutil
    run = build_run(tmp_path, run_id="r2")
    shutil.rmtree(run / "stage1")  # stage1 failed: no record to reuse for stage2
    run_crate.write_crate(run, RECIPE)
    crate = run_crate.load(run)
    out = plan_restart.plan(recipe_mod.load(RECIPE), crate, {"stage2:tool_cwl": "other.cwl"})
    assert out["rerun"] == ["stage1", "cut-variable-shapes", "stage2", "plots"]
    assert any("stage1" in n for n in out["notes"])
    assert "#port-stage1-stage1" not in out["reuse"]


def test_pathlike_ref_that_is_no_record_warns(capsys):
    assert plan_restart._identifier("no/such/record.json") == "no/such/record.json"
    assert "no/such/record.json" in capsys.readouterr().err
    plan_restart._identifier("plainword")
    assert capsys.readouterr().err == ""


def test_chained_failed_steps_all_rerun(tmp_path):
    import shutil
    run = build_run(tmp_path, run_id="r3")
    shutil.rmtree(run / "stage1")
    shutil.rmtree(run / "stage2")
    run_crate.write_crate(run, RECIPE)
    out = plan_restart.plan(recipe_mod.load(RECIPE), run_crate.load(run), {"plots:tool_cwl": "o.cwl"})
    assert out["rerun"] == ["stage1", "cut-variable-shapes", "stage2", "plots"]
    assert sum("stage1" in n for n in out["notes"]) == 1 and any("stage2" in n for n in out["notes"])
