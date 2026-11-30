"""Helpers for running the CWL tools in the tests: the tools' own bash scripts, with their
$(inputs.x) placeholders filled in, and a fake k4env.sh that writes a small file where the
tool collects its output.
"""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import yaml

import records

ROOT = Path(__file__).resolve().parent.parent
CWL = ROOT / "workflows" / "cwl"
TOOLS = CWL / "tools"
ZZ = "p8_ee_ZZ_mumubb_ecm240"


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
    */plots) mkdir -p "$ANA_OUTPUT_DIR/sub"; printf fake-png > "$ANA_OUTPUT_DIR/sub/mass.png";;
    *) printf fake-out > "$ANA_OUTPUT_DIR/out.root";;
  esac
fi
"""


def run_tool(name, values, work, bundles=(), env=None):
    tool_env, args = substitute(load(TOOLS / (name + ".cwl")), values)
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["bash", "-c"] + args + [str(b) for b in bundles], cwd=work,
                       capture_output=True, text=True, env=dict(os.environ, **tool_env, **(env or {})))
    assert r.returncode == 0, r.stdout + r.stderr
    return work
