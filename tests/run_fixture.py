"""Fake design runs for the tests: the real tools' record commands with a fake k4env.sh.

`build_run` runs reco (three samples), stage1, cut-variable-shapes, stage2, plots and
tracking-perf exactly as the CWL tools do (the tools' own bash scripts, with their
$(inputs.x) placeholders filled in), except that the Key4hep environment is faked: it
writes a small file where the tool collects its output. The result is the directory that
`design_run.py fetch` leaves: the reco bundles <sample>/, stage1/, shapes/, stage2/, plots/,
tracking/ (each with record.json) and inputs/ with the input records the run consumed.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

import records

ROOT = Path(__file__).resolve().parent.parent
CWL = ROOT / "workflows" / "cwl"
TOOLS = CWL / "tools"
DESIGN = CWL / "design.cwl"
GENTOANA = CWL / "gentoana.cwl"
FROM_RECORDS = CWL / "design-from-records.cwl"
REANA = ROOT / "Analysis" / "ee" / "reana"
ZZ = "p8_ee_ZZ_mumubb_ecm240"
SAMPLES = ("wzp8_ee_mumuH_Hbb_ecm240", ZZ, "p8_ee_WW_mumu_ecm240")


def load(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def substitute(tool, values):
    """The tool's EnvVarRequirement and arguments with $(inputs.x[.path|.basename]) filled in."""
    def fill(text):
        def one(m):
            v = str(values[m.group(1)])
            return os.path.basename(v) if ".basename" in m.group(0) else v
        return re.sub(r"\$\(inputs\.(\w+)(?:\.(?:path|basename))?\)", one, str(text))
    env = {k: fill(v) for k, v in tool["requirements"]["EnvVarRequirement"]["envDef"].items()}
    return env, [fill(a) for a in tool["arguments"]]


def fake_gen_bundle(dest, sample=ZZ, ecm=None):
    """Generator bundle of a sample: the committed gen record with its file entry matching a fake file.

    `ecm` changes the generator definition (its content and so its definition id), as a run
    with other generator inputs would have."""
    d = dest / sample
    d.mkdir(parents=True)
    data = b"fake generator events"
    sj = json.loads((ROOT / "Analysis/ee/samples.json").read_text())
    ref = ROOT / "Analysis/ee" / sj["samples"][sample]["gen"]
    doc = json.loads(ref.read_text())
    fname = "p8_ee_ZZ_mumu_ecm240.edm4hep.root" if sample == ZZ else sample + ".edm4hep.root"
    for e in doc["@graph"]:
        if e.get("@type") == "File":
            e["name"] = fname
            e["contentSize"] = str(len(data))
            e["sha256"] = hashlib.sha256(data).hexdigest()
    if ecm is not None:
        ds = records.dataset(doc)
        old = records.definition(doc)
        content = dict(json.loads(old["text"]), ecm=ecm)
        new_id = records.definition_id(ds["name"], content)
        old.update({"@id": new_id, "identifier": new_id, "text": records.canonical(content)})
        ds["exampleOfWork"] = {"@id": new_id}
    (d / fname).write_bytes(data)
    (d / "record.json").write_text(json.dumps(doc))
    return d


def renamed_detector(dest, source, name):
    """Copy of the detector directory `source` of Analysis/ee/detectors under another name: the
    same cards, so the same definition content, with the name in every id and label."""
    src = ROOT / "Analysis/ee/detectors" / source
    d = dest / name
    d.mkdir(parents=True)
    for f in ("delphes_card.tcl", "output_settings.tcl"):
        shutil.copyfile(src / f, d / f)
    text = (src / (source + "-ro-crate-metadata.json")).read_text()
    (d / (name + "-ro-crate-metadata.json")).write_text(text.replace(source, name))
    return d


FAKE_K4ENV = r"""#!/bin/bash
# fakes a Key4hep run: checks what the tool promises, writes a file where the tool collects
shift
for a in "$@"; do case "$a" in --OutputWriter.filename=*) printf fake-reco > "${a#*=}";; esac; done
if [ -n "$ANA_INCLUDE" ] && [ ! -f "$ANA_INCLUDE" ]; then
  echo "ANA_INCLUDE $ANA_INCLUDE is not a file" >&2; exit 1
fi
if [ -n "$ANA_OUTPUT_DIR" ]; then
  mkdir -p "$ANA_OUTPUT_DIR"
  case "$ANA_OUTPUT_DIR" in
    */tracking) python3 "$TOOLS/fake_tracking.py" "$ANA_OUTPUT_DIR";;
    */plots) mkdir -p "$ANA_OUTPUT_DIR/sub"; printf fake-png > "$ANA_OUTPUT_DIR/sub/mass.png";;
    *) printf fake-out > "$ANA_OUTPUT_DIR/out.root";;
  esac
fi
"""

# what tracking_perf.py writes, in Phase 2's summary.json format (tracking_summary.write_summary)
FAKE_TRACKING = r"""import os, sys
sys.path.insert(0, os.environ["ANALYSIS"])
import tracking_summary as ts
out = sys.argv[1]
eff = float(os.environ.get("FAKE_TRACKING_EFF", "0.9"))
names = os.environ["FAKE_TRACKING_SAMPLES"].split(",")
def binned(scale):
    n_pt, n_cos = len(ts.PT_EDGES) - 1, len(ts.COS_EDGES) - 1
    res = [-3.0 * scale, -1.0 * scale, 0.0, 1.0 * scale, 3.0 * scale]
    return {"den": [[1000] * n_cos for _ in range(n_pt)],
            "num": [[int(1000 * eff)] * n_cos for _ in range(n_pt)],
            "d0": [[list(res) for _ in range(n_cos)] for _ in range(n_pt)],
            "z0": [[list(res) for _ in range(n_cos)] for _ in range(n_pt)]}
open(os.path.join(out, "tracking_perf.root"), "w").write("fake-root")
ts.write_summary(os.path.join(out, "summary.json"), names, binned(1.0),
                 per_sample_binned={n: binned(1.0) for n in names})
"""


def run_tool(name, values, work, bundles=(), env=None):
    tool_env, args = substitute(load(TOOLS / (name + ".cwl")), values)
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["bash", "-c"] + args + [str(b) for b in bundles], cwd=work,
                       capture_output=True, text=True, env=dict(os.environ, **tool_env, **(env or {})))
    assert r.returncode == 0, r.stdout + r.stderr
    return work


def build_run(tmp_path, detector="IDEA", efficiency=0.9, git_commit="", det_dir=None, run_id=None,
              analysis=None, gen_ecm=None, steering=None, release="2026-04-08", model_what="model"):
    """A fake design run of `detector` (a directory of Analysis/ee/detectors). Returns the run dir.

    The directory is what `design_run.py fetch` downloads (the workflow's final outputs) plus
    inputs/ with copies of the input records the run consumed: detector, gen and model.
    `det_dir` is another detector directory (see renamed_detector), `run_id` names the run in
    its records, `analysis` is another copy of Analysis/ee/analysis (a changed tracking
    script), `gen_ecm` changes the ZZ generator record's definition, `steering` is another
    reco steering file (same basename), `release` the key4hep_release parameter and `model_what`
    the model record's definition content.
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    tools = tmp_path / "tools"
    tools.mkdir()
    for p in REANA.glob("*.py"):
        (tools / p.name).symlink_to(p)
    (tools / "k4env.sh").write_text(FAKE_K4ENV)
    (tools / "fake_tracking.py").write_text(FAKE_TRACKING)
    env = {"FAKE_TRACKING_EFF": str(efficiency), "FAKE_TRACKING_SAMPLES": ",".join(SAMPLES)}
    if run_id:
        env["REANA_WORKFLOW_UUID"] = run_id
    det_dir = det_dir or ROOT / "Analysis/ee/detectors" / detector
    det_record = det_dir / (detector + "-ro-crate-metadata.json")
    common = {"tools": tools, "key4hep_release": release, "analysis": analysis or ROOT / "Analysis/ee/analysis",
              "samples_json": ROOT / "Analysis/ee/samples.json", "records": ROOT / "Analysis/ee/records",
              "recipe": ROOT / "recipe/ro-crate-metadata.json", "spec": FROM_RECORDS,
              "workflow_cwl": DESIGN, "stage_out_url": "", "git_commit": git_commit, "ncpus": 1}
    run = tmp_path / "run"
    inputs = run / "inputs"
    inputs.mkdir(parents=True)
    reco = []
    for sample in SAMPLES:
        gen = fake_gen_bundle(tmp_path / "gen", sample, gen_ecm if sample == ZZ else None)
        shutil.copyfile(gen / "record.json", inputs / ("gen-%s.json" % sample))
        work = run_tool("reco", dict(common, steering=steering or ROOT / "Sim/ee/reana/delphes_reco.py",
                                     gen_sample=gen, card=det_dir / "delphes_card.tcl",
                                     output_settings=det_dir / "output_settings.tcl",
                                     detector_record=det_record, tool_cwl=TOOLS / "reco.cwl"),
                        tmp_path / ("w_reco_" + sample), env=env)
        shutil.copytree(work / "reco" / sample, run / sample)
        reco.append(run / sample)
    shutil.copyfile(det_record, inputs / ("detector-" + detector + ".json"))
    model = tmp_path / "model"
    model.mkdir()
    (model / "m.onnx").write_bytes(b"model")
    model_doc = records.build_record(
        "m", "model", [records.FileEntry("m.onnx", 5, hashlib.sha256(b"model").hexdigest())], [],
        {}, {"what": model_what})
    (model / "record.json").write_text(json.dumps(model_doc))
    shutil.copyfile(model / "record.json", inputs / "model.json")

    def product(tool, directory, extra, bundles):
        work = run_tool(tool, dict(common, tool_cwl=TOOLS / (tool + ".cwl"), **extra),
                        tmp_path / ("w_" + directory), bundles=bundles, env=env)
        shutil.copytree(work / directory, run / directory)
        return run / directory

    s1 = product("stage1", "stage1", {"model": model}, reco)
    product("cut-variable-shapes", "shapes", {"stage1": s1}, [])
    s2 = product("stage2", "stage2", {"stage1": s1}, reco)
    product("plots", "plots", {"stage2": s2}, [])
    product("tracking-perf", "tracking", {}, reco)
    return run
