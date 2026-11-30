"""Pure-Python (standard library) maths of the tracking-performance figure of merit.

Kept apart from tracking_perf.py (which needs ROOT) so that it can be tested anywhere.

Truth track parameters
----------------------
``truth_d0_z0`` gives the perigee parameters (closest approach to the z axis) of the helix of a
charged particle from its production vertex (mm), momentum (GeV) and charge in a solenoid field
Bz (T, along +z).  Conventions (those of LCIO / EDM4hep track states):
  * d0 is signed: d0 = -x_p sin(phi_p) + y_p cos(phi_p), with (x_p, y_p) the point of closest
    approach and phi_p the direction of the momentum there; in the straight-line limit
    d0 = (px*vy - py*vx) / pT.  d0 and z0 are in mm.
  * z0 is the z coordinate of the point of closest approach.
  * A positive charge turns clockwise (seen from +z) in Bz > 0: dphi/ds = -q * 0.29979e-3 * Bz / pT
    per mm of transverse arc length (pT in GeV, Bz in T).
"""
from __future__ import annotations

import json
import math

# Binning of the figure of merit (binding, see the phase 2 design).
PT_EDGES = [0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0]
COS_EDGES = [0.0, 0.5, 0.7, 0.9, 0.98]

# The last pT bin (50-100 GeV) is an overflow bin: it holds every particle with pT >= 50 GeV
# (label "50-inf"), so nothing selected by the denominator is dropped.
PT_OVERFLOW_FROM = PT_EDGES[-2]


def pt_bin_label(i):
    return "%g-%s" % (PT_EDGES[i], "inf" if i == len(PT_EDGES) - 2 else "%g" % PT_EDGES[i + 1])


# Truth-to-track matching. k4SimDelphes in the pinned Key4hep release writes an empty RecoMCLink
# collection (fixed upstream in key4hep/k4SimDelphes#171, not yet in a CVMFS build), so tracks are
# matched kinematically: same charge, dR(eta, phi) < MATCH_DR_MAX, one-to-one, closest pairs first,
# with the truth direction taken at the perigee (perigee_momentum), where the track reports it; the
# production direction would lose particles from displaced decays, more so in a stronger field.
MATCH_DR_MAX = 0.01
MATCHING = ("kinematic: same charge, dR(eta,phi) < %g against the truth direction at the perigee, "
            "one-to-one, closest first" % MATCH_DR_MAX)


def _eta_phi(px, py, pz):
    pt = math.hypot(px, py)
    return math.asinh(pz / pt), math.atan2(py, px)


def match_kinematic(gen, reco, dr_max=MATCH_DR_MAX):
    """Match generator particles to reconstructed ones: {gen index: reco index}.

    `gen` and `reco` are sequences of (px, py, pz, charge).  A pair qualifies when the charges are
    equal and non-zero and dR = hypot(d eta, d phi) < dr_max; qualifying pairs are taken closest
    first and every particle is used at most once.
    """
    gen_ep = [_eta_phi(g[0], g[1], g[2]) for g in gen]
    reco_ep = [_eta_phi(r[0], r[1], r[2]) for r in reco]
    pairs = []
    for i, g in enumerate(gen):
        if g[3] == 0:
            continue
        for j, r in enumerate(reco):
            if r[3] != g[3]:
                continue
            dphi = (reco_ep[j][1] - gen_ep[i][1] + math.pi) % (2 * math.pi) - math.pi
            dr = math.hypot(reco_ep[j][0] - gen_ep[i][0], dphi)
            if dr < dr_max:
                pairs.append((dr, i, j))
    pairs.sort()
    out, used = {}, set()
    for _, i, j in pairs:
        if i in out or j in used:
            continue
        out[i] = j
        used.add(j)
    return out


# mm * T * (1/GeV): curvature = C_LIGHT * q * Bz / pT in 1/mm.
C_LIGHT = 0.299792458e-3

# Central interval of a Gaussian within one sigma.
_Q_LO = 0.15865525393145707
_Q_HI = 0.8413447460685429


def _quantile(sorted_values, q):
    pos = q * (len(sorted_values) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (pos - lo) * (sorted_values[hi] - sorted_values[lo])


def resolution(residuals):
    """Half the width of the central 68% interval of the residuals (robust to tails)."""
    values = sorted(residuals)
    if not values:
        raise ValueError("resolution of an empty residual list")
    return (_quantile(values, _Q_HI) - _quantile(values, _Q_LO)) / 2.0


# Truth |d0| above which a track counts as displaced for the d0 sign check (mm).
DISPLACED_D0_MM = 0.1


def track_diagnostics(d0_track, d0_truth, d0_res, z0_res):
    """Sanity numbers of the truth-vs-track comparison of one sample (inputs of matched tracks only):
    median d0/z0 residuals (um) and the Pearson correlation of track d0 with truth d0 (+1 for a correct
    sign convention with displaced tracks, -1 if the sign is flipped, None if truth d0 is constant)."""
    n = len(d0_track)
    if n == 0 or not (n == len(d0_truth) == len(d0_res) == len(z0_res)):
        raise ValueError("diagnostics need equally long, non-empty lists")
    mean_a, mean_b = sum(d0_track) / n, sum(d0_truth) / n
    var_a = sum((a - mean_a) ** 2 for a in d0_track)
    var_b = sum((b - mean_b) ** 2 for b in d0_truth)
    corr = None
    if var_a > 0 and var_b > 0:
        corr = sum((a - mean_a) * (b - mean_b) for a, b in zip(d0_track, d0_truth)) / math.sqrt(var_a * var_b)
    # Sign check that does not depend on outliers: on displaced tracks the d0 residual width with the
    # sign as is must be much smaller than with the sign of the track d0 flipped.
    disp = [(a, b) for a, b in zip(d0_track, d0_truth) if abs(b) > DISPLACED_D0_MM]
    as_is = resolution([(a - b) * 1000.0 for a, b in disp]) if disp else None
    flipped = resolution([(-a - b) * 1000.0 for a, b in disp]) if disp else None
    return {"n_matched": n,
            "d0_residual_median_um": _quantile(sorted(d0_res), 0.5),
            "z0_residual_median_um": _quantile(sorted(z0_res), 0.5),
            "d0_truth_correlation": corr,
            "n_displaced": len(disp),
            "d0_displaced_resolution_um": as_is,
            "d0_displaced_flipped_resolution_um": flipped}


def efficiency(num, den):
    if den == 0:
        raise ValueError("efficiency with an empty denominator")
    return num / den


def check_sample(name, den, matched):
    """Fail, naming the sample, if it has no reference particles or no matched track at all."""
    if den == 0:
        raise ValueError("sample %s: no generator particle passes the efficiency denominator selection" % name)
    if matched == 0:
        raise ValueError("sample %s: no generator particle has a matched reconstructed track "
                         "(matching: %s)" % (name, MATCHING))


def truth_d0_z0(vx, vy, vz, px, py, pz, charge, bz):
    """Perigee (d0, z0) in mm of the helix from vertex (mm) with momentum (GeV) and charge in Bz (T)."""
    d0, z0, _ = _perigee(vx, vy, vz, px, py, pz, charge, bz)
    return d0, z0


def perigee_momentum(vx, vy, px, py, pz, charge, bz):
    """Momentum (GeV) of the helix at its closest approach to the z axis: what a track reports.
    Its direction has turned from the production direction by the bending in between."""
    pt = math.hypot(px, py)
    _, _, phi_p = _perigee(vx, vy, 0.0, px, py, pz, charge, bz)
    return pt * math.cos(phi_p), pt * math.sin(phi_p), pz


def _perigee(vx, vy, vz, px, py, pz, charge, bz):
    """(d0, z0, phi at the perigee) of the helix; see truth_d0_z0."""
    pt = math.hypot(px, py)
    if pt <= 0:
        raise ValueError("truth helix of a particle without transverse momentum")
    if bz == 0 or charge == 0:
        raise ValueError("truth helix needs a non-zero field and a charged particle")
    omega = -charge * C_LIGHT * bz / pt  # signed curvature, 1/mm; > 0 turns left (counter-clockwise)
    radius = 1.0 / abs(omega)
    sense = 1.0 if omega > 0 else -1.0
    phi0 = math.atan2(py, px)
    # Circle centre, to the left of the momentum for omega > 0.
    cx = vx - math.sin(phi0) / omega
    cy = vy + math.cos(phi0) / omega
    dist = math.hypot(cx, cy)
    d0 = sense * (dist - radius)
    if dist > 0:
        ux, uy = -cx / dist, -cy / dist  # centre -> closest point, unit vector
    else:  # origin at the centre: every point is closest; take the production point
        ux, uy = vx - cx, vy - cy
        norm = math.hypot(ux, uy)
        ux, uy = ux / norm, uy / norm
    # Direction of motion at the closest point.
    phi_p = math.atan2(sense * ux, -sense * uy)
    dphi = (phi_p - phi0 + math.pi) % (2 * math.pi) - math.pi  # signed turn, wrapped to (-pi, pi]
    arc = dphi / omega  # signed transverse arc length from the vertex to the closest point
    z0 = vz + pz / pt * arc
    return d0, z0, phi_p


def bin_index(edges, value):
    """Index i with edges[i] <= value < edges[i+1], or None when outside."""
    if not edges[0] <= value < edges[-1]:
        return None
    for i in range(len(edges) - 1):
        if value < edges[i + 1]:
            return i
    return None


def _pt_bins(lo, hi):
    last = len(PT_EDGES) - 2
    return [i for i in range(len(PT_EDGES) - 1)
            if PT_EDGES[i] >= lo and (PT_EDGES[i + 1] <= hi or (i == last and hi >= PT_EDGES[-1]))]


def _barrel_cos_bins():
    return [j for j in range(len(COS_EDGES) - 1) if COS_EDGES[j + 1] <= 0.7]


def _pooled(binned, key, pt_bins, cos_bins):
    out = []
    for i in pt_bins:
        for j in cos_bins:
            out.extend(binned[key][i][j])
    return out


def headline(binned):
    """The numbers the design loop optimises; `binned` has num/den (counts) and d0/z0 (residuals, um)
    indexed [pt bin][|cos theta| bin]."""
    barrel = _barrel_cos_bins()
    eff_pt = _pt_bins(1.0, PT_EDGES[-1])
    num = sum(binned["num"][i][j] for i in eff_pt for j in barrel)
    den = sum(binned["den"][i][j] for i in eff_pt for j in barrel)
    result = {"efficiency_barrel_pt_gt_1": efficiency(num, den)}
    for param in ("d0", "z0"):
        per_bin = {}
        for lo, hi in ((1, 2), (5, 10), (20, 50)):
            residuals = _pooled(binned, param, _pt_bins(lo, hi), barrel)
            try:
                per_bin["%d-%d" % (lo, hi)] = resolution(residuals)
            except ValueError:
                raise ValueError("no %s residuals in the pT %d-%d GeV, |cos theta| < 0.7 headline bin"
                                 % (param, lo, hi))
        result["%s_resolution_um" % param] = per_bin
    return result


def bins_table(binned):
    rows = []
    for i in range(len(PT_EDGES) - 1):
        for j in range(len(COS_EDGES) - 1):
            num, den = binned["num"][i][j], binned["den"][i][j]
            row = {"pt": [PT_EDGES[i], None if i == len(PT_EDGES) - 2 else PT_EDGES[i + 1]],
                   "pt_label": pt_bin_label(i),
                   "abs_cos_theta": [COS_EDGES[j], COS_EDGES[j + 1]],
                   "num": num, "den": den,
                   "efficiency": efficiency(num, den) if den else None,
                   "n_residuals": len(binned["d0"][i][j])}
            for param in ("d0", "z0"):
                residuals = binned[param][i][j]
                row["%s_resolution_um" % param] = resolution(residuals) if residuals else None
            rows.append(row)
    return rows


def write_summary(path, samples, binned, diagnostics=None, per_sample_binned=None):
    """Write summary.json; refuses to write an empty (zero-efficiency) summary.

    `binned` is pooled over all the run's samples and gives the top-level `headline` and
    `bins`. `per_sample_binned` ({sample: binned}) adds `per_sample`: {sample: {"headline",
    "bins"}} computed with the same functions; its keys must be exactly `samples`.
    """
    if not samples:
        raise ValueError("no samples")
    per_sample_binned = per_sample_binned or {}
    if per_sample_binned and sorted(per_sample_binned) != sorted(samples):
        raise ValueError("per-sample bins are for %s, expected %s"
                         % (sorted(per_sample_binned), sorted(samples)))
    per_sample = {}
    for name in samples:
        if name in per_sample_binned:
            b = per_sample_binned[name]
            check_sample(name, sum(sum(row) for row in b["den"]), sum(sum(row) for row in b["num"]))
            try:
                per_sample[name] = {"headline": headline(b), "bins": bins_table(b)}
            except ValueError as error:
                raise ValueError("sample %s: %s" % (name, error))
    total_den = sum(sum(row) for row in binned["den"])
    total_num = sum(sum(row) for row in binned["num"])
    check_sample("(all)", total_den, total_num)
    summary = {"samples": list(samples), "headline": headline(binned), "bins": bins_table(binned),
               "per_sample": per_sample, "diagnostics": diagnostics or {}}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")
    return summary
