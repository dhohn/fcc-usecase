"""Plot configuration for the ee->Z(mu+mu-)H(bb) tutorial.

Run after ``stage2.py`` with:
    fccanalysis plots plots.py
"""

import json
import os
import sys

import ROOT

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import env  # noqa: E402


intLumi = 10.8e6  # pb^-1 = 10.8 ab^-1
intLumiLabel = "L = 10.8 ab^{-1}"
ana_tex = "e^{+}e^{-} #rightarrow ZH #rightarrow #mu^{+}#mu^{-}b#bar{b}"
energy = 240.0
collider = "FCC-ee"

inputDir = env.require("ANA_INPUT_DIR").rstrip("/") + "/"
outdir = env.require("ANA_OUTPUT_DIR").rstrip("/") + "/"

formats = ["pdf"]
# yaxis = ["lin", "log"]
yaxis = ["lin"]
stacksig = ["stack"]
plotStatUnc = True


variables = [
    "m_zmumu",
    "p_zmumu",
    "m_recoil_zmumu",
    "m_jj",
    "scoresum_B",
]

selections = {
    "ZH": [
        "sel0_baseline",
        "sel1_zmass",
        "sel2_zmomentum",
        "sel3_recoil",
        "sel4_btag",
    ],
}

extralabel = {
    "sel0_baseline": "Baseline selection",
    "sel1_zmass": "Z-mass selection",
    "sel2_zmomentum": "Z-mass and Z-momentum selections",
    "sel3_recoil": "Including the recoil-mass selection",
    "sel4_btag": "Final selection including b tagging",
}


# Samples, their groups (one legend entry each), colours and labels come from
# the file named by ANA_SAMPLES_JSON.
with open(env.require("ANA_SAMPLES_JSON"), encoding="utf-8") as samples_file:
    sample_info = json.load(samples_file)


def root_color(name):
    """Turn "kGreen+2" into ROOT.kGreen + 2."""
    base, _, offset = name.partition("+")
    return getattr(ROOT, base) + int(offset or 0)


def grouped(role):
    groups = {}
    for name, sample in sample_info["samples"].items():
        if sample["role"] == role:
            groups.setdefault(sample["group"], []).append(name)
    return groups


colors = {group: root_color(g["color"]) for group, g in sample_info["groups"].items()}

plots = {
    "ZH": {
        "signal": grouped("signal"),
        "backgrounds": grouped("background"),
    },
}

legend = {group: g["label"] for group, g in sample_info["groups"].items()}
