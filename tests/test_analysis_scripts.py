"""The analysis scripts take every input and output from ANA_* variables (checked statically:
FCCAnalyses and ROOT are not available here)."""
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import records

ROOT_DIR = Path(__file__).resolve().parent.parent
ANALYSIS = ROOT_DIR / "Analysis" / "ee" / "analysis"
OLD_COMMIT = "919d606"

EXPECTED_ENV = {
    "stage1.py": {"SAMPLES_JSON", "INPUT_DIR", "OUTPUT_DIR", "INCLUDE", "FLAVTAG_JSON", "FLAVTAG_ONNX"},
    "stage2.py": {"SAMPLES_JSON", "INPUT_DIR", "OUTPUT_DIR", "SAMPLE_META_DIR"},
    "plots.py": {"SAMPLES_JSON", "INPUT_DIR", "OUTPUT_DIR"},
    "cut_vars.py": {"SAMPLES_JSON", "INPUT_DIR", "OUTPUT_DIR"},
}
OLD_PATHS = {
    "stage2.py": "Analysis/ee/solutions/02_selection_and_hist.py",
    "plots.py": "Analysis/ee/03_plot.py",
    "cut_vars.py": "Analysis/ee/plot_cut_vars.py",
    "stage1.py": "Analysis/ee/solutions/01_basic_selection.py",
}
FORBIDDEN = ['"outputs/', '"./inputs/"', '"inputs/', '"samples.json"', "urllib.request"]


def source(name):
    return (ANALYSIS / name).read_text()


def string_literals(tree):
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


@pytest.mark.parametrize("name", sorted(EXPECTED_ENV))
def test_no_fixed_paths(name):
    text = source(name)
    for bad in FORBIDDEN:
        assert bad not in text, (name, bad)
    for lit in string_literals(ast.parse(text)):
        assert not lit.startswith(("outputs/", "inputs/", "./inputs/")), (name, lit)
        assert lit != "samples.json", (name, lit)
        assert "urllib.request" not in lit


@pytest.mark.parametrize("name", sorted(EXPECTED_ENV))
def test_env_names_used(name):
    used = set(re.findall(r"ANA_[A-Z0-9_]+", source(name)))
    assert used == {"ANA_" + n for n in EXPECTED_ENV[name]}, name


def load_env_module():
    sys.path.insert(0, str(ANALYSIS))
    try:
        import importlib
        return importlib.import_module("env")
    finally:
        sys.path.remove(str(ANALYSIS))


def test_env_require_names_variable(monkeypatch):
    env = load_env_module()
    monkeypatch.delenv("ANA_X", raising=False)
    with pytest.raises(SystemExit) as e:
        env.require("ANA_X")
    assert "ANA_X is not set" in str(e.value)
    monkeypatch.setenv("ANA_X", "v")
    assert env.require("ANA_X") == "v"


def test_env_require_rejects_empty(monkeypatch):
    env = load_env_module()
    monkeypatch.setenv("ANA_X", "")
    with pytest.raises(SystemExit):
        env.require("ANA_X")


def literal_assignments(tree):
    """Module-level (or class-level) assignments of constants / literal containers."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                try:
                    out[node.targets[0].id] = ast.dump(node.value)
                except Exception:
                    pass
    return out


def old_tree(path):
    text = subprocess.run(["git", "show", f"{OLD_COMMIT}:{path}"], cwd=ROOT_DIR,
                          capture_output=True, text=True, check=True).stdout
    return ast.parse(text)


PHYSICS = {
    "stage2.py": ["Z_MASS_MIN", "Z_MASS_MAX", "Z_MOMENTUM_MIN", "Z_MOMENTUM_MAX", "RECOIL_MASS_MIN",
                  "RECOIL_MASS_MAX", "BTAG_SUM_MIN", "intLumi", "doScale", "saveJSON", "procDict",
                  "cutList", "cutLabels", "histoList"],
    "plots.py": ["intLumi", "intLumiLabel", "ana_tex", "energy", "collider", "formats", "yaxis",
                 "stacksig", "plotStatUnc", "variables", "selections", "extralabel"],
    "cut_vars.py": ["VARIABLES"],
}


@pytest.mark.parametrize("name", sorted(PHYSICS))
def test_physics_unchanged(name):
    new = literal_assignments(ast.parse(source(name)))
    old = literal_assignments(old_tree(OLD_PATHS[name]))
    for key in PHYSICS[name]:
        assert key in old and key in new, (name, key)
        assert new[key] == old[key], (name, key)


def test_stage1_physics_unchanged():
    def method_dump(tree, cls, meth):
        for c in ast.walk(tree):
            if isinstance(c, ast.ClassDef) and c.name == cls:
                return [ast.dump(m) for m in c.body if isinstance(m, ast.FunctionDef) and m.name == meth]
    new, old = ast.parse(source("stage1.py")), old_tree(OLD_PATHS["stage1.py"])
    for meth in ("analyzers", "output"):
        assert method_dump(new, "Analysis", meth) == method_dump(old, "Analysis", meth)


def test_model_record_loads():
    from rocrate.rocrate import ROCrate
    path = ROOT_DIR / "Analysis/ee/records/models/fccee_flavtagging_edm4hep_wc_v1-ro-crate-metadata.json"
    doc = json.loads(path.read_text())
    assert records.dataset(doc)["identifier"] == "fcc-tutorial:model/fccee_flavtagging_edm4hep_wc_v1"
    files = records.files(doc)
    assert sorted(f.name for f in files) == ["fccee_flavtagging_edm4hep_wc_v1.json",
                                             "fccee_flavtagging_edm4hep_wc_v1.onnx"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", f.sha256) and f.size > 0 for f in files)
    assert json.loads(records.definition(doc)["text"])["level"] == "model"
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(path, Path(d) / "ro-crate-metadata.json")
        assert ROCrate(d).root_dataset is not None
