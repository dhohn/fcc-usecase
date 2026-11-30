from pathlib import Path

import records
import stage_in

ROOT = Path(__file__).resolve().parent.parent
IDEA = ROOT / "Analysis" / "ee" / "detectors" / "IDEA"


def test_idea_record_loads_and_stages(tmp_path):
    ref = IDEA / "IDEA-ro-crate-metadata.json"
    doc = records.load_record(str(ref), ROOT)
    assert records.physics(doc) == {"detector": "IDEA"}
    assert sorted(f.name for f in records.files(doc)) == ["delphes_card.tcl", "output_settings.tcl"]
    out = tmp_path / "staged"
    stage_in.stage_record(str(ref), IDEA, out)  # checks size and sha256 of every file
    for name in ("delphes_card.tcl", "output_settings.tcl"):
        assert (out / name).read_bytes() == (IDEA / name).read_bytes()
