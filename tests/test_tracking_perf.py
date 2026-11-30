"""Tracking-performance maths (run locally) and the ROOT script (checked statically: ROOT and podio
are not available here)."""
import json
import math
import random
import re
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
ANALYSIS = ROOT_DIR / "Analysis" / "ee" / "analysis"
sys.path.insert(0, str(ANALYSIS))

import tracking_summary as ts  # noqa: E402

SCRIPT = (ANALYSIS / "tracking_perf.py").read_text() if (ANALYSIS / "tracking_perf.py").exists() else ""


def empty_binned():
    n_pt, n_cos = len(ts.PT_EDGES) - 1, len(ts.COS_EDGES) - 1
    grid = lambda: [[[] for _ in range(n_cos)] for _ in range(n_pt)]  # noqa: E731
    return {"num": [[0] * n_cos for _ in range(n_pt)], "den": [[0] * n_cos for _ in range(n_pt)],
            "d0": grid(), "z0": grid()}


def filled_binned(rng=None):
    rng = rng or random.Random(1)
    b = empty_binned()
    for i in range(len(ts.PT_EDGES) - 1):
        for j in range(len(ts.COS_EDGES) - 1):
            b["den"][i][j] = 100
            b["num"][i][j] = 90
            b["d0"][i][j] = [rng.gauss(0, 10) for _ in range(90)]
            b["z0"][i][j] = [rng.gauss(0, 20) for _ in range(90)]
    return b


def test_resolution_of_gaussian():
    rng = random.Random(7)
    assert ts.resolution([rng.gauss(0, 10) for _ in range(10000)]) == pytest.approx(10, abs=0.5)


def test_resolution_robust_to_tails():
    rng = random.Random(7)
    core = [rng.gauss(0, 10) for _ in range(10000)]
    tails = [1000.0 if i % 2 else -1000.0 for i in range(100)]
    assert abs(ts.resolution(core + tails) / ts.resolution(core) - 1) < 0.05


def test_empty_inputs_raise():
    with pytest.raises(ValueError):
        ts.resolution([])
    with pytest.raises(ValueError):
        ts.efficiency(5, 0)
    assert ts.efficiency(3, 4) == 0.75
    with pytest.raises(ValueError, match="sampleX"):
        ts.check_sample("sampleX", 0, 0)
    with pytest.raises(ValueError, match="sampleY"):
        ts.check_sample("sampleY", 10, 0)
    ts.check_sample("ok", 10, 3)


def test_headline_keys():
    h = ts.headline(filled_binned())
    assert set(h) == {"efficiency_barrel_pt_gt_1", "d0_resolution_um", "z0_resolution_um"}
    assert set(h["d0_resolution_um"]) == {"1-2", "5-10", "20-50"} == set(h["z0_resolution_um"])
    assert h["efficiency_barrel_pt_gt_1"] == pytest.approx(0.9)
    assert h["d0_resolution_um"]["5-10"] == pytest.approx(10, abs=2)
    assert h["z0_resolution_um"]["20-50"] == pytest.approx(20, abs=4)


def test_headline_fails_on_empty_bins():
    with pytest.raises(ValueError):
        ts.headline(empty_binned())


def test_write_summary_refuses_empty(tmp_path):
    out = tmp_path / "summary.json"
    with pytest.raises(ValueError):
        ts.write_summary(str(out), ["a"], empty_binned())
    with pytest.raises(ValueError):
        ts.write_summary(str(out), [], filled_binned())
    assert not out.exists()


def test_write_summary(tmp_path):
    out = tmp_path / "summary.json"
    ts.write_summary(str(out), ["a", "b"], filled_binned())
    data = json.loads(out.read_text())
    assert set(data) == {"samples", "headline", "bins", "per_sample", "diagnostics"}
    assert data["samples"] == ["a", "b"]
    assert len(data["bins"]) == (len(ts.PT_EDGES) - 1) * (len(ts.COS_EDGES) - 1)
    assert set(data["bins"][0]) >= {"pt", "abs_cos_theta", "num", "den", "efficiency",
                                    "d0_resolution_um", "z0_resolution_um"}


def test_truth_origin_is_zero():
    d0, z0 = ts.truth_d0_z0(0, 0, 0, 3.0, 4.0, 5.0, 1, 2.0)
    assert d0 == pytest.approx(0, abs=1e-9) and z0 == pytest.approx(0, abs=1e-9)
    d0, z0 = ts.truth_d0_z0(0, 0, 0, -0.6, 0.2, -1.0, -1, 2.0)
    assert d0 == pytest.approx(0, abs=1e-9) and z0 == pytest.approx(0, abs=1e-9)


def test_truth_displaced_high_pt_is_transverse_impact():
    # 1 mm above the origin, moving along +x at 100 GeV: origin lies to the right, d0 = +1 mm
    # (the straight-line limit (px*vy - py*vx)/pT), z unchanged.
    d0, z0 = ts.truth_d0_z0(0, 1.0, 2.0, 100.0, 0.0, 0.0, 1, 2.0)
    assert d0 == pytest.approx(1.0, abs=1e-3)
    assert z0 == pytest.approx(2.0, abs=1e-3)
    d0, _ = ts.truth_d0_z0(1.0, 0, 0, 0.0, 100.0, 0.0, -1, 2.0)
    assert d0 == pytest.approx(-1.0, abs=1e-3)


def test_truth_z0_moves_back_to_closest_approach():
    # vertex 1 mm along the flight path from the closest approach, tan(lambda) = 1
    d0, z0 = ts.truth_d0_z0(1.0, 0.0, 5.0, 100.0, 0.0, 100.0, 1, 2.0)
    assert z0 == pytest.approx(4.0, abs=1e-2)


@pytest.mark.parametrize("charge", [1, -1])
def test_truth_sign_flip_under_reflection(charge):
    # Reflecting y -> -y maps a charge-q track to a charge -q track and flips the sign of d0.
    args = (0.3, 0.8, 1.5, 1.2, 0.4, 0.7)
    d0, z0 = ts.truth_d0_z0(*args, charge, 2.0)
    d0r, z0r = ts.truth_d0_z0(args[0], -args[1], args[2], args[3], -args[4], args[5], -charge, 2.0)
    assert d0r == pytest.approx(-d0, abs=1e-9)
    assert z0r == pytest.approx(z0, abs=1e-9)


def test_truth_curvature_depends_on_charge():
    # Low pT, vertex 50 mm down the flight line and 10 mm off axis: R = 834 mm, and the track
    # curves towards (positive charge, d0 = 10 - 50^2/(2R)) or away from (negative, 10 + 50^2/(2R))
    # the origin in Bz = +2 T.
    pos = ts.truth_d0_z0(50.0, 10.0, 0, 0.5, 0.0, 0.0, 1, 2.0)[0]
    neg = ts.truth_d0_z0(50.0, 10.0, 0, 0.5, 0.0, 0.0, -1, 2.0)[0]
    assert pos == pytest.approx(8.5, abs=0.05)
    assert neg == pytest.approx(11.5, abs=0.05)


def test_truth_rejects_zero_field_and_pt():
    with pytest.raises(ValueError):
        ts.truth_d0_z0(0, 0, 0, 1, 1, 1, 1, 0.0)
    with pytest.raises(ValueError):
        ts.truth_d0_z0(0, 0, 0, 0, 0, 1, 1, 2.0)


def test_script_exists():
    assert SCRIPT


def test_script_uses_definitions():
    for needle in ("generatorStatus", "match_kinematic", "magFieldBz", "0.5", "0.98", "tracking_summary"):
        assert needle in SCRIPT, needle
    assert "tracking_summary.resolution" in SCRIPT or "tracking_summary.write_summary" in SCRIPT
    assert "check_sample" in SCRIPT


def test_script_env_names():
    assert set(re.findall(r"ANA_[A-Z0-9_]+", SCRIPT)) == {"ANA_SAMPLES_JSON", "ANA_INPUT_DIR", "ANA_OUTPUT_DIR"}


def test_script_is_valid_python():
    import ast
    ast.parse(SCRIPT)
    assert 'startswith("ROOT::VecOps::RVec")' not in SCRIPT and '"RVec" in' in SCRIPT


def test_script_counts_links_but_matches_kinematically():
    # k4SimDelphes in the pinned release writes an empty RecoMCLink (fixed upstream in
    # key4hep/k4SimDelphes#171): the links are counted for the record, not used.
    assert "_RecoMCLink_from.index" in SCRIPT and "reco_mc_links" in SCRIPT
    assert "tracking_summary.match_kinematic" in SCRIPT


def test_match_requires_same_charge_and_dr():
    gen = [(1.0, 0.0, 0.0, +1)]                      # px, py, pz, charge
    assert ts.match_kinematic(gen, [(1.0, 0.0, 0.0, -1)]) == {}
    assert ts.match_kinematic(gen, [(1.0, 0.0, 0.0, +1)]) == {0: 0}
    # a direction 0.02 rad away in phi is outside dR < 0.01
    assert ts.match_kinematic(gen, [(math.cos(0.02), math.sin(0.02), 0.0, +1)]) == {}
    assert ts.match_kinematic(gen, [(math.cos(0.005), math.sin(0.005), 0.0, +1)]) == {0: 0}


def test_match_is_one_to_one_closest_first():
    gen = [(1.0, 0.0, 0.0, +1), (math.cos(0.004), math.sin(0.004), 0.0, +1)]
    reco = [(math.cos(0.003), math.sin(0.003), 0.0, +1)]
    # the reco particle is closer to gen 1 (0.001) than to gen 0 (0.003): gen 1 gets it, gen 0 none
    assert ts.match_kinematic(gen, reco) == {1: 0}
    reco2 = reco + [(1.0, 0.0, 0.0, +1)]
    assert ts.match_kinematic(gen, reco2) == {0: 1, 1: 0}


def test_match_wraps_phi():
    gen = [(math.cos(math.pi - 0.002), math.sin(math.pi - 0.002), 0.0, -1)]
    reco = [(math.cos(-math.pi + 0.002), math.sin(-math.pi + 0.002), 0.0, -1)]
    assert ts.match_kinematic(gen, reco) == {0: 0}


def test_match_uses_eta_not_cos_theta():
    gen = [(1.0, 0.0, 1.0, +1)]
    eta = math.asinh(1.0)
    pz = math.sinh(eta + 0.02)
    assert ts.match_kinematic(gen, [(1.0, 0.0, pz, +1)]) == {}
    assert ts.match_kinematic(gen, [(1.0, 0.0, math.sinh(eta + 0.005), +1)]) == {0: 0}


def test_track_diagnostics():
    truth = [-1.0, -0.5, 0.2, 0.7, 1.5]
    d = ts.track_diagnostics(truth, truth, [0.0, 1.0, -1.0, 2.0, 0.0], [5.0, 5.0, 5.0, 1.0, 9.0])
    assert d["d0_truth_correlation"] == pytest.approx(1.0)
    assert d["d0_residual_median_um"] == 0.0 and d["z0_residual_median_um"] == 5.0
    d = ts.track_diagnostics([-t for t in truth], truth, [0.0] * 5, [0.0] * 5)
    assert d["d0_truth_correlation"] == pytest.approx(-1.0)
    assert ts.track_diagnostics([0.0, 0.0], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0])["d0_truth_correlation"] is None
    with pytest.raises(ValueError):
        ts.track_diagnostics([], [], [], [])


def test_d0_sign_check_on_displaced_tracks():
    # displaced tracks (|truth d0| > 0.1 mm), measured with 0.01 mm smearing: the residual width with the
    # sign as is must be far smaller than with the sign flipped
    truth = [0.2, -0.3, 0.5, -0.8, 1.2, 0.15, -0.25]
    track = [t + e for t, e in zip(truth, [0.01, -0.01, 0.005, 0.0, -0.005, 0.01, -0.01])]
    d = ts.track_diagnostics(track, truth, [(a - b) * 1000 for a, b in zip(track, truth)], [0.0] * 7)
    assert d["n_displaced"] == 7
    assert d["d0_displaced_resolution_um"] < 20 < d["d0_displaced_flipped_resolution_um"]
    d = ts.track_diagnostics([-t for t in track], truth, [0.0] * 7, [0.0] * 7)
    assert d["d0_displaced_resolution_um"] > d["d0_displaced_flipped_resolution_um"]
    # no displaced tracks: the check is not possible
    d = ts.track_diagnostics([0.0, 0.01], [0.0, 0.0], [0.0, 10.0], [0.0, 0.0])
    assert d["n_displaced"] == 0 and d["d0_displaced_resolution_um"] is None


def test_write_summary_keeps_diagnostics(tmp_path):
    out = tmp_path / "summary.json"
    ts.write_summary(str(out), ["a"], filled_binned(), {"a": {"d0_truth_correlation": 1.0}})
    assert json.loads(out.read_text())["diagnostics"] == {"a": {"d0_truth_correlation": 1.0}}


def test_overflow_pt_bin_is_in_headline_and_labelled():
    assert ts.pt_bin_label(len(ts.PT_EDGES) - 2) == "50-inf"
    b = empty_binned()
    for j in range(len(ts.COS_EDGES) - 1):
        b["den"][-1][j], b["num"][-1][j] = 10, 5
    for j in range(2):
        b["den"][1][j], b["num"][1][j] = 10, 10
    for i in (1, 3, 5):
        for j in range(2):
            b["d0"][i][j] = b["z0"][i][j] = [1.0, 2.0]
    assert ts.headline(b)["efficiency_barrel_pt_gt_1"] == pytest.approx(30 / 40)
    assert "overflow" in SCRIPT and "50-inf" in SCRIPT


def test_write_summary_per_sample(tmp_path):
    rng = random.Random(5)
    a, b = filled_binned(rng), filled_binned(rng)
    for j in range(len(ts.COS_EDGES) - 1):  # make sample b less efficient
        for i in range(len(ts.PT_EDGES) - 1):
            b["num"][i][j] = 50
    pooled = {k: [[(a[k][i][j] + b[k][i][j]) for j in range(len(a[k][i]))] for i in range(len(a[k]))]
              for k in ("num", "den", "d0", "z0")}
    out = tmp_path / "summary.json"
    ts.write_summary(str(out), ["a", "b"], pooled, None, {"a": a, "b": b})
    data = json.loads(out.read_text())
    assert set(data) == {"samples", "headline", "bins", "per_sample", "diagnostics"}
    assert set(data["per_sample"]) == {"a", "b"}
    for name in ("a", "b"):
        assert set(data["per_sample"][name]) == {"headline", "bins"}
        assert len(data["per_sample"][name]["bins"]) == len(data["bins"])
    assert data["per_sample"]["a"]["headline"]["efficiency_barrel_pt_gt_1"] == pytest.approx(0.9)
    assert data["per_sample"]["b"]["headline"]["efficiency_barrel_pt_gt_1"] == pytest.approx(0.5)
    assert data["headline"]["efficiency_barrel_pt_gt_1"] == pytest.approx(0.7)


def test_write_summary_per_sample_must_match_samples_and_be_nonempty(tmp_path):
    out = tmp_path / "summary.json"
    with pytest.raises(ValueError, match="per-sample"):
        ts.write_summary(str(out), ["a", "b"], filled_binned(), None, {"a": filled_binned()})
    with pytest.raises(ValueError, match="sample b"):
        ts.write_summary(str(out), ["a", "b"], filled_binned(), None,
                         {"a": filled_binned(), "b": empty_binned()})
    assert not out.exists()


def test_script_passes_per_sample_bins():
    assert "per_sample_binned" in SCRIPT


def test_perigee_momentum_turns_with_the_field():
    # a particle produced 100 mm out along +y, moving radially outward (+y): traced back to its
    # closest approach to the beam line its direction differs by about L/R, R = pT / (0.3 B)
    px, py, pz, q, bz = 0.0, 7.5, 1.0, +1, 2.0
    mx, my, mz = ts.perigee_momentum(0.0, 100.0, px, py, pz, q, bz)
    assert math.hypot(mx, my) == pytest.approx(7.5) and mz == pz
    turn = abs((math.atan2(my, mx) - math.atan2(py, px) + math.pi) % (2 * math.pi) - math.pi)
    radius = 7.5 / (ts.C_LIGHT * bz)  # mm
    assert turn == pytest.approx(100.0 / radius, rel=0.05)
    # a prompt particle keeps its direction
    assert ts.perigee_momentum(0.0, 0.0, 1.0, 2.0, 3.0, -1, 2.0) == pytest.approx((1.0, 2.0, 3.0))


def test_displaced_particle_matches_at_the_perigee():
    # produced 200 mm out: the direction turns by about 0.016 rad before the perigee, beyond dR 0.01
    vx, vy, px, py, pz, q, bz = 0.0, 200.0, 0.0, 7.5, 1.0, +1, 2.0
    reco = [ts.perigee_momentum(vx, vy, px, py, pz, q, bz) + (q,)]
    assert ts.match_kinematic([(px, py, pz, q)], reco) == {}          # direction at production: lost
    gen = [ts.perigee_momentum(vx, vy, px, py, pz, q, bz) + (q,)]
    assert ts.match_kinematic(gen, reco) == {0: 0}
