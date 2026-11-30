import json
from pathlib import Path

import records

EE = Path(__file__).resolve().parent.parent / "Analysis" / "ee"
SAMPLES = json.loads((EE / "samples.json").read_text())["samples"]


def load(rel):
    return json.loads((EE / rel).read_text())


def test_every_sample_has_gen_record():
    for name, s in SAMPLES.items():
        assert "gen" in s, name
        assert (EE / s["gen"]).is_file(), name
        gen = load(s["gen"])
        ident = records.dataset(gen)["identifier"]
        assert ident in records.based_on(load(s["record"])), name


def test_zz_link_marked_unverified():
    zz = records.physics(load(SAMPLES["p8_ee_ZZ_mumubb_ecm240"]["record"]))
    assert zz["basedOnVerified"] is False
    assert zz["basedOnNote"]
    for name in ("wzp8_ee_mumuH_Hbb_ecm240", "p8_ee_WW_mumu_ecm240"):
        assert "basedOnVerified" not in records.physics(load(SAMPLES[name]["record"]))


def test_samples_py_records_lists_record_paths():
    import subprocess, sys
    out = subprocess.run([sys.executable, str(EE / "reana/samples.py"),
                          str(EE / "samples.json"), "backgrounds", "--records"],
                         capture_output=True, text=True, check=True).stdout.split()
    assert [Path(p).name for p in out] == ["p8_ee_ZZ_mumubb_ecm240-ro-crate-metadata.json",
                                           "p8_ee_WW_mumu_ecm240-ro-crate-metadata.json"]
    assert all((Path(p)).is_file() for p in out)
