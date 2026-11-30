import json
import sys
from pathlib import Path

import pytest

import records
import record_graph

DEF = {"reaction": "R", "ecm": 240}
ACTION = {"repository": "https://github.com/x/y", "commit": "c" * 40, "spec": "reana.yaml",
          "step": "sim-delphes", "output_path": "o/", "image": "i", "parameters": {},
          "end_time": "2026-01-01T00:00:00Z"}
ORIG = "fcc-tutorial:sig"
REPRO = "fcc-tutorial:sig/run1"
BKG = "fcc-tutorial:bkg"


def original():
    return records.build_record("sig", "orig", [], [], {}, DEF)


def reproduction(based_on=(BKG,)):
    return records.build_record(
        "sig", "repro", [], [], {}, DEF, identifier=REPRO, create_action=dict(ACTION),
        based_on=list(based_on), relation=("IsVariantFormOf", ORIG))


def test_graph_two_records_and_missing_input():
    g = record_graph.build_graph([original(), reproduction()])
    def_id = records.definition_id("sig", DEF)
    assert {ORIG, REPRO, BKG, def_id} <= set(g.nodes)
    assert g.nodes[BKG]["kind"] == "external"
    assert g.nodes[ORIG]["kind"] == "dataset" and g.nodes[REPRO]["kind"] == "produced"
    runs = [n for n, v in g.nodes.items() if v["kind"] == "run"]
    assert len(runs) == 1 and "sim-delphes" in g.nodes[runs[0]]["label"]
    assert (ORIG, def_id, "exampleOfWork") in g.edges
    assert (REPRO, def_id, "exampleOfWork") in g.edges
    assert (runs[0], REPRO, "result") in g.edges
    assert (BKG, runs[0], "input") in g.edges
    assert (REPRO, ORIG, "IsVariantFormOf") in g.edges


def test_missing_relation_target_is_external():
    g = record_graph.build_graph([reproduction()])
    assert g.nodes[ORIG]["kind"] == "external"


def test_mermaid_and_dot():
    docs = [original(), reproduction()]
    m = record_graph.render(record_graph.build_graph(docs), "mermaid")
    assert m.startswith("flowchart LR")
    assert '-->|"IsVariantFormOf"|' in m and '-->|"exampleOfWork"|' in m
    assert "fcc-tutorial:sig/run1" in m and ":::external" in m
    d = record_graph.render(record_graph.build_graph(docs), "dot")
    assert d.startswith("digraph") and 'label="IsVariantFormOf"' in d
    assert "fcc-tutorial:bkg" in d and "style=dashed" in d


def test_cli_dir_and_file(tmp_path, capsys):
    (tmp_path / "a-ro-crate-metadata.json").write_text(json.dumps(original()))
    (tmp_path / "b-ro-crate-metadata.json").write_text(json.dumps(reproduction()))
    (tmp_path / "other.json").write_text("{}")
    assert record_graph.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "IsVariantFormOf" in out
    assert record_graph.main(["--format", "dot", str(tmp_path / "a-ro-crate-metadata.json")]) == 0
    assert capsys.readouterr().out.startswith("digraph")


def test_special_characters_stay_well_formed():
    nasty = 'a"b|c\\d<e'
    doc = reproduction()
    for p in doc["@graph"]:
        if p.get("name") == "relationType":
            p["value"] = nasty
    g = record_graph.build_graph([doc])
    m = record_graph.render(g, "mermaid")
    assert '-->|"a\'b|c\\d<e"|' in m
    assert all(line.count('"') % 2 == 0 for line in m.splitlines())
    d = record_graph.render(g, "dot")
    assert 'label="a\\"b|c\\\\d<e"' in d


def test_external_then_real_ordering():
    first = reproduction()   # refers to ORIG and BKG, loaded before their own records
    g = record_graph.build_graph([first, original()])
    assert g.nodes[ORIG]["kind"] == "dataset"
    g = record_graph.build_graph([first, records.build_record(
        "bkg", "b", [], [], {}, DEF, identifier=BKG)])
    assert g.nodes[BKG]["kind"] == "dataset" and g.nodes[ORIG]["kind"] == "external"


def test_based_on_without_create_action_is_connected():
    doc = records.build_record("s", "d", [], [], {}, DEF, based_on=[BKG])
    g = record_graph.build_graph([doc])
    assert ("fcc-tutorial:s", BKG, "isBasedOn") in g.edges
