import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

import records
import stage_in

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "Analysis" / "ee" / "reana" / "make_detector.py"
DET = ROOT / "Analysis" / "ee" / "detectors"
SOL = ROOT / "Sim" / "ee" / "solutions"
BASE_SETTINGS = ROOT / "Sim" / "ee" / "edm4hep_IDEA.tcl"
VARIANTS = ["B05", "nTrackHits25", "Gas3_TimeSmear100ps", "removedInnerVTXLayer", "allMuons"]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_make_detector_roundtrip(tmp_path):
    card = tmp_path / "c.tcl"
    card.write_text("card\n")
    settings = tmp_path / "s.tcl"
    settings.write_text("settings\n")
    dest = tmp_path / "det" / "X"
    subprocess.run([sys.executable, str(SCRIPT), "--name", "X", "--card", str(card),
                    "--output-settings", str(settings), "--description", "d", str(dest)], check=True)
    ref = dest / "X-ro-crate-metadata.json"
    doc = json.loads(ref.read_text())
    assert records.physics(doc) == {"detector": "X"}
    assert doc["@graph"][1]["identifier"] == "fcc-tutorial:detector/X"
    content = json.loads(records.definition(doc)["text"])
    assert content == {"level": "detector",
                       "files": {"delphes_card.tcl": sha(card), "output_settings.tcl": sha(settings)}}
    out = tmp_path / "staged"
    stage_in.stage_record(str(ref), tmp_path, out)
    assert (out / "delphes_card.tcl").read_text() == "card\n"
    assert (out / "output_settings.tcl").read_text() == "settings\n"


def test_default_detector_matches_current_idea_files():
    d = DET / "IDEA"
    assert sha(d / "delphes_card.tcl") == sha(SOL / "delphes_card_IDEA.tcl")
    assert sha(d / "output_settings.tcl") == sha(BASE_SETTINGS)


@pytest.mark.parametrize("v", VARIANTS)
def test_variants_differ_only_where_expected(v):
    d = DET / ("IDEA_" + v)
    assert sha(d / "delphes_card.tcl") == sha(SOL / ("delphes_card_IDEA_%s.tcl" % v))
    expected = SOL / "edm4hep_IDEA_allMuons.tcl" if v == "allMuons" else BASE_SETTINGS
    assert sha(d / "output_settings.tcl") == sha(expected)


@pytest.mark.parametrize("name", ["IDEA"] + ["IDEA_" + v for v in VARIANTS])
def test_records_load(name):
    doc = records.load_record(str(DET / name / (name + "-ro-crate-metadata.json")), ROOT)
    phys = records.physics(doc)
    if name == "IDEA":
        assert phys == {"detector": name}
    else:  # variants are built by design mode: they name their baseline and edits
        assert phys["detector"] == name and phys["baseline"] == "fcc-tutorial:detector/IDEA"
        assert phys["edits"] == json.loads((ROOT / "Analysis/ee/designs" / (name + ".json")).read_text())["edits"]


DESIGNS = ROOT / "Analysis" / "ee" / "designs"


def design(tmp_path, edits, **extra):
    d = {"name": "X_design", "baseline": str(DET / "IDEA"), "description": "d", "edits": edits}
    d.update(extra)
    p = tmp_path / "x.json"
    p.write_text(json.dumps(d))
    return p, d


def run_design(design_file, dest, *extra, check=True):
    return subprocess.run([sys.executable, str(SCRIPT), "--design", str(design_file), *extra, str(dest)],
                          cwd=str(ROOT), capture_output=True, text=True, check=check)


def def_id(dest, name):
    doc = records.load_record(str(dest / (name + "-ro-crate-metadata.json")), ROOT)
    return records.definition(doc)["identifier"]


def test_no_edits_reproduces_idea(tmp_path):
    p, _ = design(tmp_path, [], name="IDEA")
    dest = tmp_path / "out"
    run_design(p, dest)
    for f in ("delphes_card.tcl", "output_settings.tcl"):
        assert (dest / f).read_bytes() == (DET / "IDEA" / f).read_bytes()
    assert def_id(dest, "IDEA") == def_id(DET / "IDEA", "IDEA")


@pytest.mark.parametrize("v", VARIANTS)
def test_variant_designs_reproduce_committed(v, tmp_path):
    name = "IDEA_" + v
    dest = tmp_path / name
    run_design(DESIGNS / (name + ".json"), dest)
    for f in ("delphes_card.tcl", "output_settings.tcl", name + "-ro-crate-metadata.json"):
        assert (dest / f).read_bytes() == (DET / name / f).read_bytes()
    assert def_id(dest, name) == def_id(DET / name, name)


def test_edit_error_exits_nonzero_and_writes_nothing(tmp_path):
    p, _ = design(tmp_path, [{"geometry": {"label": "NOPE", "index": 0}, "remove": True}])
    dest = tmp_path / "out"
    r = run_design(p, dest, check=False)
    assert r.returncode != 0 and "edit 0" in r.stderr
    assert not dest.exists()


def test_record_carries_edits(tmp_path):
    edits = [{"set": {"module": None, "name": "B", "value": "1.0"}}]
    p, d = design(tmp_path, edits)
    dest = tmp_path / "out"
    run_design(p, dest)
    phys = records.physics(records.load_record(str(dest / "X_design-ro-crate-metadata.json"), ROOT))
    assert phys["baseline"] == "fcc-tutorial:detector/IDEA"
    assert phys["edits"] == edits and "approximates" not in phys
    p, d = design(tmp_path, edits, approximates="something")
    dest2 = tmp_path / "out2"
    run_design(p, dest2)
    phys = records.physics(records.load_record(str(dest2 / "X_design-ro-crate-metadata.json"), ROOT))
    assert phys["approximates"] == "something"


def test_existing_dest_refused_without_force(tmp_path):
    p, _ = design(tmp_path, [])
    dest = tmp_path / "out"
    run_design(p, dest)
    r = run_design(p, dest, check=False)
    assert r.returncode != 0 and "--force" in r.stderr
    run_design(p, dest, "--force")


def test_settings_only_edit_changes_definition(tmp_path):
    p, _ = design(tmp_path, [])
    a = tmp_path / "a"
    run_design(p, a)
    p2, _ = design(tmp_path, [{"replace": {"file": "output_settings", "old": "add MuonCollections                  Muon ",
                                           "new": "add MuonCollections                  Muon X", "count": 1}}])
    b = tmp_path / "b"
    run_design(p2, b)
    assert def_id(a, "X_design") != def_id(b, "X_design")


def test_design_mode_is_deterministic(tmp_path):
    p = DESIGNS / "IDEA_Gas3_TimeSmear100ps.json"
    a, b = tmp_path / "a", tmp_path / "b"
    run_design(p, a)
    run_design(p, b)
    for f in sorted(x.name for x in a.iterdir()):
        assert (a / f).read_bytes() == (b / f).read_bytes()
    assert sorted(x.name for x in a.iterdir()) == sorted(x.name for x in b.iterdir())


def test_relative_baseline_resolved_from_repo_root_not_cwd(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    dest = tmp_path / "out"
    r = subprocess.run([sys.executable, str(SCRIPT), "--design", str(DESIGNS / "IDEA_B05.json"), str(dest)],
                       cwd=str(other), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (dest / "delphes_card.tcl").read_bytes() == (DET / "IDEA_B05" / "delphes_card.tcl").read_bytes()


def test_missing_baseline_and_bad_json_fail_cleanly(tmp_path):
    p, _ = design(tmp_path, [], baseline=str(tmp_path / "nope"))
    r = run_design(p, tmp_path / "o1", check=False)
    assert r.returncode != 0 and "baseline" in r.stderr and "Traceback" not in r.stderr
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    r = run_design(bad, tmp_path / "o2", check=False)
    assert r.returncode != 0 and "Traceback" not in r.stderr


def test_cancelling_edits_equal_to_baseline_fail(tmp_path):
    B = "set B 2.0"
    p, _ = design(tmp_path, [{"replace": {"file": "card", "old": B, "new": "set B 1.5", "count": 1}},
                             {"replace": {"file": "card", "old": "set B 1.5", "new": B, "count": 1}}])
    dest = tmp_path / "out"
    r = run_design(p, dest, check=False)
    assert r.returncode == 1 and "identical to the baseline" in r.stderr
    assert not dest.exists()


def test_empty_edits_stay_allowed(tmp_path):
    p, _ = design(tmp_path, [])
    run_design(p, tmp_path / "out")


def test_noop_edit_fails_via_cli(tmp_path):
    p, _ = design(tmp_path, [{"set": {"module": None, "name": "B", "value": "2.0"}}])
    r = run_design(p, tmp_path / "out", check=False)
    assert r.returncode == 1 and "edit 0" in r.stderr and "changes nothing" in r.stderr


@pytest.mark.parametrize("name", ["a.b", "../x", "", "-x", 5, None])
def test_bad_name_fails_cleanly(tmp_path, name):
    p, _ = design(tmp_path, [], name=name)
    r = run_design(p, tmp_path / "out", check=False)
    assert r.returncode != 0 and "name" in r.stderr and "Traceback" not in r.stderr


def test_dest_not_named_after_design_warns(tmp_path):
    p, _ = design(tmp_path, [])
    r = run_design(p, tmp_path / "out")
    assert "warning" in r.stderr and "X_design" in r.stderr
    r = run_design(p, tmp_path / "X_design")
    assert "warning" not in r.stderr


@pytest.mark.parametrize("baseline", [5, None, ["a"]])
def test_non_string_baseline_fails_cleanly(tmp_path, baseline):
    p, _ = design(tmp_path, [], baseline=baseline)
    r = run_design(p, tmp_path / "out", check=False)
    assert r.returncode != 0 and "baseline" in r.stderr and "Traceback" not in r.stderr


def test_force_removes_stale_files(tmp_path):
    p, _ = design(tmp_path, [])
    dest = tmp_path / "X_design"
    run_design(p, dest)
    (dest / "junk").mkdir()
    (dest / "junk" / "f").write_text("x")
    (dest / "notes.txt").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    (dest / "link").symlink_to(outside)
    r = run_design(p, dest, "--force")
    assert "notes.txt" in r.stdout and "junk" in r.stdout and "link" in r.stdout
    assert sorted(x.name for x in dest.iterdir()) == [
        "X_design-ro-crate-metadata.json", "delphes_card.tcl", "output_settings.tcl"]
    assert (outside / "keep").read_text() == "x"  # the symlink was unlinked, not followed


def test_force_replaces_an_older_detector_record(tmp_path):
    p, _ = design(tmp_path, [])
    dest = tmp_path / "X_design"
    run_design(p, dest)
    (dest / "X_design-ro-crate-metadata.json").rename(dest / "OLD-ro-crate-metadata.json")
    r = run_design(p, dest, "--force")
    assert "OLD-ro-crate-metadata.json" in r.stdout
    assert (dest / "X_design-ro-crate-metadata.json").exists()
    assert not (dest / "OLD-ro-crate-metadata.json").exists()


def _refused(tmp_path, dest, cwd=None):
    p, _ = design(tmp_path, [])
    before = sorted(str(x.relative_to(dest)) for x in dest.rglob("*"))
    r = subprocess.run([sys.executable, str(SCRIPT), "--design", str(p), "--force", str(dest)],
                       cwd=str(cwd or ROOT), capture_output=True, text=True)
    assert r.returncode == 1 and "nothing was changed" in r.stderr, r.stderr
    assert sorted(str(x.relative_to(dest)) for x in dest.rglob("*")) == before
    return r


def _unrelated(d):
    d.mkdir(exist_ok=True)
    (d / "precious.txt").write_text("x")
    (d / "sub").mkdir()
    (d / "sub" / "f").write_text("y")


def test_force_refuses_current_directory(tmp_path):
    work = tmp_path / "work"
    _unrelated(work)
    p, _ = design(tmp_path, [])
    r = subprocess.run([sys.executable, str(SCRIPT), "--design", str(p), "--force", "."],
                       cwd=str(work), capture_output=True, text=True)
    assert r.returncode == 1 and "nothing was changed" in r.stderr
    assert (work / "precious.txt").exists() and (work / "sub" / "f").exists()
    assert not (work / "delphes_card.tcl").exists()


def test_force_refuses_non_detector_directory(tmp_path):
    d = tmp_path / "other"
    _unrelated(d)
    _refused(tmp_path, d)


def test_force_refuses_two_records(tmp_path):
    p, _ = design(tmp_path, [])
    dest = tmp_path / "X_design"
    run_design(p, dest)
    (dest / "OLD-ro-crate-metadata.json").write_text((dest / "X_design-ro-crate-metadata.json").read_text())
    _refused(tmp_path, dest)


def test_force_refuses_non_detector_record(tmp_path):
    d = tmp_path / "gen"
    _unrelated(d)
    rec_ = DET / "IDEA" / "IDEA-ro-crate-metadata.json"
    doc = json.loads(rec_.read_text())
    for e in doc["@graph"]:
        if str(e.get("identifier", "")).startswith("fcc-tutorial:detector/"):
            e["identifier"] = "fcc-tutorial:gen/IDEA"
    (d / "IDEA-ro-crate-metadata.json").write_text(json.dumps(doc))
    _refused(tmp_path, d)
    (d / "IDEA-ro-crate-metadata.json").write_text("{not json")
    _refused(tmp_path, d)


def test_force_refuses_symlinked_dest(tmp_path):
    real = tmp_path / "real"
    p, _ = design(tmp_path, [])
    run_design(p, real)
    link = tmp_path / "link"
    link.symlink_to(real)
    r = subprocess.run([sys.executable, str(SCRIPT), "--design", str(p), "--force", str(link)],
                       cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 1 and "symlink" in r.stderr


def test_force_into_empty_directory_ok(tmp_path):
    p, _ = design(tmp_path, [])
    dest = tmp_path / "X_design"
    dest.mkdir()
    run_design(p, dest, "--force")
    assert (dest / "delphes_card.tcl").exists()
