# Phase 1: CWL at Parity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The whole GenToAna chain runs as hand-written CWL (generation, detector and generator stage-in, per-sample reconstruction, stage 1, shapes, stage 2, plots), every producing step writes its product's record with chained definitions, the recipe crate is generated from the CWL, and the serial, Snakemake and Yadage specs are gone.

**Architecture:** Analysis scripts take their inputs and outputs from environment variables set by the CWL tools, so tools need no `InitialWorkDirRequirement` layouts. A product travels as a **bundle directory** that holds its data files, its `.sample.json` (per-sample products) and its own record `record.json`; downstream steps read input records from the bundles, so chaining never depends on folder names. Three entry workflows share one `design.cwl`: `gentoana.cwl` (full chain: `generate.cwl` + generator stage-in of the backgrounds + `design.cwl`) and `design-from-records.cwl` (generator stage-in of every sample + `design.cwl`, the design loop's entry for phase 2).

**Tech Stack:** CWL v1.0, REANA CWL engine (cwltool 3.1.20210628163208), Key4hep via CVMFS + `ghcr.io/key4hep/key4hep-images/alma9:latest`, Python 3.9 stdlib scripts, pytest/uv, RO-Crate 1.2 records, Workflow RO-Crate 1.1 recipe.

**Spec:** `docs/superpowers/specs/2026-11-27-cwl-design-loop-design.md` (Phase 1). Earlier specs it builds on: `2026-11-26-pluggable-data-steps-design.md`, `2026-11-26-detector-swap-recipe-design.md`.

## Global Constraints

- Branch `cwl-design-loop`. No Co-Authored-By/Claude trailers; `git add` explicit paths only; never stage `pyproject.toml`, `.python-version`, `src/`, `.claude/`, `.superpowers/`.
- Every `uv run` uses `--no-project`. Full suite: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests -q` (urllib3 NotOpenSSLWarning is pre-existing noise).
- Scripts run inside workflow steps (`Analysis/ee/reana/*.py`, `Analysis/ee/analysis/*.py` except where they import FCCAnalyses/ROOT): stdlib only, Python 3.9, `from __future__ import annotations`.
- CWL: `cwlVersion: v1.0`; no `InitialWorkDirRequirement` and no `InlineJavascriptRequirement` in new tools unless a task says so; `EnvVarRequirement`, `ScatterFeatureRequirement`, `SubworkflowFeatureRequirement`, `StepInputExpressionRequirement`, `MultipleInputFeatureRequirement` allowed (all 100% on REANA's badges except step-input expressions which need JS — avoid them).
- Authority for `cwltool --validate`: `uvx --python 3.9 --with 'setuptools<81' --with rdflib==5.0.0 --with rdflib-jsonld==0.6.1 --from cwltool==3.1.20210628163208 cwltool --validate <file>`; second check with current cwltool: `uvx --python 3.12 --from cwltool cwltool --validate <file>`.
- Image `ghcr.io/key4hep/key4hep-images/alma9:latest`; Key4hep from CVMFS (`sw.hsf.org`, `fcc.cern.ch`) via `Analysis/ee/reana/k4env.sh <key4hep_release> ...`; default `key4hep_release` as in today's `workflows/cwl/gentoana-job.yml`.
- Records: identifiers, definitions, licence CC BY-SA 4.0, token rules (token only to https hosts in `S4P_TOKEN_HOSTS`, never in argv), the ZZ `basedOnVerified=false` marker, chained definitions (sorted input definition ids) — all unchanged from branch `reana`.
- Bundle layout (binding for every task): a per-sample bundle is a directory named `<sample>` containing the data files, `sample.json` (today's `.sample.json` content) and `record.json` (the product's record); a product bundle (stage 1, stage 2, plots, shapes) is a directory containing the output files and `record.json`. A record never lists `record.json` itself.
- Recipe crate ids keep today's scheme: steps `#step-<cwl step id>`, ports `#port-<cwl step id>-<cwl port id>`.
- Default detector: `Analysis/ee/detectors/IDEA/IDEA-ro-crate-metadata.json`; generator records `Analysis/ee/records/gen/<name>-ro-crate-metadata.json` (identifiers `fcc-tutorial:gen/<name>`).
- Do not submit runs to reana.cern.ch (the user does that); `reana-client validate` is allowed: `uvx --python 3.11 --with 'setuptools<81' --from reana-client==0.9.6 reana-client validate -f reana-cwl.yaml`.

## Review Focus

1. A bundle whose `record.json` is missing or does not describe the files next to it must fail the consuming step with a message naming the bundle, never silently produce a record without that input. Owned by Task 4 (`stage_out.py --input-bundle`).
2. The detector card used by reconstruction can only come from the staged detector record: no workflow or tool input names a card path, and the reco record's input records include the detector record actually staged. Owned by Task 5 (test on the CWL).
3. Analysis scripts with an env var unset must fail with a message naming the variable, not fall back to a fixed path (fixed-path fallbacks are how the old silent-default bugs happened). Owned by Task 2.
4. The generated recipe crate must change when a CWL step or port changes and must not change otherwise (regenerate-and-diff test; byte-stable output: sorted keys, fixed ordering). Owned by Task 7.
5. A ZZ reco product reconstructed in a CWL run still carries `basedOnVerified=false` and the note. Owned by Task 5 (local test of the reco record step with a ZZ bundle, no Key4hep needed: the record step runs on a fake reco file).

---

### Task 1: Bundles in stage_in.py and stage_out.py

**Files:**
- Modify: `Analysis/ee/reana/stage_in.py`, `Analysis/ee/reana/stage_out.py`, `Analysis/ee/reana/records.py` (only if a helper is needed)
- Test: `tests/test_stage_in.py`, `tests/test_stage_out.py`

**Interfaces:**
- Produces:
  - `stage_in.py --bundle REF DEST_DIR [--key record|gen] [--samples SAMPLES_JSON --sample NAME]`: stages the record `REF` into `DEST_DIR/` (files verified as today), writes `DEST_DIR/record.json` (a copy of the source record) and, when `--sample` is given, `DEST_DIR/sample.json` (today's `.sample.json` content, `crossSection` rules as `stage_sample`). `REF` may be a record path or URL (relative locations resolve as today).
  - `stage_in.stage_bundle(ref: str, base_dir: Path, dest: Path, sample: Optional[dict] = None) -> dict`.
  - `stage_out.py --input-bundle DIR` (repeatable): reads `DIR/record.json` as an input record (same effect as `--input-record DIR/record.json`), and fails (exit 1, message names `DIR`) if `record.json` is missing or if any file the record lists is absent from `DIR` or differs in sha256.
  - `stage_out.py --bundle-out DIR`: writes the new record to `DIR/record.json` and, for `--kind sample`, `DIR/sample.json`; the product files are the files in `DIR` other than `record.json`/`sample.json` (no positional FILEs needed with `--bundle-out`).
  - Existing flags keep working (no test weakened).

- [ ] **Step 1: Write the failing tests**
  - `test_stage_bundle_writes_record_and_sample_json`: a local record with one file → `DEST/<file>`, `DEST/record.json` (equal to the source record JSON), `DEST/sample.json` with `record` = source identifier.
  - `test_input_bundle_missing_record_fails`, `test_input_bundle_file_mismatch_fails`: exit 1, message contains the bundle path, no record written (Review Focus 1).
  - `test_bundle_out_writes_record_inside`: `--bundle-out D` with two data files in `D` → `D/record.json` lists exactly those two files (not itself, not `sample.json`).
  - `test_input_bundle_chains_definition`: two runs differing only in the input bundle's record definition → different output definition ids.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests/test_stage_in.py tests/test_stage_out.py -q`; expected FAIL.
- [ ] **Step 3: Implement** the interfaces; reuse `_stage_files`, `publish` internals; no duplication of the record-building path.
- [ ] **Step 4: Run** the full suite; expected PASS.
- [ ] **Step 5: Commit** "Stage records into bundles and record products inside them".

### Task 2: Explicit-I/O analysis scripts and the flavour-tagging model as a record

**Files:**
- Create: `Analysis/ee/analysis/stage1.py` (from `Analysis/ee/solutions/01_basic_selection.py`), `Analysis/ee/analysis/stage2.py` (from `solutions/02_selection_and_hist.py`), `Analysis/ee/analysis/plots.py` (from `Analysis/ee/03_plot.py`), `Analysis/ee/analysis/cut_vars.py` (from `Analysis/ee/plot_cut_vars.py`), `Analysis/ee/analysis/env.py` (shared env helper), `Analysis/ee/records/models/fccee_flavtagging_edm4hep_wc_v1-ro-crate-metadata.json`
- Move: `Analysis/ee/functions.h` → `Analysis/ee/analysis/functions.h`
- Delete: `Analysis/ee/01_basic_selection.py`, `Analysis/ee/02_selection_and_hist.py` (FILLME copies), `Analysis/ee/solutions/`, `Analysis/ee/03_plot.py`, `Analysis/ee/plot_cut_vars.py`
- Test: `tests/test_analysis_scripts.py`

**Interfaces:**
- Produces: environment variables read by the scripts (the CWL tools in Task 5 set them):
  - `ANA_SAMPLES_JSON` (path to `samples.json`), `ANA_INPUT_DIR`, `ANA_OUTPUT_DIR`, `ANA_SAMPLE_META_DIR` (directory with `<name>.sample.json` for cross sections; stage 2 reads it), `ANA_INCLUDE` (path to `functions.h`, stage 1), `ANA_FLAVTAG_JSON`, `ANA_FLAVTAG_ONNX` (stage 1; no download in the script any more).
  - `env.require(name: str) -> str` in `Analysis/ee/analysis/env.py`: returns the value or raises `SystemExit` with `"<name> is not set"`.
- The model record: identifier `fcc-tutorial:model/fccee_flavtagging_edm4hep_wc_v1`, location `https://fccsw.web.cern.ch/fccsw/testsamples/jet_flavour_tagging/winter2023/wc_pt_13_01_2022/`, files `fccee_flavtagging_edm4hep_wc_v1.json` and `.onnx` with measured sha256/size (download to the scratchpad, never into the repo), made with `make_record.py` (definition content `{"level": "model", ...}` of the builder's choice, documented in the record description).

- [ ] **Step 1: Write the failing tests** (no FCCAnalyses/ROOT locally: check the sources statically with `ast`)
  - `test_no_fixed_paths`: none of the four scripts contains the string literals `"outputs/`, `"./inputs/"`, `"inputs/`, `"samples.json"`, or `urllib.request`.
  - `test_env_names_used`: each script references exactly the env names listed above for it (stage1: SAMPLES_JSON, INPUT_DIR, OUTPUT_DIR, INCLUDE, FLAVTAG_JSON, FLAVTAG_ONNX; stage2: SAMPLES_JSON, INPUT_DIR, OUTPUT_DIR, SAMPLE_META_DIR; plots: SAMPLES_JSON, INPUT_DIR, OUTPUT_DIR; cut_vars: SAMPLES_JSON, INPUT_DIR, OUTPUT_DIR).
  - `test_env_require_names_variable` (Review Focus 3): `env.require("ANA_X")` with the variable unset raises `SystemExit` whose message contains `ANA_X`.
  - `test_physics_unchanged`: the selection constants and variable lists in `stage2.py`/`plots.py` equal those in the deleted originals (compare against `git show 919d606:<old path>` parsed with `ast`).
  - `test_model_record_loads`: loads with ro-crate-py; two files; sha256 present.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with rocrate pytest tests/test_analysis_scripts.py -q`; expected FAIL.
- [ ] **Step 3: Implement**: copy, replace paths by `env.require(...)`, keep physics identical; scripts import `env` from their own directory (`sys.path` insert of `os.path.dirname(__file__)` if FCCAnalyses loads them by path). Write the model record.
- [ ] **Step 4: Run** the full suite. Tests that referenced the deleted paths (`tests/test_specs.py`, serial-spec tests) may fail here; leave them for Task 8 only if they test the serial specs; fix any other reference now.
- [ ] **Step 5: Commit** "Give the analysis scripts explicit inputs and outputs; record the tagging model".

### Task 3: Generated recipe crate reader (recipe.py on the generated crate)

**Files:**
- Modify: `Analysis/ee/reana/recipe.py`
- Test: `tests/test_recipe.py`

**Interfaces:**
- Consumes: the crate format produced by Task 7 (same as today's: `HowToStep` `#step-<id>`, `FormalParameter` `#port-<step>-<port>` with `additionalType` `Dataset`/`File`/`PropertyValue`, `ParameterConnection`s).
- Produces: `recipe.load(path) -> Recipe` unchanged in signature; `Port.kind` now one of `"sample"` (per-sample bundle array), `"product"` (bundle), `"record"` (a record `File`), `"file"` (a plain data `File` that is neither a bundle nor a record, e.g. the detector card), `"parameter"`; `Port.layout` dropped (no `valuePattern`). `stage_out.check_port` (Task 4) uses `kind`.

- [ ] **Step 1: Write the failing tests** on a small hand-written fixture crate in `tests/fixtures/recipe-mini.json` (two steps, one connection, a sample port and a parameter): kinds parsed; validation errors as today (dangling connection etc. keep passing).
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**: read `kind` from a `PropertyValue` `additionalProperty` named `bundleKind` on each `FormalParameter` (Task 7 writes it); keep load-time validation.
- [ ] **Step 4: Run** `tests/test_recipe.py`; tests depending on the old hand-written crate are rewritten against the fixture (no weakened validation tests).
- [ ] **Step 5: Commit** "Read bundle kinds from the recipe crate".

### Task 4: stage_out port checks on bundles

**Files:**
- Modify: `Analysis/ee/reana/stage_out.py`
- Test: `tests/test_stage_out.py`

**Interfaces:**
- Consumes: Task 1 flags, Task 3 `Port.kind`.
- Produces: `--recipe/--step/--port` check: the port must be an output of the step; for kind `sample` the `--bundle-out` directory must contain at least one data file and `sample.json`; for `product` at least one data file; kinds `file`/`record` are not recorded by stage_out (refuse with a message naming step and port); failures exit 1 naming step and port (as today). `--spec` is the CWL entry file path; `ControlAction.instrument` = `<repo blob URL>/<commit>/recipe/ro-crate-metadata.json#step-<step>` (unchanged form).

- [ ] **Step 1: Write the failing tests**: `test_bundle_port_mismatch_fails` (empty bundle → exit 1, names step and port); `test_sample_bundle_requires_sample_json`; `test_product_bundle_ok` using the Task 3 fixture crate.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**; remove the old layout-string matching.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Check bundle outputs against the recipe's port kinds".

### Task 5: CWL tools and design.cwl

**Files:**
- Create: `workflows/cwl/tools/stage-in-bundle.cwl`, `workflows/cwl/tools/stage-in-detector.cwl`, `workflows/cwl/tools/reco.cwl`, `workflows/cwl/tools/stage1.cwl`, `workflows/cwl/tools/cut-variable-shapes.cwl`, `workflows/cwl/tools/stage2.cwl`, `workflows/cwl/tools/plots.cwl`, `workflows/cwl/design.cwl`
- Test: `tests/test_cwl.py`

**Interfaces:**
- Consumes: Task 1 (`stage_in.py --bundle`, `stage_out.py --input-bundle/--bundle-out`), Task 2 (env names, script paths), Task 4 (port checks).
- Produces:
  - `design.cwl` inputs: `gen_samples: Directory[]` (per-sample bundles), `detector_record: File`, `model_record: File`, `samples_json: File`, `tools: Directory` (= `Analysis/ee/reana`), `analysis: Directory` (= `Analysis/ee/analysis`), `reco_steering: File` (= `Sim/ee/reana/delphes_reco.py`), `key4hep_release: string`, `ncpus: int` (the job file gives an int; document in `reana-design.yaml` that `-p ncpus=` overrides arrive as strings and are not supported for this input), `stage_out_url: string` (default `""`), `git_commit: string` (default `""`).
  - `design.cwl` outputs: `reco_samples: Directory[]`, `stage1: Directory`, `shapes: Directory`, `stage2: Directory`, `plots: Directory` (each a bundle with `record.json`).
  - Steps (ids are the recipe step ids): `stage-in-detector` (→ `card: File`, `output_settings: File`, `record: File`), `stage-in-model` (stage-in-bundle tool on `model_record` → `model: Directory`), `reco` (scatter over `gen_samples` → `reco_samples`), `stage1`, `cut-variable-shapes`, `stage2`, `plots`.
  - Each producing tool runs its program, then `python3 $(inputs.tools.path)/stage_out.py --recipe <recipe> --step <id> --port <port> --bundle-out <out> --input-bundle ... --spec workflows/cwl/gentoana.cwl ...` with the same `--param`/`--definition-file` content as today's serial steps (definition files now the new script paths). The recipe crate path is a tool input `recipe: File` (Task 7 generates it; until then tests validate structure only).

- [ ] **Step 1: Write the failing tests** (`tests/test_cwl.py`, pyyaml + cwltool via subprocess):
  - `test_design_validates`: both cwltool versions from Global Constraints `--validate workflows/cwl/design.cwl` exit 0 (skip with a clear reason if `uvx` is unavailable).
  - `test_no_card_inputs` (Review Focus 2): no input of `design.cwl` or of `tools/reco.cwl` has a name or `doc` mentioning `card`/`.tcl` except `reco.cwl`'s `card`/`output_settings`, which in `design.cwl` are connected only from `stage-in-detector`'s outputs.
  - `test_reco_records_detector`: `tools/reco.cwl`'s stage_out command line includes `--input-record` of the staged detector record and `--input-bundle` of the gen bundle.
  - `test_no_initial_workdir`: no tool uses `InitialWorkDirRequirement` or `InlineJavascriptRequirement`.
  - `test_zz_marker_through_reco_record_step` (Review Focus 5): run `stage_out.py` exactly as `reco.cwl`'s record command would (args assembled from the tool's `arguments` with the inputs substituted by the test) on a ZZ gen bundle staged from the committed gen record and a fake reco file, with `--recipe` pointing at a fixture crate `tests/fixtures/recipe-design.json` that has the `reco` step and its ports (Task 7's generated crate does not exist yet) → the record has `basedOnVerified` false and the note.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests/test_cwl.py -q`; expected FAIL.
- [ ] **Step 3: Implement** the tools and `design.cwl`. Reconstruction: `k4env.sh <release> k4run <steering> --EventDataSvc.input=<gen file> --OutputWriter.filename=<out>/<sample>.edm4hep.root --k4SimDelphesAlg.DelphesCard=<card> --k4SimDelphesAlg.DelphesOutputSettings=<settings>`, then the record step; the gen file is the single `*.edm4hep.root` in the gen bundle (resolved in a `bash -c` wrapper using `$1`-style arguments, as the existing tools do, no JS). REANA memory hints as today (`reana: kubernetes_memory_limit` 4Gi, stage1 8Gi).
- [ ] **Step 4: Run** the full suite and both `--validate` commands.
- [ ] **Step 5: Commit** "Add the design workflow and its tools".

### Task 6: generate.cwl, the entry workflows and reana-cwl.yaml

**Files:**
- Create: `workflows/cwl/generate.cwl`, `workflows/cwl/tools/gen-whizard.cwl`, `workflows/cwl/tools/gen-pythia.cwl`, `workflows/cwl/gentoana.cwl` (replace), `workflows/cwl/design-from-records.cwl`, `workflows/cwl/gentoana-job.yml` (replace), `workflows/cwl/design-job.yml`, `reana-design.yaml`
- Modify: `reana-cwl.yaml`
- Delete: `workflows/cwl/steps/`, `workflows/cwl/gentoana-c4p.cwl`, `reana-cwl-c4p.yaml`
- Test: `tests/test_cwl.py`

**Interfaces:**
- Consumes: Task 5 `design.cwl`, Task 1 `stage_in.py --bundle`.
- Produces:
  - `generate.cwl`: inputs `whizard_card`, `pythia_steering`, `pythia_card`, `whizard_seed: int`, `pythia_seed: int`, `samples_json`, `tools`, `key4hep_release`, `stage_out_url`, `git_commit`, `recipe`; output `signal: Directory` (gen bundle with `record.json`, `sample.json`, the `.gen.edm4hep.root`), plus `whizard_log: File`.
  - `gentoana.cwl`: `generate` → signal bundle; `stage-in-gen` (scatter `stage-in-bundle.cwl` with `--key gen` over `background_gen_records: File[]`) → background bundles; `design` (subworkflow) on `[signal] + backgrounds` (`MultipleInputFeatureRequirement`, `linkMerge: merge_flattened`).
  - `design-from-records.cwl`: `stage-in-gen` over `gen_records: File[]` (all three samples) → `design`.
  - `reana-cwl.yaml` runs `gentoana.cwl` with `gentoana-job.yml`; `reana-design.yaml` runs `design-from-records.cwl` with `design-job.yml` (default detector IDEA); both upload `Analysis/ee/reana`, `Analysis/ee/analysis`, `Analysis/ee/records`, `Analysis/ee/detectors`, `Gen/ee`, `Sim/ee/reana`, `recipe`, `workflows/cwl`, `Analysis/ee/samples.json`.

- [ ] **Step 1: Write the failing tests**: `test_entry_workflows_validate` (both cwltool versions, `gentoana.cwl` and `design-from-records.cwl`); `test_job_files_complete` (every required input of each entry workflow is in its job file; every File/Directory location exists in the repo); `test_reana_specs_validate` (`reana-client validate` on both specs, skip with reason if unavailable); `test_backgrounds_from_generator_level` (`gentoana.cwl`'s `background_gen_records` in the job file are exactly the gen records of the samples.json backgrounds).
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**. Seeds and WHIZARD/Pythia commands as today's serial `gen-whizard`/`gen-pythia`; the generator record as today's (`--source-key gen`, definition files `Gen/ee/mumuH.sin`, `mumuH_Hbb.cmd`, `pythia_gen.py`).
- [ ] **Step 4: Run** the full suite, both validators, `reana-client validate -f reana-cwl.yaml` and `-f reana-design.yaml`; save outputs to `docs/superpowers/evaluations/phase1/validate.txt`.
- [ ] **Step 5: Commit** "Add generation and the entry workflows".

### Task 7: Generate the recipe crate from the CWL

**Files:**
- Create: `tools/make_recipe.py`, `recipe/ro-crate-metadata.json` (regenerated, replaces the hand-written one)
- Test: `tests/test_recipe_generated.py`

**Interfaces:**
- Consumes: the packed CWL (`cwltool --pack workflows/cwl/gentoana.cwl`, current cwltool) — parse the packed JSON with the stdlib; Task 3 reader.
- Produces: `python3 tools/make_recipe.py --packed PACKED.json --out recipe/ro-crate-metadata.json` and a convenience mode `--cwl workflows/cwl/gentoana.cwl` that runs the pack itself. Crate: Workflow RO-Crate 1.1, `mainEntity` `workflows/cwl/gentoana.cwl` (`File`/`SoftwareSourceCode`/`ComputationalWorkflow`, `programmingLanguage` CWL), one `HowToStep` per step of every (sub)workflow (ids `#step-<step id>`; ids are unique across `generate`, `design`, `gentoana`, `design-from-records` — the generator fails on a clash), `FormalParameter`s per step input/output (`#port-<step>-<port>`, `additionalType` from the CWL type, `additionalProperty` `bundleKind`: `sample` for `Directory[]` bundles and per-sample scattered outputs, `product` for `Directory`, `record` for record `File`s, `file` for other `File`s, `parameter` for scalars), `ParameterConnection`s from CWL `source` fields, `hasPart` = the tool files and the scripts each tool's `doc` names. Licence and profile entities as today (Task 8 of the previous plan: `conformance` tests keep passing). Output byte-stable (sorted keys, steps in workflow order, indent 2).

- [ ] **Step 1: Write the failing tests**: `test_recipe_is_generated` (regenerate into tmp, byte-equal to the committed file) (Review Focus 4); `test_recipe_changes_with_cwl` (pack a tmp copy of the CWL with one extra output port → the regenerated crate differs exactly by that port); `test_recipe_loads` (Task 3 `recipe.load` accepts it; `downstream(["reco"])` = `["reco", "stage1", "cut-variable-shapes", "stage2", "plots"]` in workflow order); `tests/test_conformance.py` keeps passing on the generated crate.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**; wire the generated `recipe/ro-crate-metadata.json` as the `recipe` input in both job files.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Generate the recipe crate from the CWL".

### Task 8: Remove the old specs and their tooling; documentation

**Files:**
- Delete: `reana.yaml`, `reana-c4p.yaml`, `reana-from-reco.yaml`, `reana-snakemake.yaml`, `reana-snakemake-c4p.yaml`, `reana-yadage.yaml`, `reana-yadage-c4p.yaml`, `Analysis/ee/reana.yaml`, `workflows/snakemake/`, `workflows/yadage/`, `run_local.py`, `Analysis/ee/reana/plan.py`, `Sim/ee/delphes_mumuH_IDEA.py` and `Sim/ee/solutions/delphes_IDEA_mumuH_baseline.py` if nothing references them, tests for removed code (`tests/test_run_local.py`, `tests/test_plan.py`, serial parts of `tests/test_specs.py`)
- Modify: `REANA.md` (rewrite for the CWL workflows: entry points, bundles, records, recipe generation, the design-loop entry, what was removed and why), `README.md` (short pointer), `docs/superpowers/evaluations/2026-11-26-detector-swap.md` (one note at the top that the serial specs it evaluates were removed in phase 1)
- Test: full suite

- [ ] **Step 1:** grep the repo (excluding `docs/superpowers/` history and `.superpowers/`) for every deleted path; each remaining reference is fixed or deleted.
- [ ] **Step 2:** Run the full suite, both validators on the three entry/sub workflows, `reana-client validate` on both specs; expected PASS.
- [ ] **Step 3:** Local partial run without Key4hep: `cwltool --no-container` is not possible for Key4hep steps; instead run the non-Key4hep tools directly (`stage-in-bundle.cwl` on the three gen records and on the model record; `stage-in-detector.cwl` on IDEA) with current cwltool `--no-container` (network needed), and save the outputs listing to `docs/superpowers/evaluations/phase1/local-run.txt`. State in REANA.md that the Key4hep steps were validated, not executed, and that the user's first `reana-client run -f reana-cwl.yaml` is their first execution.
- [ ] **Step 4: Commit** "Remove the serial, Snakemake and Yadage specs; document the CWL workflows".

## Not covered here

Parametric detectors, tracking performance, the driver (phase 2); run-crate assembly, comparison, restart planning (phase 3); REANA change requests (phase 4); Compute4PUNCH.
