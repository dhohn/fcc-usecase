"""tools/compare.py: tracking performance of several designs, read from their run crates."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import records
from run_fixture import ROOT, build_run, renamed_detector

sys.path.insert(0, str(ROOT / "tools"))
import compare  # noqa: E402
import run_crate  # noqa: E402

RECIPE = ROOT / "recipe" / "ro-crate-metadata.json"
TOOL = ROOT / "tools" / "compare.py"
ZZ_GEN = "p8_ee_ZZ_mumu_ecm240"
ZZ_RECO = "p8_ee_ZZ_mumubb_ecm240"


def crate_of(tmp, **kw):
    run = build_run(tmp, **kw)
    run_crate.write_crate(run, RECIPE)
    return run


def short_run(tmp):
    """A run whose ZZ reco bundle is missing, so its crate has no ZZ reco record."""
    run = build_run(tmp, run_id="r-short")
    shutil.rmtree(run / ZZ_RECO)
    run_crate.write_crate(run, RECIPE)
    return run


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    t = tmp_path_factory.mktemp("compare")
    analysis = t / "analysis_changed"
    shutil.copytree(ROOT / "Analysis/ee/analysis", analysis)
    with open(analysis / "tracking_perf.py", "a") as f:
        f.write("\n# a changed tracking script\n")
    steer = t / "steer" / "delphes_reco.py"
    steer.parent.mkdir()
    steer.write_text((ROOT / "Sim/ee/reana/delphes_reco.py").read_text() + "\n# changed steering\n")
    copy = renamed_detector(t / "dets", "IDEA", "IDEA_copy")
    return {
        "idea": crate_of(t / "idea", run_id="r-idea", efficiency=0.9),
        "idea2": crate_of(t / "idea2", run_id="r-idea2", efficiency=0.8),
        "b05": crate_of(t / "b05", detector="IDEA_B05", run_id="r-b05", efficiency=0.7),
        "copy": crate_of(t / "copy", detector="IDEA_copy", det_dir=copy, run_id="r-copy",
                         efficiency=0.85),
        "gen": crate_of(t / "gen", detector="IDEA_B05", run_id="r-gen", gen_ecm=241),
        "script": crate_of(t / "script", run_id="r-script", analysis=analysis),
        "steer": crate_of(t / "steerrun", run_id="r-steer", steering=steer),
        "release": crate_of(t / "release", run_id="r-release", release="2026-05-01"),
        "model": crate_of(t / "model", run_id="r-model", model_what="another model"),
        "short": short_run(t / "short"),
    }


def load(runs, *names):
    return [run_crate.load(runs[n]) for n in names]


def summary_of(run):
    return json.loads((run / "tracking" / "summary.json").read_text())


def test_groups_by_detector_definition(runs):
    same = compare.groups(load(runs, "idea", "idea2", "b05"))
    assert [(g.label, len(g.crates)) for g in same] == [("IDEA", 2), ("IDEA_B05: B=0.5", 1)]
    renamed = compare.groups(load(runs, "idea", "copy"))
    assert len(renamed) == 1 and len(renamed[0].crates) == 2
    assert renamed[0].label == "IDEA = IDEA_copy"
    assert renamed[0].names == ["IDEA", "IDEA_copy"]


def test_like_for_like_warnings(runs):
    assert compare.like_for_like(load(runs, "idea", "idea2", "b05", "copy")) == []
    gen = compare.like_for_like(load(runs, "b05", "gen"))
    assert len(gen) == 1 and ZZ_GEN in gen[0] and "input record" in gen[0]
    script = compare.like_for_like(load(runs, "idea", "script"))
    assert len(script) == 1 and "tracking-perf" in script[0] and "tracking_perf.py" in script[0]
    assert "tracking_summary.py" not in script[0]
    steer = compare.like_for_like(load(runs, "idea", "steer"))
    assert len(steer) == 3 and all("step reco" in w and "delphes_reco.py" in w for w in steer)
    assert any(ZZ_RECO in w for w in steer)
    release = compare.like_for_like(load(runs, "idea", "release"))
    assert release and all("key4hep_release" in w for w in release)
    assert any("step tracking-perf" in w for w in release)
    model = compare.like_for_like(load(runs, "idea", "model"))
    assert len(model) == 1 and "input record m " in model[0]
    short = compare.like_for_like(load(runs, "idea", "short"))
    assert len(short) == 1 and ZZ_RECO in short[0] and "only in" in short[0] and "r-short" not in short[0].split("only in")[0]


@pytest.mark.parametrize("design, want", [
    ("IDEA_B05", "IDEA_B05: B=0.5"),
    ("IDEA_removedInnerVTXLayer", "IDEA_removedInnerVTXLayer: remove VTXLOW[0]"),
    ("IDEA_nTrackHits25", "IDEA_nTrackHits25: TrackSmearing.NMinHits=25"),
    ("IDEA_Gas3_TimeSmear100ps",
     "IDEA_Gas3_TimeSmear100ps: ClusterCounting.GasOption=3, edit card"),
    ("IDEA_allMuons", "IDEA_allMuons: edit card, edit output_settings"),
    ("IDEA", "IDEA"),
])
def test_label_short_form(design, want):
    doc = json.loads((ROOT / "Analysis/ee/detectors" / design / (design + "-ro-crate-metadata.json")).read_text())
    phys = records.physics(doc)
    assert compare.label({"name": design, "edits": phys.get("edits", [])}) == want


def run_compare(crates, out, *extra):
    return subprocess.run([sys.executable, str(TOOL), *[str(c) for c in crates], "--out", str(out),
                           *extra], capture_output=True, text=True)


@pytest.fixture(scope="module")
def out_dir(runs, tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    p = run_compare([runs["idea"], runs["idea2"], runs["b05"], runs["gen"]], out, "--no-plots")
    assert p.returncode == 0, p.stderr
    return out


def test_comparison_json_and_table(runs, out_dir):
    doc = json.loads((out_dir / "comparison.json").read_text())
    by_id = {r["run_id"]: r for r in doc["runs"]}
    assert sorted(by_id) == ["r-b05", "r-gen", "r-idea", "r-idea2"]
    idea = by_id["r-idea"]
    s = summary_of(runs["idea"])
    assert idea["detector"] == "fcc-tutorial:detector/IDEA"
    assert idea["detector_definition"].startswith("fcc-tutorial:def/IDEA-")
    assert idea["edits"] == "" and idea["label"] == "IDEA"
    assert idea["headline"] == s["headline"] and idea["per_sample"] == {
        k: v["headline"] for k, v in s["per_sample"].items()}
    assert by_id["r-b05"]["edits"] == "B=0.5" and by_id["r-b05"]["label"] == "IDEA_B05: B=0.5"
    assert by_id["r-idea2"]["headline"]["efficiency_barrel_pt_gt_1"] == 0.8
    assert [(g["label"], g["runs"]) for g in doc["groups"]] == [
        ("IDEA", ["r-idea", "r-idea2"]), ("IDEA_B05: B=0.5", ["r-b05", "r-gen"])]
    assert len(doc["warnings"]) == 1 and ZZ_GEN in doc["warnings"][0]
    table = (out_dir / "table.md").read_text()
    lines = [l for l in table.splitlines() if l.startswith("|")]
    assert len(lines) == 2 + 4
    row = [l for l in lines if "r-idea2" in l][0]
    assert "IDEA" in row and "0.8" in row and ("%.4g" % s["headline"]["d0_resolution_um"]["1-2"]) in row
    assert "not like for like" in table and ZZ_GEN in table


def test_comparison_record_chains_runs(runs, out_dir):
    doc = json.loads((out_dir / "record.json").read_text())
    ds = records.dataset(doc)
    want = sorted(r.products("tracking-perf")[0]["identifier"]
                  for r in load(runs, "idea", "idea2", "b05", "gen"))
    assert sorted(records.based_on(doc)) == want and len(want) == 4
    assert ds["identifier"].startswith("fcc-tutorial:comparison/")
    names = sorted(f.name for f in records.files(doc))
    assert names == ["comparison.json", "table.md"]
    dets = records.physics(doc)["detectors"]
    assert sorted(d["name"] for d in dets) == ["IDEA", "IDEA_B05"]  # one entry per distinct detector
    idea = [d for d in dets if d["name"] == "IDEA"][0]
    assert idea["identifier"] == "fcc-tutorial:detector/IDEA"
    assert idea["definitionId"].startswith("fcc-tutorial:def/IDEA-")


def test_plots_written(runs, tmp_path):
    pytest.importorskip("matplotlib", reason="matplotlib is not installed")
    p = run_compare([runs["idea"], runs["idea2"], runs["b05"]], tmp_path)
    assert p.returncode == 0, p.stderr
    for f in ("efficiency_pt.pdf", "d0_resolution_pt.pdf", "z0_resolution_pt.pdf"):
        assert (tmp_path / f).stat().st_size > 0
    names = sorted(f.name for f in records.files(json.loads((tmp_path / "record.json").read_text())))
    assert "efficiency_pt.pdf" in names


def test_efficiency_curve_pools_central_bins(runs):
    s = summary_of(runs["idea"])
    x, y = compare.efficiency_curve([s])
    assert x[0] == 0.75 and x[-1] == 75.0 and len(x) == len(y) == 7
    assert y == [0.9] * 7


def test_resolution_curve_is_one_cos_bin_of_one_run(runs):
    s = summary_of(runs["idea"])
    assert compare.COS_BINS == [(0.0, 0.5), (0.5, 0.7)]
    for cos_bin in compare.COS_BINS:
        x, y = compare.resolution_curve(s, "d0_resolution_um", cos_bin)
        rows = [r for r in s["bins"] if tuple(r["abs_cos_theta"]) == cos_bin]
        assert x[-1] == 75.0 and y == [r["d0_resolution_um"] for r in rows]


def test_tampered_summary_fails(tmp_path):
    run = crate_of(tmp_path / "t")
    crate = run_crate.load(run)
    (run / "tracking" / "summary.json").write_text('{"tampered": true}')
    with pytest.raises(compare.CompareError, match="sha256"):
        compare.summary(crate)


def test_failed_tracking_step_is_named(tmp_path):
    run = build_run(tmp_path / "f")
    shutil.rmtree(run / "tracking")
    run_crate.write_crate(run, RECIPE)
    with pytest.raises(compare.CompareError, match="step failed"):
        compare.summary(run_crate.load(run))
