"""Tracking efficiency and d0/z0 resolution of a detector card, from Delphes EDM4hep output.

Run (plain python in the Key4hep stack, not through fccanalysis):
    python tracking_perf.py

Inputs and outputs come from the environment (see env.py):
    <ANA_INPUT_DIR>/<sample>/<sample>.edm4hep.root   for every sample named in ANA_SAMPLES_JSON
    <ANA_OUTPUT_DIR>/tracking_perf.root, <ANA_OUTPUT_DIR>/summary.json

Binning: the last pT bin is an overflow bin, every particle with pT >= 50 GeV (label "50-inf"); the
ROOT histograms draw it with the upper edge 100 GeV.

Diagnostics: per sample the median d0 and z0 residual (um), the d0 sign check on displaced tracks
(residual width with the sign as is and flipped, see tracking_summary.track_diagnostics), the
correlation of track d0 with truth d0, the matching used and the number of reco-MC links are printed
and written to summary.json under "diagnostics".

Definitions (binding):
  * denominator: generator particles with generatorStatus == 1, non-zero charge, pT > 0.5 GeV,
    |cos theta| < 0.98;
  * numerator: those matched to a reconstructed charged particle with a track,
    tracking_summary.match_kinematic: same charge, dR(eta, phi) < 0.01, one-to-one, closest pairs
    first, with the truth direction at the perigee (tracking_summary.perigee_momentum), where the
    track reports it.  This replaces matching through the reco-MC link collection, which k4SimDelphes in the
    pinned Key4hep release (2026-04-08) writes empty (fixed upstream in key4hep/k4SimDelphes#171,
    not yet in a CVMFS build); summary.json records the matching used and the number of links per
    sample, so the switch back to links is visible in the records;
  * resolution: half the width of the central 68% interval of (track - truth) for d0 and z0
    (micrometres) per bin; truth from the helix through the particle's production vertex and
    momentum in the field magFieldBz (see tracking_summary.truth_d0_z0 for the sign convention).

Branches, as found in the Delphes EDM4hep output of the 2026-04-08 release (REANA run
cwl-design-idea.2):
  * Event tree "events".
  * Generator particles, collection "Particle" (output_settings.tcl: GenParticleCollections Particle):
    Particle.generatorStatus, Particle.charge, Particle.momentum.{x,y,z} (GeV), Particle.vertex.{x,y,z} (mm).
  * Reconstructed particles, collection "ReconstructedParticles": charge, momentum.{x,y,z},
    tracks_begin/_end and the relation branch _ReconstructedParticles_tracks.index.
  * Tracks, collection "EFlowTrack": EFlowTrack.trackStates_begin and _EFlowTrack_trackStates.{D0,Z0};
    the first track state of a track is used (the one at the interaction point; Delphes writes
    one).  D0 and Z0 are taken to be in mm with the LCIO/EDM4hep sign convention of tracking_summary;
    the d0 correlation in the diagnostics checks the sign.
  * Links, collection "RecoMCLink": _RecoMCLink_from.index is only counted.
  * Field: the event column magFieldBz (as in stage1.py), in tesla, either a scalar or a vector
    whose first element is used; it must be non-zero and the same in every event.
"""
from __future__ import annotations

import json
import os
import sys
from array import array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import env  # noqa: E402
import tracking_summary  # noqa: E402

# Denominator selection (binding).
PT_MIN = 0.5  # GeV
ABS_COS_THETA_MAX = 0.98
GEN_STATUS = 1

PT_EDGES = tracking_summary.PT_EDGES
COS_EDGES = tracking_summary.COS_EDGES
assert PT_EDGES[0] == PT_MIN and COS_EDGES[-1] == ABS_COS_THETA_MAX

# Ranges of the residual histograms (um); the summary uses the unbinned residuals, not these.
D0_RANGE = 500.0
Z0_RANGE = 1000.0
RESIDUAL_BINS = 400

# column -> branch name (every one unverified until the first REANA run)
BRANCHES = {
    "gen_status": "Particle.generatorStatus",
    "gen_charge": "Particle.charge",
    "gen_px": "Particle.momentum.x",
    "gen_py": "Particle.momentum.y",
    "gen_pz": "Particle.momentum.z",
    "gen_vx": "Particle.vertex.x",
    "gen_vy": "Particle.vertex.y",
    "gen_vz": "Particle.vertex.z",
    "reco_charge": "ReconstructedParticles.charge",
    "reco_px": "ReconstructedParticles.momentum.x",
    "reco_py": "ReconstructedParticles.momentum.y",
    "reco_pz": "ReconstructedParticles.momentum.z",
    "reco_tracks_begin": "ReconstructedParticles.tracks_begin",
    "reco_tracks_end": "ReconstructedParticles.tracks_end",
    "reco_tracks_index": "_ReconstructedParticles_tracks.index",
    "trk_states_begin": "EFlowTrack.trackStates_begin",
    "trk_state_d0": "_EFlowTrack_trackStates.D0",
    "trk_state_z0": "_EFlowTrack_trackStates.Z0",
}
LINK_BRANCH = "_RecoMCLink_from.index"  # counted for the record, not used (see tracking_summary.MATCHING)
BZ_BRANCH = "magFieldBz"

CPP = """
#include <cmath>
#include <limits>
#include "ROOT/RVec.hxx"
namespace trkperf {
using D = ROOT::RVec<double>;
using I = ROOT::RVec<int>;

// Indices of the generator particles in the efficiency denominator.
I select(const I& status, const D& q, const D& px, const D& py, const D& pz,
         double pt_min, double abs_cos_max, int gen_status) {
  I out;
  for (size_t i = 0; i < status.size(); ++i) {
    if (status[i] != gen_status || q[i] == 0) continue;
    double pt = std::hypot(px[i], py[i]);
    double p = std::sqrt(pt * pt + pz[i] * pz[i]);
    if (p <= 0 || pt <= pt_min) continue;
    if (std::fabs(pz[i] / p) >= abs_cos_max) continue;
    out.push_back((int)i);
  }
  return out;
}

// Reconstructed charged particles with a track: their indices (candidates for the matching).
I track_candidates(const D& q, const I& tbegin, const I& tend, const I& tindex) {
  I out;
  for (size_t r = 0; r < q.size(); ++r) {
    if (q[r] == 0 || tend[r] <= tbegin[r] || (size_t)tbegin[r] >= tindex.size()) continue;
    out.push_back((int)r);
  }
  return out;
}

// Parameter of the first track state of each candidate's track; NaN where there is none.
D candidate_param(const I& cand, const I& tbegin, const I& tindex, const I& states_begin,
                  const D& param) {
  D out(cand.size(), std::numeric_limits<double>::quiet_NaN());
  for (size_t k = 0; k < cand.size(); ++k) {
    int t = tindex[tbegin[cand[k]]];
    if (t < 0 || (size_t)t >= states_begin.size()) continue;
    int s = states_begin[t];
    if (s >= 0 && (size_t)s < param.size()) out[k] = param[s];
  }
  return out;
}
}
"""

_cpp_declared = False


def declare_cpp(ROOT):
    global _cpp_declared
    if not _cpp_declared:
        if not ROOT.gInterpreter.Declare(CPP):
            raise SystemExit("the C++ helpers of tracking_perf.py do not compile")
        _cpp_declared = True


def sample_path(input_dir, name):
    return os.path.join(input_dir, name, "%s.edm4hep.root" % name)


def read_sample(ROOT, np, name, path):
    """Return arrays of the selected generator particles of one sample: dict of 1D numpy arrays."""
    if not os.path.exists(path):
        raise SystemExit("sample %s: %s is missing" % (name, path))
    declare_cpp(ROOT)
    df = ROOT.RDataFrame("events", path)
    columns = set(str(c) for c in df.GetColumnNames())

    if BZ_BRANCH not in columns:
        raise SystemExit("sample %s: the %s column is missing from %s" % (name, BZ_BRANCH, path))
    missing = [b for b in BRANCHES.values() if b not in columns]
    if missing:
        raise SystemExit("sample %s: branches missing from %s: %s" % (name, path, ", ".join(missing)))

    for column, branch in BRANCHES.items():
        df = df.Alias("raw_" + column, branch)

    def doubles(df, column):
        return df.Define(column, "ROOT::RVec<double>(raw_%s.begin(), raw_%s.end())" % (column, column))

    def ints(df, column):
        return df.Define(column, "ROOT::RVec<int>(raw_%s.begin(), raw_%s.end())" % (column, column))

    for column in ("gen_charge", "gen_px", "gen_py", "gen_pz", "gen_vx", "gen_vy", "gen_vz",
                   "reco_charge", "reco_px", "reco_py", "reco_pz", "trk_state_d0", "trk_state_z0"):
        df = doubles(df, column)
    for column in ("gen_status", "reco_tracks_begin", "reco_tracks_end", "reco_tracks_index",
                   "trk_states_begin"):
        df = ints(df, column)

    if "RVec" in str(df.GetColumnType(BZ_BRANCH)):
        bz_expr = "%s.size() ? double(%s[0]) : std::numeric_limits<double>::quiet_NaN()" % (BZ_BRANCH, BZ_BRANCH)
    else:
        bz_expr = "double(%s)" % BZ_BRANCH
    df = df.Define("bz", bz_expr)
    df = df.Define("sel", "trkperf::select(gen_status, gen_charge, gen_px, gen_py, gen_pz, %r, %r, %d)"
                   % (PT_MIN, ABS_COS_THETA_MAX, GEN_STATUS))
    df = df.Define("cand", "trkperf::track_candidates(reco_charge, reco_tracks_begin, reco_tracks_end, "
                   "reco_tracks_index)")
    for p in ("d0", "z0"):
        df = df.Define("c_" + p, "trkperf::candidate_param(cand, reco_tracks_begin, reco_tracks_index, "
                       "trk_states_begin, trk_state_%s)" % p)
    for column in ("reco_px", "reco_py", "reco_pz", "reco_charge"):
        df = df.Define("c_" + column, "ROOT::VecOps::Take(%s, cand)" % column)
    for column in ("gen_px", "gen_py", "gen_pz", "gen_vx", "gen_vy", "gen_vz", "gen_charge"):
        df = df.Define("s_" + column, "ROOT::VecOps::Take(%s, sel)" % column)
    links = df.Define("n_links", "(int) %s.size()" % LINK_BRANCH).Sum("n_links") if LINK_BRANCH in columns else None

    names = ["bz", "c_d0", "c_z0"] + ["c_" + c for c in ("reco_px", "reco_py", "reco_pz", "reco_charge")] + \
            ["s_" + c for c in ("gen_px", "gen_py", "gen_pz", "gen_vx", "gen_vy", "gen_vz", "gen_charge")]
    events = df.AsNumpy(names)

    # match per event (tracking_summary.match_kinematic) and give each selected generator particle the
    # d0/z0 of its matched track, NaN where there is none
    d0_parts, z0_parts = [], []
    for e in range(len(events["bz"])):
        bz_e = float(events["bz"][e])
        gen = [tracking_summary.perigee_momentum(vx, vy, px, py, pz, q, bz_e) + (q,)
               for vx, vy, px, py, pz, q in zip(events["s_gen_vx"][e], events["s_gen_vy"][e], events["s_gen_px"][e],
                                                events["s_gen_py"][e], events["s_gen_pz"][e], events["s_gen_charge"][e])]
        reco = list(zip(events["c_reco_px"][e], events["c_reco_py"][e], events["c_reco_pz"][e],
                        events["c_reco_charge"][e]))
        d0 = np.full(len(gen), np.nan)
        z0 = np.full(len(gen), np.nan)
        for i, j in tracking_summary.match_kinematic(gen, reco).items():
            d0[i] = events["c_d0"][e][j]
            z0[i] = events["c_z0"][e][j]
        d0_parts.append(d0)
        z0_parts.append(z0)

    def flat(column):
        parts = [np.asarray(a, dtype=float) for a in events[column]]
        return np.concatenate(parts) if parts else np.zeros(0)

    bz = np.asarray(events["bz"], dtype=float)
    if len(bz) == 0:
        raise SystemExit("sample %s: no events in %s" % (name, path))
    if not np.all(np.isfinite(bz)) or np.any(bz == 0):
        raise SystemExit("sample %s: %s is missing, empty or zero in some events of %s" % (name, BZ_BRANCH, path))
    if np.max(bz) - np.min(bz) > 1e-6:
        raise SystemExit("sample %s: %s differs between events" % (name, BZ_BRANCH))
    return {
        "bz": float(bz[0]),
        "d0": np.concatenate(d0_parts) if d0_parts else np.zeros(0),
        "z0": np.concatenate(z0_parts) if z0_parts else np.zeros(0),
        "reco_mc_links": int(links.GetValue()) if links is not None else None,
        "px": flat("s_gen_px"), "py": flat("s_gen_py"), "pz": flat("s_gen_pz"),
        "vx": flat("s_gen_vx"), "vy": flat("s_gen_vy"), "vz": flat("s_gen_vz"),
        "q": flat("s_gen_charge"),
    }


def analyse_sample(np, name, data):
    """Per-particle pT, |cos theta| and (for matched tracks) residuals in um."""
    pt = np.hypot(data["px"], data["py"])
    p = np.sqrt(pt ** 2 + data["pz"] ** 2)
    abs_cos = np.abs(data["pz"] / p)
    matched = np.isfinite(data["d0"]) & np.isfinite(data["z0"])
    tracking_summary.check_sample(name, len(pt), int(matched.sum()))
    d0_res = np.full(len(pt), np.nan)
    z0_res = np.full(len(pt), np.nan)
    d0_truth_values = np.full(len(pt), np.nan)
    for i in np.nonzero(matched)[0]:
        truth_d0, truth_z0 = tracking_summary.truth_d0_z0(
            data["vx"][i], data["vy"][i], data["vz"][i], data["px"][i], data["py"][i], data["pz"][i],
            data["q"][i], data["bz"])
        d0_truth_values[i] = truth_d0
        d0_res[i] = (data["d0"][i] - truth_d0) * 1000.0  # mm -> um
        z0_res[i] = (data["z0"][i] - truth_z0) * 1000.0
    return {"pt": pt, "abs_cos": abs_cos, "matched": matched, "d0_res": d0_res, "z0_res": z0_res,
            "d0_track": np.where(matched, data["d0"], np.nan), "d0_truth": d0_truth_values}


def concatenate(np, parts):
    return {key: np.concatenate([part[key] for part in parts]) for key in parts[0]}


def to_binned(np, arrays):
    """Counts and residual lists per [pT bin][|cos theta| bin]."""
    n_pt, n_cos = len(PT_EDGES) - 1, len(COS_EDGES) - 1
    binned = {"num": [[0] * n_cos for _ in range(n_pt)], "den": [[0] * n_cos for _ in range(n_pt)],
              "d0": [[[] for _ in range(n_cos)] for _ in range(n_pt)],
              "z0": [[[] for _ in range(n_cos)] for _ in range(n_pt)]}
    for i in range(n_pt):
        upper = np.inf if i == n_pt - 1 else PT_EDGES[i + 1]  # last bin: overflow
        in_pt = (arrays["pt"] >= PT_EDGES[i]) & (arrays["pt"] < upper)
        for j in range(n_cos):
            in_bin = in_pt & (arrays["abs_cos"] >= COS_EDGES[j]) & (arrays["abs_cos"] < COS_EDGES[j + 1])
            matched = in_bin & arrays["matched"]
            binned["den"][i][j] = int(in_bin.sum())
            binned["num"][i][j] = int(matched.sum())
            binned["d0"][i][j] = arrays["d0_res"][matched].tolist()
            binned["z0"][i][j] = arrays["z0_res"][matched].tolist()
    return binned


def write_histograms(ROOT, np, directory, binned):
    """Efficiency numerator/denominator in pT x |cos theta| and residual distributions per bin."""
    directory.cd()
    pt_edges, cos_edges = array("d", PT_EDGES), array("d", COS_EDGES)
    num = ROOT.TH2D("eff_num", "matched;pT [GeV];|cos#theta|", len(PT_EDGES) - 1, pt_edges,
                    len(COS_EDGES) - 1, cos_edges)
    den = ROOT.TH2D("eff_den", "all;pT [GeV];|cos#theta|", len(PT_EDGES) - 1, pt_edges,
                    len(COS_EDGES) - 1, cos_edges)
    for i in range(len(PT_EDGES) - 1):
        for j in range(len(COS_EDGES) - 1):
            num.SetBinContent(i + 1, j + 1, binned["num"][i][j])
            den.SetBinContent(i + 1, j + 1, binned["den"][i][j])
            for param, limit in (("d0", D0_RANGE), ("z0", Z0_RANGE)):
                hist = ROOT.TH1D("%s_res_pt%d_cos%d" % (param, i, j),
                                 "%s residual, pT %g-%g GeV, |cos#theta| %g-%g;track - truth [#mum]"
                                 % (param, PT_EDGES[i], PT_EDGES[i + 1], COS_EDGES[j], COS_EDGES[j + 1]),
                                 RESIDUAL_BINS, -limit, limit)
                values = np.asarray(binned[param][i][j], dtype="float64")
                if len(values):
                    hist.FillN(len(values), values, np.ones(len(values), dtype="float64"))
                hist.Write()
    num.Write()
    den.Write()


def sample_diagnostics(arrays):
    m = arrays["matched"]
    return tracking_summary.track_diagnostics(arrays["d0_track"][m].tolist(), arrays["d0_truth"][m].tolist(),
                                              arrays["d0_res"][m].tolist(), arrays["z0_res"][m].tolist())


def main():
    import numpy as np
    import ROOT

    ROOT.gROOT.SetBatch(True)
    input_dir = env.require("ANA_INPUT_DIR")
    output_dir = env.require("ANA_OUTPUT_DIR")
    with open(env.require("ANA_SAMPLES_JSON"), encoding="utf-8") as samples_file:
        samples = json.load(samples_file)["samples"]
    if not samples:
        raise SystemExit("ANA_SAMPLES_JSON names no samples")

    os.makedirs(output_dir, exist_ok=True)
    root_file = ROOT.TFile.Open(os.path.join(output_dir, "tracking_perf.root"), "RECREATE")
    per_sample = {}
    per_sample_binned = {}
    diagnostics = {}
    try:
        for name in samples:
            data = read_sample(ROOT, np, name, sample_path(input_dir, name))
            try:
                per_sample[name] = analyse_sample(np, name, data)
            except ValueError as error:
                raise SystemExit(str(error))
            directory = root_file.mkdir(name)
            per_sample_binned[name] = to_binned(np, per_sample[name])
            write_histograms(ROOT, np, directory, per_sample_binned[name])
            diagnostics[name] = sample_diagnostics(per_sample[name])
            diagnostics[name]["matching"] = tracking_summary.MATCHING
            diagnostics[name]["reco_mc_links"] = data["reco_mc_links"]
            print("%s diagnostics: %s" % (name, json.dumps(diagnostics[name])))
            print("%s: %d denominator particles, %d with a matched track"
                  % (name, len(per_sample[name]["pt"]), int(per_sample[name]["matched"].sum())))
        combined = to_binned(np, concatenate(np, [per_sample[name] for name in samples]))
        write_histograms(ROOT, np, root_file.mkdir("all"), combined)
    finally:
        root_file.Close()
    try:
        summary = tracking_summary.write_summary(os.path.join(output_dir, "summary.json"), samples, combined,
                                                diagnostics, per_sample_binned)
    except ValueError as error:
        raise SystemExit(str(error))
    print(json.dumps(summary["headline"], indent=2))


if __name__ == "__main__":
    main()
