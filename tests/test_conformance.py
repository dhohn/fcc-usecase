"""The recipe crate and the run records validate against the published profiles.

rocrate-validator (PyPI roc-validator) needs Python >= 3.10, so it runs in a uv
subprocess with Python 3.11, whatever interpreter runs the tests. The test is skipped
only when uv cannot provide it (for instance offline).
"""
import json
import logging
import shutil
import subprocess
from pathlib import Path

import pytest

import records
import stage_out
from test_stage_out import ws, dav, chain, env, RECIPE  # noqa: F401 (fixtures)

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
VALIDATOR = ["uv", "run", "--no-project", "--python", "3.11", "--with", "roc-validator",
             "rocrate-validator"]
PROCESS = "https://w3id.org/ro/wfrun/process/0.6"
WORKFLOW = "https://w3id.org/ro/wfrun/workflow/0.6"
# The workflow-ro-crate-1.1 profile of rocrate-validator 0.14 looks for the type
# https://bioschemas.org/terms/ComputationalWorkflow, but the RO-Crate contexts (1.1 and
# 1.2) define ComputationalWorkflow as https://bioschemas.org/ComputationalWorkflow, so
# its check 2.1 fails for any standard crate. The 1.0 profile has the right IRI and runs too.
VALIDATOR_BUG = ["workflow-ro-crate-1.1_2.1"]


def validate(tmp_path, doc, profile, skip=()):
    """Run the validator on a metadata document; return (MUST issues, SHOULD issues)."""
    crate = tmp_path / ("crate-" + profile)
    crate.mkdir()
    (crate / "ro-crate-metadata.json").write_text(json.dumps(doc))
    out = tmp_path / (profile + ".json")
    cmd = VALIDATOR + ["-y", "validate", "-m", "-p", profile, "-l", "recommended",
                       "--no-paging", "-f", "json", "-o", str(out), str(crate)]
    for s in skip:
        cmd += ["-s", s]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        pytest.skip("cannot run rocrate-validator through uv: %s" % e)
    if not out.exists():
        # only uv's resolution/download failures skip; any other crash must fail the test
        install_errors = ("No solution found", "Failed to download", "Failed to fetch",
                          "Failed to resolve", "Failed to install")
        if proc.returncode != 0 and any(m in proc.stderr for m in install_errors):
            pytest.skip("rocrate-validator (roc-validator) cannot be installed: " + proc.stderr[-300:])
        raise AssertionError("validator produced no report:\n" + proc.stdout + proc.stderr)
    issues = json.loads(out.read_text())["issues"]
    must = [i for i in issues if i["severity"] == "REQUIRED"]
    should = [i for i in issues if i["severity"] != "REQUIRED"]
    for i in should:
        log.warning("%s SHOULD %s: %s [%s]", profile, i["check"]["identifier"], i["message"],
                    i.get("violatingEntity"))
    return must, ["%s %s" % (i["check"]["identifier"], i["message"]) for i in must]


def test_recipe_validates(tmp_path):
    recipe = json.loads(RECIPE.read_text())
    for profile, skip in (("workflow-ro-crate-1.0", ()),
                          ("workflow-ro-crate-1.1", VALIDATOR_BUG)):
        must, msgs = validate(tmp_path, recipe, profile, skip)
        assert not must, "recipe, %s:\n%s" % (profile, "\n".join(msgs))
    licence = {e["@id"]: e for e in recipe["@graph"]}["./"]["license"]["@id"]
    assert licence == "https://spdx.org/licenses/CC-BY-SA-4.0"


def test_run_record_validates(chain, dav, tmp_path):
    bundle = chain / "out" / "sig"
    bundle.mkdir(parents=True)
    (bundle / "sig.edm4hep.root").write_bytes(b"signal bytes")
    assert stage_out.main([
        "--url", dav.url + "/store", "--name", "sig", "--kind", "sample", "--samples",
        "Analysis/ee/samples.json", "--bundle-out", str(bundle), "--spec", "reana.yaml",
        "--step", "reco", "--port", "reco_sample", "--recipe", "recipe/ro-crate-metadata.json",
        "--image", "img:1", "--run-id", "run1", "--definition-file", "Gen/ee/mumuH.sin",
        "--param", "key4hep_release=2026-04-08"]) == 0
    doc = json.loads((bundle / "record.json").read_text())
    root = records.dataset(doc)
    conforms = [c["@id"] for c in root["conformsTo"]]
    assert PROCESS in conforms and WORKFLOW in conforms
    assert root["mainEntity"]["@id"] == [
        e["@id"] for e in doc["@graph"] if "ComputationalWorkflow" in e.get("@type", [])][0]
    action = [e for e in doc["@graph"] if e.get("@type") == "CreateAction"][0]
    image = {e["@id"]: e for e in doc["@graph"]}[action["containerImage"]["@id"]]
    assert (image["@type"], image["registry"], image["name"], image["tag"]) == \
        ("ContainerImage", "docker.io", "library/img", "1")
    for profile in ("process-run-crate-0.6", "workflow-run-crate-0.6"):
        must, msgs = validate(tmp_path, doc, profile, VALIDATOR_BUG)
        assert not must, "run record, %s:\n%s" % (profile, "\n".join(msgs))


def test_source_records_claim_no_run_profile(tmp_path):
    for p in sorted((ROOT / "Analysis" / "ee").glob("**/*-ro-crate-metadata.json")):
        root = records.dataset(json.loads(p.read_text()))
        text = json.dumps(root.get("conformsTo"))
        assert "wfrun" not in text, p
