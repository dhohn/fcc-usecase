import pytest

import card_edits
from card_edits import EditError

CARD = """set B 2.0

module TrackCovariance TrackSmearing {
    set NMinHits 6
    set DetectorGeometry {
      # comment
      1 VTXLOW -0.1 0.1 0.0137 0.0003 0.09 2 0 1.5 3e-06 3e-06 1
      1 VTXLOW -0.2 0.2 0.0237 0.0003 0.09 2 0 1.5 3e-06 3e-06 1
      2 FWD 0.0 0.3 0.5 0.0003 0.09 2 0 1.5 3e-06 3e-06 1
    }
}

module Other Thing {
  set NMinHits 7
  set B 9
}
"""


def run(edits):
    return card_edits.apply(CARD, "settings\n", edits)


def test_set_top_level_and_module():
    card, _ = run([{"set": {"module": None, "name": "B", "value": "0.5"}},
                   {"set": {"module": "TrackSmearing", "name": "NMinHits", "value": "25"}}])
    assert "set B 0.5\n" in card and "    set NMinHits 25\n" in card
    assert "  set NMinHits 7\n" in card and "  set B 9\n" in card


def test_geometry_set_remove_insert():
    card, _ = run([{"geometry": {"label": "VTXLOW", "index": 1}, "set": {"r": "0.5", "flag": "0"}}])
    assert "      1 VTXLOW -0.2 0.2 0.5 0.0003 0.09 2 0 1.5 3e-06 3e-06 0\n" in card
    card, _ = run([{"geometry": {"label": "VTXLOW", "index": 0}, "remove": True}])
    assert "-0.1 0.1" not in card and "-0.2 0.2" in card
    row = ["1", "NEW"] + ["1"] * 11
    card, _ = run([{"geometry": {"after": {"label": "VTXLOW", "index": 1}}, "insert": row}])
    lines = card.splitlines()
    k = [i for i, l in enumerate(lines) if "-0.2 0.2" in l][0]
    assert lines[k + 1] == "      1 NEW 1 1 1 1 1 1 1 1 1 1 1"


def test_replace_both_files():
    card, settings = run([{"replace": {"file": "output_settings", "old": "settings", "new": "x", "count": 1}}])
    assert settings == "x\n" and card == CARD


@pytest.mark.parametrize("edit", [
    {"geometry": {"label": "NOPE", "index": 0}, "remove": True},
    {"geometry": {"label": "VTXLOW", "index": 2}, "remove": True},
    {"geometry": {"label": "VTXLOW", "index": 0}, "set": {"colour": "1"}},
    {"set": {"module": "TrackSmearing", "name": "Absent", "value": "1"}},
    {"set": {"module": "NoModule", "name": "B", "value": "1"}},
    {"set": {"module": None, "name": "Absent", "value": "1"}},
    {"replace": {"file": "card", "old": "set B", "new": "x", "count": 3}},
    {"replace": {"file": "card", "old": "absent text", "new": "x", "count": 1}},
])
def test_unmatched_edit_fails(edit):
    with pytest.raises(EditError, match="edit 1"):
        run([{"replace": {"file": "card", "old": "set B 2.0", "new": "set B 2.5", "count": 1}}, edit])


def test_set_refuses_multiline_value_on_real_card():
    from pathlib import Path
    card = (Path(__file__).resolve().parent.parent / "Analysis/ee/detectors/IDEA/delphes_card.tcl").read_text()
    with pytest.raises(EditError, match="edit 0.*replace"):
        card_edits.apply(card, "", [{"set": {"module": "ChargedHadronTrackingEfficiency",
                                             "name": "EfficiencyFormula", "value": "1"}}])


def test_insert_values_must_be_single_tokens():
    with pytest.raises(EditError, match="edit 0"):
        run([{"geometry": {"after": {"label": "VTXLOW", "index": 0}}, "insert": ["1", "A B"] + ["1"] * 11}])


def test_malformed_geometry_row_fails():
    bad = CARD.replace("2 FWD 0.0 0.3 0.5 0.0003 0.09 2 0 1.5 3e-06 3e-06 1", "2 FWD 0.0 0.3")
    with pytest.raises(EditError, match="line 9.*2 fields|line 9.*4 fields"):
        card_edits.apply(bad, "", [{"geometry": {"label": "VTXLOW", "index": 0}, "remove": True}])


def test_noop_set_fails_naming_the_edit():
    for edit in ({"set": {"module": None, "name": "B", "value": "2.5"}},
                 {"set": {"module": "TrackSmearing", "name": "NMinHits", "value": "6"}},
                 {"geometry": {"label": "VTXLOW", "index": 1}, "set": {"r": "0.0237"}}):
        with pytest.raises(EditError, match=r"edit 1 .*changes nothing"):
            run([{"set": {"module": None, "name": "B", "value": "2.5"}}, edit])


def test_noop_replace_fails():
    with pytest.raises(EditError, match=r"edit 0 \(replace\).*changes nothing"):
        run([{"replace": {"file": "card", "old": "set B", "new": "set B", "count": 2}}])
