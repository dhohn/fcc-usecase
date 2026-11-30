import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import records
from run_fixture import (FAKE_K4ENV, fake_gen_bundle, load, run_tool,  # noqa: F401
                         substitute)

ROOT = Path(__file__).resolve().parent.parent
CWL = ROOT / "workflows" / "cwl"
TOOLS = CWL / "tools"
DESIGN = CWL / "design.cwl"
REANA = ROOT / "Analysis" / "ee" / "reana"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "recipe-design.json"
ZZ = "p8_ee_ZZ_mumubb_ecm240"
IMAGE = "gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest"

VALIDATORS = {
    "authority": ["--python", "3.9", "--with", "setuptools<81", "--with", "rdflib==5.0.0",
                  "--with", "rdflib-jsonld==0.6.1", "--from", "cwltool==3.1.20210628163208"],
    "current": ["--python", "3.12", "--from", "cwltool"],
}


def tool_files():
    return sorted(TOOLS.glob("*.cwl"))


@pytest.mark.parametrize("which", sorted(VALIDATORS))
def test_design_validates(which):
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run cwltool --validate")
    r = subprocess.run(["uvx"] + VALIDATORS[which] + ["cwltool", "--validate", str(DESIGN)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "undefined reference" not in r.stdout + r.stderr, r.stdout + r.stderr


def test_no_card_inputs():
    design = load(DESIGN)
    reco = load(TOOLS / "reco.cwl")
    for doc, allowed in ((design, set()), (reco, {"card", "output_settings"})):
        for name, spec in doc["inputs"].items():
            if name in allowed:
                continue
            # the detector's doc states the directory contract, which names the card files
            doc_text = spec.get("doc", "") if isinstance(spec, dict) and name != "detector" else ""
            text = (name + " " + doc_text).lower()
            assert "card" not in text and ".tcl" not in text, name
    assert design["inputs"]["detector"]["type"] == "Directory"
    for f in ("delphes_card.tcl", "output_settings.tcl", "*-ro-crate-metadata.json"):
        assert f in design["inputs"]["detector"]["doc"]
        assert f in load(TOOLS / "stage-in-detector.cwl")["inputs"]["detector"]["doc"]
    # the reconstruction's configuration comes from the detector staging step only
    step_in = design["steps"]["reco"]["in"]
    assert step_in["card"] == "stage-in-detector/card"
    assert step_in["output_settings"] == "stage-in-detector/output_settings"
    assert step_in["detector_record"] == "stage-in-detector/record"
    others = {n: s for s, d in design["steps"].items() if s != "reco"
              for n, s in d["in"].items() if str(s).startswith("stage-in-detector/")}
    assert others == {}


def test_reco_records_detector():
    tool = load(TOOLS / "reco.cwl")
    env = tool["requirements"]["EnvVarRequirement"]["envDef"]
    script = tool["arguments"][0]
    assert 'stage_out.py' in script
    assert '--input-record "$DETECTOR_RECORD"' in script
    assert env["DETECTOR_RECORD"] == "$(inputs.detector_record.path)"
    assert '--input-bundle "$GEN_SAMPLE"' in script
    assert env["GEN_SAMPLE"] == "$(inputs.gen_sample.path)"


def test_no_initial_workdir():
    for f in tool_files() + [DESIGN]:
        text = f.read_text(encoding="utf-8")
        for req in ("InitialWorkDirRequirement", "InlineJavascriptRequirement"):
            assert req not in text, "%s uses %s" % (f.name, req)
        assert "${" not in text.replace("$${", ""), f.name  # would be a JS expression


def test_record_commands_name_design_steps_and_ports():
    design = load(DESIGN)
    producing = {"reco": "reco_sample", "stage1": "stage1", "cut-variable-shapes": "shapes",
                 "stage2": "stage2", "plots": "plots", "tracking-perf": "tracking"}
    for step, port in producing.items():
        run = design["steps"][step]["run"]
        tool = load(CWL / run)
        script = tool["arguments"][0]
        assert "--step %s --port %s " % (step, port) in script, step
        # the record's definition files include the tool's own CWL and the workflow's
        assert '--definition-file "workflows/cwl/tools/$TOOL_CWL_NAME"' in script, step
        assert '--definition-file "workflows/cwl/$WORKFLOW_CWL_NAME"' in script, step
        env = tool["requirements"]["EnvVarRequirement"]["envDef"]
        assert env["TOOL_CWL_NAME"] == "$(inputs.tool_cwl.basename)", step
        assert env["WORKFLOW_CWL_NAME"] == "$(inputs.workflow_cwl.basename)", step
        assert "--bundle-out" in script and '--spec "workflows/cwl/$SPEC_NAME"' in script
        assert "--image " + IMAGE in script
        assert port in tool["outputs"]
        assert design["steps"][step]["out"] == [port]


def test_zz_marker_through_reco_record_step(tmp_path):
    # tools directory: the real scripts, with a k4env.sh that only fakes the reconstruction
    tools = tmp_path / "tools"
    tools.mkdir()
    for p in REANA.glob("*.py"):
        (tools / p.name).symlink_to(p)
    (tools / "k4env.sh").write_text(
        '#!/bin/bash\nshift\nfor a in "$@"; do case "$a" in --OutputWriter.filename=*) '
        'printf fake-reco > "${a#*=}";; esac; done\n')
    gen = fake_gen_bundle(tmp_path / "in")
    detector = ROOT / "Analysis/ee/detectors/IDEA"
    values = {
        "tools": tools, "key4hep_release": "2026-04-08",
        "steering": ROOT / "Sim/ee/reana/delphes_reco.py", "gen_sample": gen,
        "card": detector / "delphes_card.tcl", "output_settings": detector / "output_settings.tcl",
        "detector_record": detector / "IDEA-ro-crate-metadata.json",
        "samples_json": ROOT / "Analysis/ee/samples.json", "records": ROOT / "Analysis/ee/records",
        "recipe": FIXTURE, "spec": DESIGN, "stage_out_url": "", "git_commit": "",
        "tool_cwl": TOOLS / "reco.cwl", "workflow_cwl": DESIGN,
    }
    env, args = substitute(load(TOOLS / "reco.cwl"), values)
    work = tmp_path / "work"
    work.mkdir()
    r = subprocess.run(["bash", "-c"] + args, cwd=work, capture_output=True, text=True,
                       env=dict(os.environ, **env))
    assert r.returncode == 0, r.stdout + r.stderr
    out = work / "reco" / ZZ
    doc = json.loads((out / "record.json").read_text())
    phys = records.physics(doc)
    assert phys["basedOnVerified"] is False
    assert phys["basedOnNote"]
    # the record is chained to the gen bundle and the detector record actually staged
    based_on = [i["@id"] for i in records.dataset(doc)["isBasedOn"]]
    assert "fcc-tutorial:gen/p8_ee_ZZ_mumu_ecm240" in based_on
    assert "fcc-tutorial:detector/IDEA" in based_on
    assert (out / "sample.json").is_file()
    assert sorted(f.name for f in records.files(doc)) == [ZZ + ".edm4hep.root"]
    files = json.loads(records.definition(doc)["text"])["files"]
    assert "workflows/cwl/tools/reco.cwl" in files and "workflows/cwl/design.cwl" in files


def test_reco_jobs_share_one_directory(tmp_path):
    # REANA's CWL engine runs every job of a run in one shared directory and copies all of it
    # into each job's output directory; two reco jobs there must not collide or see each
    # other's outputs through their glob.
    tools = tmp_path / "tools"
    tools.mkdir()
    for p in REANA.glob("*.py"):
        (tools / p.name).symlink_to(p)
    # the fake reco checks that nothing of the job is visible in the shared directory while it
    # runs (REANA copies that directory into other jobs' outputs at any moment)
    (tools / "k4env.sh").write_text(
        '#!/bin/bash\nshift\nfor a in "$@"; do case "$a" in --OutputWriter.filename=*) '
        'printf fake-reco > "${a#*=}";; esac; done\n'
        'ls ../reco 2>/dev/null | grep -q . && { echo "output visible before publish" >&2; exit 9; }\n'
        'exit 0\n')
    detector = ROOT / "Analysis/ee/detectors/IDEA"
    work = tmp_path / "shared"
    work.mkdir()
    tool = load(TOOLS / "reco.cwl")
    samples = [ZZ, "p8_ee_WW_mumu_ecm240"]
    for sample in samples:
        shutil.rmtree(work / "reco", ignore_errors=True)  # each job starts with an empty view
        gen = fake_gen_bundle(tmp_path / ("in-" + sample), sample=sample)
        values = {
            "tools": tools, "key4hep_release": "2026-04-08",
            "steering": ROOT / "Sim/ee/reana/delphes_reco.py", "gen_sample": gen,
            "card": detector / "delphes_card.tcl", "output_settings": detector / "output_settings.tcl",
            "detector_record": detector / "IDEA-ro-crate-metadata.json",
            "samples_json": ROOT / "Analysis/ee/samples.json", "records": ROOT / "Analysis/ee/records",
            "recipe": FIXTURE, "spec": DESIGN, "stage_out_url": "", "git_commit": "",
            "tool_cwl": TOOLS / "reco.cwl", "workflow_cwl": DESIGN,
        }
        env, args = substitute(tool, values)
        r = subprocess.run(["bash", "-c"] + args, cwd=work, capture_output=True, text=True,
                           env=dict(os.environ, **env))
        assert r.returncode == 0, sample + ": " + r.stdout + r.stderr
        glob = tool["outputs"]["reco_sample"]["outputBinding"]["glob"]
        matched = list(work.glob(glob.replace("$(inputs.gen_sample.basename)", gen.name)))
        assert [m.name for m in matched] == [sample]
        record = json.loads((matched[0] / "record.json").read_text())
        actions = [e for e in record["@graph"] if e.get("@type") == "CreateAction"]
        assert [a["location"] for a in actions] == ["reco/%s/" % sample]
    # nothing but the per-job outputs and hidden scratch directories is left at the top
    assert sorted(p.name for p in work.iterdir() if not p.name.startswith(".")) == ["reco"]


def test_failed_job_leaves_no_output(tmp_path):
    # REANA marks a job finished whatever its exit code; the tool must remove its output on
    # failure so that the glob matches nothing and cwltool fails the workflow.
    tools = tmp_path / "tools"
    tools.mkdir()
    for p in REANA.glob("*.py"):
        (tools / p.name).symlink_to(p)
    (tools / "k4env.sh").write_text(
        '#!/bin/bash\nshift\nfor a in "$@"; do case "$a" in --OutputWriter.filename=*) '
        'printf partial > "${a#*=}";; esac; done\nexit 3\n')
    gen = fake_gen_bundle(tmp_path / "in")
    detector = ROOT / "Analysis/ee/detectors/IDEA"
    values = {
        "tools": tools, "key4hep_release": "2026-04-08",
        "steering": ROOT / "Sim/ee/reana/delphes_reco.py", "gen_sample": gen,
        "card": detector / "delphes_card.tcl", "output_settings": detector / "output_settings.tcl",
        "detector_record": detector / "IDEA-ro-crate-metadata.json",
        "samples_json": ROOT / "Analysis/ee/samples.json", "records": ROOT / "Analysis/ee/records",
        "recipe": FIXTURE, "spec": DESIGN, "stage_out_url": "", "git_commit": "",
        "tool_cwl": TOOLS / "reco.cwl", "workflow_cwl": DESIGN,
    }
    tool = load(TOOLS / "reco.cwl")
    env, args = substitute(tool, values)
    work = tmp_path / "work"
    work.mkdir()
    r = subprocess.run(["bash", "-c"] + args, cwd=work, capture_output=True, text=True,
                       env=dict(os.environ, **env))
    assert r.returncode == 3
    glob = tool["outputs"]["reco_sample"]["outputBinding"]["glob"]
    assert list(work.glob(glob.replace("$(inputs.gen_sample.basename)", gen.name))) == []


@pytest.mark.parametrize("script", ["plots.py", "stage2.py", "stage1.py"])
def test_fccanalysis_dirs_end_with_a_slash(script):
    # fccanalysis joins inputDir + name without a separator
    src = (ROOT / "Analysis/ee/analysis" / script).read_text()
    for name in ("ANA_INPUT_DIR", "ANA_OUTPUT_DIR"):
        assert 'env.require("%s").rstrip("/") + "/"' % name in src


def test_reco_refuses_gen_bundle_without_one_gen_file(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    values = {k: "x" for k in ("tools", "key4hep_release", "steering", "card", "output_settings",
                               "detector_record", "samples_json", "records", "recipe", "spec",
                               "stage_out_url", "git_commit", "tool_cwl", "workflow_cwl")}
    values["gen_sample"] = d
    env, args = substitute(load(TOOLS / "reco.cwl"), values)
    r = subprocess.run(["bash", "-c"] + args, cwd=tmp_path, capture_output=True, text=True,
                       env=dict(os.environ, **env))
    assert r.returncode == 1 and str(d) in r.stderr


def run_detector_stage_in(outdir, detector):
    return subprocess.run(
        ["uvx"] + VALIDATORS["current"] + ["cwltool", "--no-container", "--outdir", str(outdir),
         str(TOOLS / "stage-in-detector.cwl"), "--tools", str(REANA), "--detector", str(detector)],
        capture_output=True, text=True, cwd=ROOT)


def test_stage_in_detector_runs_on_idea_directory(tmp_path):
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run cwltool")
    r = run_detector_stage_in(tmp_path, ROOT / "Analysis/ee/detectors/IDEA")
    assert r.returncode == 0, r.stdout + r.stderr
    for name in ("delphes_card.tcl", "output_settings.tcl", "record.json"):
        assert (tmp_path / name).is_file()


@pytest.mark.parametrize("n", [0, 2])
def test_stage_in_detector_refuses_zero_or_two_records(tmp_path, n):
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run cwltool")
    d = tmp_path / "det"
    d.mkdir()
    for i in range(n):
        (d / ("r%d-ro-crate-metadata.json" % i)).write_text("{}")
    r = run_detector_stage_in(tmp_path / "out", d)
    # the message names the staged copy of the directory, whose path cwltool chooses
    assert r.returncode != 0
    assert "exactly one *-ro-crate-metadata.json" in r.stdout + r.stderr


# --- generate.cwl, the entry workflows and the REANA specs ------------------------------

GENTOANA = CWL / "gentoana.cwl"
FROM_RECORDS = CWL / "design-from-records.cwl"
ENTRY = {"gentoana.cwl": ("gentoana-job.yml", "reana-cwl.yaml"),
         "design-from-records.cwl": ("design-job.yml", "reana-design.yaml")}


@pytest.mark.parametrize("which", sorted(VALIDATORS))
@pytest.mark.parametrize("entry", sorted(ENTRY))
def test_entry_workflows_validate(which, entry):
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run cwltool --validate")
    r = subprocess.run(["uvx"] + VALIDATORS[which] + ["cwltool", "--validate", str(CWL / entry)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    # an undefined reference means a `reana` hint without its $namespaces entry
    assert "undefined reference" not in r.stdout + r.stderr, r.stdout + r.stderr


def locations(value):
    """Every File/Directory location in a job value."""
    if isinstance(value, dict):
        if value.get("class") in ("File", "Directory"):
            yield value["location"]
        else:
            for v in value.values():
                yield from locations(v)
    elif isinstance(value, list):
        for v in value:
            yield from locations(v)


def required(spec):
    if isinstance(spec, dict):
        if "default" in spec:
            return False
        spec = spec["type"]
    return not (isinstance(spec, str) and spec.endswith("?")) and \
        not (isinstance(spec, list) and "null" in spec)


@pytest.mark.parametrize("entry", sorted(ENTRY))
def test_job_files_complete(entry):
    job = load(CWL / ENTRY[entry][0])
    inputs = load(CWL / entry)["inputs"]
    missing = [n for n, s in inputs.items() if required(s) and n not in job]
    assert missing == []
    assert sorted(set(job) - set(inputs)) == []
    for loc in locations(job):
        assert (ROOT / loc).exists(), loc


@pytest.mark.parametrize("entry", sorted(ENTRY))
def test_job_files_are_uploaded_by_the_spec(entry):
    job_name, spec_name = ENTRY[entry]
    spec = load(ROOT / spec_name)
    assert spec["workflow"]["type"] == "cwl" and spec["workflow"]["file"] == "workflows/cwl/" + entry
    assert spec["inputs"]["parameters"]["input"] == "workflows/cwl/" + job_name
    files, dirs = spec["inputs"]["files"], spec["inputs"]["directories"]
    for d in ("Analysis/ee/reana", "Analysis/ee/analysis", "Analysis/ee/records",
              "Analysis/ee/detectors", "Gen/ee", "Sim/ee/reana", "recipe", "workflows/cwl"):
        assert d in dirs, d
    assert "Analysis/ee/samples.json" in files
    for loc in locations(load(CWL / job_name)):
        assert loc in files or any(loc == d or loc.startswith(d + "/") for d in dirs), loc


@pytest.mark.parametrize("name", ["reana-cwl.yaml", "reana-design.yaml"])
def test_reana_specs_validate(name):
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not available, cannot run reana-client validate")
    r = subprocess.run(["uvx", "--python", "3.11", "--with", "setuptools<81", "--from",
                        "reana-client==0.9.6", "reana-client", "validate", "-f", name],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


def test_backgrounds_from_generator_level():
    samples = json.loads((ROOT / "Analysis/ee/samples.json").read_text())["samples"]
    expected = sorted("Analysis/ee/" + s["gen"] for s in samples.values() if s["role"] == "background")
    job = load(CWL / "gentoana-job.yml")
    assert sorted(f["location"] for f in job["background_gen_records"]) == expected
    # all three samples in the design-only job
    every = sorted("Analysis/ee/" + s["gen"] for s in samples.values())
    assert sorted(f["location"] for f in load(CWL / "design-job.yml")["gen_records"]) == every


def test_old_cwl_is_gone():
    assert not (CWL / "steps").exists()
    assert not (CWL / "gentoana-c4p.cwl").exists()
    assert not (ROOT / "reana-cwl-c4p.yaml").exists()


def test_generator_record_step():
    tool = load(TOOLS / "gen-pythia.cwl")
    script = tool["arguments"][0]
    assert "--step gen-pythia --port gen_sample --kind sample" in script
    assert "--source-key gen" in script and "--bundle-out" in script
    for f in ("Gen/ee/mumuH.sin", "Gen/ee/mumuH_Hbb.cmd", "Gen/ee/pythia_gen.py"):
        assert "--definition-file " + f in script
    assert '--definition-file "workflows/cwl/tools/$TOOL_CWL_NAME"' in script
    assert '--definition-file "workflows/cwl/$WORKFLOW_CWL_NAME"' in script
    assert "gen_sample" in tool["outputs"]
    gen = load(CWL / "generate.cwl")
    assert gen["outputs"]["signal"]["outputSource"] == "gen-pythia/gen_sample"
    assert gen["steps"]["gen-pythia"]["out"] == ["gen_sample"]


def test_gentoana_design_gets_signal_and_backgrounds():
    wf = load(GENTOANA)
    src = wf["steps"]["design"]["in"]["gen_samples"]
    assert src["source"] == ["generate/signal", "stage-in-gen/gen_sample"]
    assert src["linkMerge"] == "merge_flattened"
    assert wf["steps"]["stage-in-gen"]["scatter"] == "record"
    assert load(FROM_RECORDS)["steps"]["stage-in-gen"]["scatter"] == "record"


def test_no_tool_hard_codes_an_entry_workflow():
    for f in tool_files():
        assert "gentoana.cwl" not in f.read_text(encoding="utf-8"), f.name
    for f in ("reco", "stage1", "stage2", "plots", "cut-variable-shapes", "tracking-perf", "gen-pythia"):
        tool = load(TOOLS / (f + ".cwl"))
        assert tool["requirements"]["EnvVarRequirement"]["envDef"]["SPEC_NAME"] == "$(inputs.spec.basename)"
        script = tool["arguments"][0]
        assert 'ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"' in script, f


@pytest.mark.parametrize("entry", sorted(ENTRY))
def test_job_spec_names_its_own_entry_workflow(entry):
    spec = load(CWL / ENTRY[entry][0])["spec"]
    assert spec == {"class": "File", "location": "workflows/cwl/" + entry}


# --- review fixes -----------------------------------------------------------------------

def reana_namespaced(doc):
    return doc.get("$namespaces", {}).get("reana") == "http://reana.io"


def test_every_workflow_with_reana_hints_declares_the_namespace():
    for f in sorted(CWL.glob("*.cwl")) + tool_files():
        text = f.read_text(encoding="utf-8")
        if re.search(r"^\s+reana:\s*$", text, re.M) or "class: reana" in text:
            assert reana_namespaced(load(f)), f.name


PRODUCT_DIRS = {"stage1": "stage1", "stage2": "stage2", "plots": "plots",
                "cut-variable-shapes": "shapes", "tracking-perf": "tracking"}


@pytest.mark.parametrize("tool", sorted(PRODUCT_DIRS))
def test_product_tools_write_a_uniquely_named_bundle(tool):
    d = PRODUCT_DIRS[tool]
    t = load(TOOLS / (tool + ".cwl"))
    script = t["arguments"][0]
    assert 'ANA_OUTPUT_DIR="$P/%s"' % d in script
    assert '--location "%s/" ' % d in script and '--bundle-out "$P/%s" ' % d in script
    assert script.rstrip().endswith('publish "%s"' % d)
    assert [o["outputBinding"]["glob"] for o in t["outputs"].values()] == [d]


def test_product_bundle_names_are_distinct_and_not_out():
    names = list(PRODUCT_DIRS.values())
    assert len(set(names)) == len(names) and "out" not in names
    samples = json.loads((ROOT / "Analysis/ee/samples.json").read_text())["samples"]
    assert not set(names) & set(samples)


@pytest.mark.parametrize("name", ["reana-cwl.yaml", "reana-design.yaml"])
def test_declared_outputs_are_what_cwltool_produces(name):
    # final Directory outputs are relocated by basename: one directory per sample (the
    # reconstructed bundles) and the product bundles
    samples = json.loads((ROOT / "Analysis/ee/samples.json").read_text())["samples"]
    expected = sorted("outputs/" + n for n in list(samples) + list(PRODUCT_DIRS.values()))
    assert sorted(load(ROOT / name)["outputs"]["directories"]) == expected


def test_final_outputs_have_no_basename_clash():
    # the generator-level signal bundle has the name of its reconstructed bundle, so it is
    # not a final output of the full chain
    assert "signal" not in load(GENTOANA)["outputs"]
    assert sorted(load(GENTOANA)["outputs"]) == sorted(
        ["whizard_log", "reco_samples", "stage1", "shapes", "stage2", "plots", "tracking"])
    assert "outputs/mumuH.log" in load(ROOT / "reana-cwl.yaml")["outputs"]["files"]


def producing_tools():
    return {"reco": ("reco.cwl", "cwl_reco", "design.cwl", "cwl_design"),
            "stage1": ("stage1.cwl", "cwl_stage1", "design.cwl", "cwl_design"),
            "cut-variable-shapes": ("cut-variable-shapes.cwl", "cwl_cut_variable_shapes",
                                    "design.cwl", "cwl_design"),
            "stage2": ("stage2.cwl", "cwl_stage2", "design.cwl", "cwl_design"),
            "plots": ("plots.cwl", "cwl_plots", "design.cwl", "cwl_design"),
            "tracking-perf": ("tracking-perf.cwl", "cwl_tracking_perf", "design.cwl",
                              "cwl_design")}


@pytest.mark.parametrize("entry", sorted(ENTRY))
def test_definition_cwl_files_are_wired_from_the_job(entry):
    """Every producing tool gets its own .cwl and its workflow as File inputs, from the job."""
    design = load(DESIGN)
    job = load(CWL / ENTRY[entry][0])
    entry_wf = load(CWL / entry)
    wired = dict(producing_tools())
    for step, (tool_file, tool_in, wf_file, wf_in) in wired.items():
        s = design["steps"][step]
        assert s["run"] == "tools/" + tool_file
        assert s["in"]["tool_cwl"] == tool_in and s["in"]["workflow_cwl"] == wf_in
        # entry workflow passes the design inputs straight through, the job names the files
        assert entry_wf["steps"]["design"]["in"][tool_in] == tool_in
        assert entry_wf["steps"]["design"]["in"][wf_in] == wf_in
        assert job[tool_in]["location"] == "workflows/cwl/tools/" + tool_file
        assert job[wf_in]["location"] == "workflows/cwl/" + wf_file
    if entry == "gentoana.cwl":
        gen = load(CWL / "generate.cwl")["steps"]["gen-pythia"]["in"]
        assert gen["tool_cwl"] == "cwl_gen_pythia" and gen["workflow_cwl"] == "cwl_generate"
        wf = entry_wf["steps"]["generate"]["in"]
        assert wf["cwl_gen_pythia"] == "cwl_gen_pythia" and wf["cwl_generate"] == "cwl_generate"
        assert job["cwl_gen_pythia"]["location"] == "workflows/cwl/tools/gen-pythia.cwl"
        assert job["cwl_generate"]["location"] == "workflows/cwl/generate.cwl"


def test_design_job_gen_records_equal_the_gen_records_of_samples_json():
    samples = json.loads((ROOT / "Analysis/ee/samples.json").read_text())["samples"]
    gen = {"Analysis/ee/" + s["gen"] for s in samples.values()}
    listed = [f["location"] for f in load(CWL / "design-job.yml")["gen_records"]]
    assert len(listed) == len(set(listed))
    assert set(listed) == gen


def test_gentoana_job_background_records_equal_those_of_samples_json():
    samples = json.loads((ROOT / "Analysis/ee/samples.json").read_text())["samples"]
    gen = {"Analysis/ee/" + s["gen"] for s in samples.values() if s["role"] == "background"}
    listed = [f["location"] for f in load(CWL / "gentoana-job.yml")["background_gen_records"]]
    assert len(listed) == len(set(listed)) and set(listed) == gen


def test_stage1_include_is_the_header_file():
    script = load(TOOLS / "stage1.cwl")["arguments"][0]
    m = re.search(r'ANA_INCLUDE="([^"]*)"', script)
    assert m and m.group(1) == "$ANALYSIS/functions.h"
    assert (ROOT / "Analysis/ee/analysis/functions.h").is_file()


def test_reco_stage1_stage2_chain_with_fake_key4hep(tmp_path):
    """ZZ reco -> stage1 -> stage2 with the real tools and a fake k4env: the include is a
    file, the bundles are uniquely named, every record carries the ZZ marker, lists the
    CWL files as definitions, and stage2 is chained to the reco bundle."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for p in REANA.glob("*.py"):
        (tools / p.name).symlink_to(p)
    (tools / "k4env.sh").write_text(FAKE_K4ENV)
    detector = ROOT / "Analysis/ee/detectors/IDEA"
    common = {"tools": tools, "key4hep_release": "2026-04-08", "analysis": ROOT / "Analysis/ee/analysis",
              "samples_json": ROOT / "Analysis/ee/samples.json", "records": ROOT / "Analysis/ee/records",
              "recipe": ROOT / "recipe/ro-crate-metadata.json", "spec": GENTOANA,
              "workflow_cwl": DESIGN, "stage_out_url": "", "git_commit": ""}
    gen = fake_gen_bundle(tmp_path / "in")
    reco_work = run_tool("reco", dict(common, steering=ROOT / "Sim/ee/reana/delphes_reco.py",
                                      gen_sample=gen, card=detector / "delphes_card.tcl",
                                      output_settings=detector / "output_settings.tcl",
                                      detector_record=detector / "IDEA-ro-crate-metadata.json",
                                      tool_cwl=TOOLS / "reco.cwl"), tmp_path / "w_reco")
    reco = reco_work / "reco" / ZZ
    model = tmp_path / "model"
    model.mkdir()
    (model / "m.onnx").write_bytes(b"model")
    (model / "record.json").write_text(json.dumps(records.build_record(
        "m", "model", [records.FileEntry("m.onnx", 5, hashlib.sha256(b"model").hexdigest())], [],
        {}, {"what": "model"})))
    s1_work = run_tool("stage1", dict(common, ncpus=1, model=model, tool_cwl=TOOLS / "stage1.cwl"),
                       tmp_path / "w_s1", bundles=[reco])
    s1 = s1_work / "stage1"
    s1_doc = json.loads((s1 / "record.json").read_text())
    s2_work = run_tool("stage2", dict(common, stage1=s1, tool_cwl=TOOLS / "stage2.cwl"),
                       tmp_path / "w_s2", bundles=[reco])
    s2 = s2_work / "stage2"
    s2_doc = json.loads((s2 / "record.json").read_text())
    reco_id = records.dataset(json.loads((reco / "record.json").read_text()))["identifier"]
    for doc, tool in ((s1_doc, "stage1"), (s2_doc, "stage2")):
        phys = records.physics(doc)
        assert phys["basedOnVerified"] is False and phys["basedOnNote"]
        files = json.loads(records.definition(doc)["text"])["files"]
        assert "workflows/cwl/tools/%s.cwl" % tool in files and "workflows/cwl/design.cwl" in files
    based = [i["@id"] for i in records.dataset(s2_doc)["isBasedOn"]]
    assert reco_id in based and records.dataset(s1_doc)["identifier"] in based
    assert [f.name for f in records.files(s2_doc)] == ["out.root"]


def test_tracking_perf_consumes_reco_only_and_chains_every_reco_bundle():
    design = load(DESIGN)
    step = design["steps"]["tracking-perf"]
    assert step["in"]["reco_samples"] == "reco/reco_sample"
    assert not any(str(v).split("/")[0] in ("stage1", "stage2", "plots", "cut-variable-shapes")
                   for v in step["in"].values())
    assert design["outputs"]["tracking_bundle"]["outputSource"] == "tracking-perf/tracking"
    tool = load(TOOLS / "tracking-perf.cwl")
    script = tool["arguments"][0]
    assert tool["inputs"]["reco_samples"]["type"] == "Directory[]"
    assert 'ln -s "$d" "inputs/`basename "$d"`"' in script
    assert '--input-bundle "$d"' in script
    assert "--kind product" in script and '--bundle-out "$P/tracking"' in script
    assert "--definition-file Analysis/ee/analysis/tracking_perf.py" in script
    assert "--definition-file Analysis/ee/analysis/tracking_summary.py" in script
    assert "tracking_perf.py" in script and "ANA_OUTPUT_DIR=\"$P/tracking\"" in script
    for wf in (GENTOANA, FROM_RECORDS):
        assert load(wf)["outputs"]["tracking"]["outputSource"] == "design/tracking_bundle"


def test_c4p_wraps_design_from_records_unchanged():
    # reana-c4p.yaml runs c4p.cwl: design-from-records.cwl as one step, with the same
    # interface, every job sent to compute4punch, and the same job file apart from the spec
    c4p = load(ROOT / "workflows/cwl/c4p.cwl")
    wf = load(FROM_RECORDS)
    assert c4p["inputs"] == wf["inputs"]
    assert {k: v["type"] for k, v in c4p["outputs"].items()} == \
        {k: v["type"] for k, v in wf["outputs"].items()}
    step = c4p["steps"]["design"]
    assert step["run"] == "design-from-records.cwl"
    assert step["in"] == {k: k for k in wf["inputs"]} and step["out"] == list(wf["outputs"])
    assert all(v["outputSource"] == "design/" + k for k, v in c4p["outputs"].items())
    assert c4p["hints"]["reana"]["compute_backend"] == "compute4punch"
    job = yaml.safe_load((ROOT / "workflows/cwl/c4p-job.yml").read_text())
    ref = yaml.safe_load((ROOT / "workflows/cwl/design-job.yml").read_text())
    assert job["spec"]["location"] == "workflows/cwl/c4p.cwl"
    job["spec"] = ref["spec"]
    assert job == ref
    spec = yaml.safe_load((ROOT / "reana-c4p.yaml").read_text())
    design = yaml.safe_load((ROOT / "reana-design.yaml").read_text())
    assert spec["workflow"] == {"type": "cwl", "file": "workflows/cwl/c4p.cwl"}
    assert spec["inputs"]["parameters"] == {"input": "workflows/cwl/c4p-job.yml"}
    assert spec["inputs"]["directories"] == design["inputs"]["directories"]
    assert spec["outputs"] == design["outputs"]
