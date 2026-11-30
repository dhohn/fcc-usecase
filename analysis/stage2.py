"""Final selections and histograms for the Z(mu+mu-)H(bb) tutorial.

Run after ``stage1.py`` with:
    fccanalysis final stage2.py

Stage 1 has already constructed the physics objects and written the relevant
observables to flat ntuples.  This script applies cumulative physics selections
to those ntuples and produces histograms after every selection step.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import env  # noqa: E402


# Set these according to your desired selection cuts.
Z_MASS_MIN = 86.0
Z_MASS_MAX = 96.0
Z_MOMENTUM_MIN = 20.0
Z_MOMENTUM_MAX = 70.0
RECOIL_MASS_MIN = 120.0
RECOIL_MASS_MAX = 140.0
BTAG_SUM_MIN = 1.0


# Input ntuples written by stage1.py; the locations come from the environment.
inputDir = env.require("ANA_INPUT_DIR").rstrip("/") + "/"
outputDir = env.require("ANA_OUTPUT_DIR").rstrip("/") + "/"


# Sample names come from the file named by ANA_SAMPLES_JSON; each cross section (pb) comes from
# <ANA_SAMPLE_META_DIR>/<name>.sample.json, which the stage-in step writes from the sample's record.
with open(env.require("ANA_SAMPLES_JSON"), encoding="utf-8") as samples_file:
    samples = json.load(samples_file)["samples"]


def cross_section(name):
    path = os.path.join(env.require("ANA_SAMPLE_META_DIR"), f"{name}.sample.json")
    try:
        with open(path, encoding="utf-8") as sample_file:
            return json.load(sample_file)["crossSection"]
    except FileNotFoundError:
        sys.exit(f"{path} is missing (the stage-in step writes it from the sample's record)")


processList = {name: {} for name in samples}

procDict = "FCCee_procDict_winter2023_IDEA.json"

procDictAdd = {
    name: {
        "crossSection": cross_section(name),
        "kfactor": 1.0,
        "matchingEfficiency": 1.0,
    }
    for name in samples
}

intLumi = 10.6e6  # pb^-1 = 10.6 ab^-1
doScale = True
saveJSON = True


# Each selection contains all preceding requirements.  This makes the entries
# cumulative and allows the effect of every additional cut to be compared.
cutList = {
    "sel0_baseline": "true",
    "sel1_zmass": (
        f"m_zmumu > {Z_MASS_MIN} && m_zmumu < {Z_MASS_MAX}"
    ),
    "sel2_zmomentum": (
        f"m_zmumu > {Z_MASS_MIN} && m_zmumu < {Z_MASS_MAX}"
        f" && p_zmumu > {Z_MOMENTUM_MIN}"
        f" && p_zmumu < {Z_MOMENTUM_MAX}"
    ),
    "sel3_recoil": (
        f"m_zmumu > {Z_MASS_MIN} && m_zmumu < {Z_MASS_MAX}"
        f" && p_zmumu > {Z_MOMENTUM_MIN}"
        f" && p_zmumu < {Z_MOMENTUM_MAX}"
        f" && m_recoil_zmumu > {RECOIL_MASS_MIN}"
        f" && m_recoil_zmumu < {RECOIL_MASS_MAX}"
    ),
    "sel4_btag": (
        f"m_zmumu > {Z_MASS_MIN} && m_zmumu < {Z_MASS_MAX}"
        f" && p_zmumu > {Z_MOMENTUM_MIN}"
        f" && p_zmumu < {Z_MOMENTUM_MAX}"
        f" && m_recoil_zmumu > {RECOIL_MASS_MIN}"
        f" && m_recoil_zmumu < {RECOIL_MASS_MAX}"
        f" && scoresum_B > {BTAG_SUM_MIN}"
    ),
}


cutLabels = {
    "sel0_baseline": "Baseline selection",
    "sel1_zmass": "Z-mass selection",
    "sel2_zmomentum": "Z-mass and Z-momentum selections",
    "sel3_recoil": "Z-mass, Z-momentum and recoil-mass selections",
    "sel4_btag": "Final selection including b tagging",
}


# Every histogram is produced separately for every entry in cutList.
histoList = {
    "m_zmumu": {
        "name": "m_zmumu",
        "title": "m_{#mu#mu} [GeV]",
        "bin": 200,
        "xmin": 0.0,
        "xmax": 200.0,
    },
    "p_zmumu": {
        "name": "p_zmumu",
        "title": "p_{#mu#mu} [GeV]",
        "bin": 150,
        "xmin": 0.0,
        "xmax": 150.0,
    },
    "m_recoil_zmumu": {
        "name": "m_recoil_zmumu",
        "title": "m_{recoil} [GeV]",
        "bin": 100,
        "xmin": 50.0,
        "xmax": 150.0,
    },
    "m_jj": {
        "name": "m_jj",
        "title": "m_{jj} [GeV]",
        "bin": 100,
        "xmin": 50.0,
        "xmax": 150.0,
    },
    "scoresum_B": {
        "name": "scoresum_B",
        "title": "Sum of the two jet b-tag scores",
        "bin": 50,
        "xmin": 0.0,
        "xmax": 2.0,
    },
}
