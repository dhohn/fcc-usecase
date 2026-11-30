# Detector Swap Recipe Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A user can bring a detector (as a record), get a plan for which steps of the serial recipe re-run and which products are reused, and run reconstruction onward for all samples, with every product recorded and every step described.

**Architecture:** Detectors and generator-level samples become records like the existing reco records; stage-in learns to stage any record (including ones whose files sit next to the record). A hand-maintained recipe crate (`recipe/ro-crate-metadata.json`) describes the serial steps and their ports; `stage_out.py` becomes the per-step record writer (upload optional) that checks outputs against the step's ports and chains definitions through input records. `plan.py` reads recipe + records and prints what a restart needs; `reana-from-reco.yaml` is the restart a detector change implies.

**Tech Stack:** Python 3.9 stdlib (scripts), pytest/uv (tests), REANA 0.9 serial, Key4hep `k4run` + `k4SimDelphesAlg`, RO-Crate 1.2, Workflow RO-Crate / Workflow Run Crate vocabulary, `roc-validator` (tests only).

**Spec:** `docs/superpowers/specs/2026-11-26-detector-swap-recipe-design.md` (builds on `2026-11-26-pluggable-data-steps-design.md`).

## Global Constraints

- Scripts in `Analysis/ee/reana/`: stdlib only, Python 3.9, `from __future__ import annotations`.
- Every `uv run` uses `--no-project` (untracked `pyproject.toml` from `uv init` requires Python >=3.14; never stage `pyproject.toml`, `.python-version`, `src/`, `.claude/`). Full suite: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests -q`.
- Student files untouched: `Analysis/ee/0*_*.py` (top level), `Analysis/ee/*.md`, `Analysis/ee/plot_cut_vars.py`, `Sim/ee/delphes_mumuH_IDEA.py`, `Sim/ee/solutions/*` (variants are read, never edited).
- Identifiers `fcc-tutorial:<name>` (source records), `fcc-tutorial:<name>/<run-id>` (records written by a run); root `@id` = identifier; File `@id` absolute URL (or `#name` when there is no location).
- Definition id `fcc-tutorial:def/<name>-<first 12 hex of sha256(canonical JSON)>` (existing `records.definition_id`).
- Token rules unchanged: token only to https hosts in `S4P_TOKEN_HOSTS`; never in argv (rulings R12–R14).
- Serial specs: `$$` for shell, `${param}` for REANA parameters; `reana.yaml` and `reana-c4p.yaml` change together.
- New REANA parameter: `detector_record`, default `Analysis/ee/detectors/IDEA/IDEA-ro-crate-metadata.json`.
- The default run (`reana.yaml` without parameters) keeps today's physics: IDEA card and output settings byte-identical, backgrounds staged in at reconstruction level.
- ZZ: generator record `p8_ee_ZZ_mumu_ecm240`; the link from `p8_ee_ZZ_mumubb_ecm240` (reco) to it is **unverified, to be verified later**, and says so in the record.
- No Co-Authored-By trailers; stage explicit paths only.

## Review Focus

1. A detector record whose relative location or file name points outside its own directory (`../`, absolute) must be refused before anything is copied. Owned by Task 1.
2. A detector record loaded from a URL with a relative location resolves against the record's URL, and token rules still apply to it. Owned by Task 1.
3. The default detector record's card and output settings are byte-identical to `Sim/ee/solutions/delphes_card_IDEA.tcl` and `Sim/ee/edm4hep_IDEA.tcl`, so the default run's physics does not change. Owned by Task 3.
4. Chained definitions do not depend on the order input records are given in, and a different detector changes the reco definition while the generator definition stays the same. Owned by Task 6.
5. A step whose outputs do not match its declared ports (missing per-sample `.sample.json`, empty sample directory) fails the record writer with a message naming the step and the port, instead of writing a record. Owned by Task 6.

---

### Task 1: Stage in any record, including files next to the record

**Files:**
- Modify: `Analysis/ee/reana/records.py`, `Analysis/ee/reana/stage_in.py`
- Test: `tests/test_records.py`, `tests/test_stage_in.py`

**Interfaces:**
- Produces:
  - `records.absolute_locations(doc: dict, ref: str, base_dir: Path) -> List[Location]` — a location whose `base_url` is relative (e.g. `./`) is resolved against the record's own location: a directory path when `ref` is a path, `urllib.parse.urljoin` when `ref` is an https URL; absolute locations are returned unchanged.
  - `stage_in.fetch` accepts a local directory location (copy, then the same size/sha256 check and `.part` + `os.replace`).
  - `stage_in.stage_record(ref: str, base_dir: Path, dest: Path) -> dict` — stages every file of the record into `dest/`, returns the record.
  - `stage_in.stage_sample(..., key: str = "record")` — `key` names the `samples.json` field to follow (`"record"` or `"gen"`); `.sample.json` keeps its keys; `crossSection` is taken from the followed record when present, else from the sample's `"record"` record.
  - CLI additions: `stage_in.py --record REF DEST` and `stage_in.py --key gen ...`.

- [ ] **Step 1: Write the failing tests**
  - `test_relative_location_resolves_next_to_record`: a record at `tmp/det/d-ro-crate-metadata.json` with location `./` and file `card.tcl` (next to it) → `stage_record` copies `card.tcl` into `dest/`, verified.
  - `test_relative_location_resolves_against_url`: record served by the test HTTP server at `/det/d-ro-crate-metadata.json`, location `./` → file fetched from `/det/card.tcl`.
  - `test_relative_location_escaping_refused`: location `../` or file name `../x` → `StageInError`, nothing written (Review Focus 1).
  - `test_relative_location_on_url_obeys_token_hosts`: token location resolved from a relative `./` on a host not in `S4P_TOKEN_HOSTS` → no Authorization sent (Review Focus 2).
  - `test_key_gen_follows_gen_record`: `samples.json` entry with `record` and `gen` → `--key gen` stages the gen record's files under `dest/<name>/`, `.sample.json` `record` = gen identifier, `crossSection` from the reco record when the gen record has none.
  - `test_record_without_location_fails_clearly`: record with files but no location → message contains the identifier and "no location".
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest pytest tests/test_stage_in.py tests/test_records.py -q`; expected FAIL.
- [ ] **Step 3: Implement** the interfaces above. Relative-location resolution happens only in `records.absolute_locations`; `stage_sample` and `stage_record` both use it.
- [ ] **Step 4: Run** the full suite; expected PASS.
- [ ] **Step 5: Commit** "Stage in any record, including files next to it".

### Task 2: Generator-level records and their links

**Files:**
- Create: `Analysis/ee/records/gen/{wzp8_ee_mumuH_Hbb_ecm240,p8_ee_WW_mumu_ecm240,p8_ee_ZZ_mumu_ecm240}-ro-crate-metadata.json`
- Modify: `Analysis/ee/records/*-ro-crate-metadata.json` (the three reco records), `Analysis/ee/samples.json`, `Analysis/ee/reana/make_record.py`
- Test: `tests/test_make_record.py`, `tests/test_samples_records.py` (new)

**Interfaces:**
- Consumes: `make_record.py`, `records.build_record(..., based_on=...)`.
- Produces: `samples.json` entries gain `"gen": "records/gen/<gen name>-ro-crate-metadata.json"` (ZZ_mumubb → `p8_ee_ZZ_mumu_ecm240`); `make_record.py --based-on IDENT` (repeatable) and `--prop`-style unverified marking `basedOnVerified=false`, `basedOnNote=TEXT`.

- [ ] **Step 1: Write the failing tests**
  - `test_make_record_based_on`: `--based-on fcc-tutorial:g` → `records.based_on(doc) == ["fcc-tutorial:g"]`.
  - `test_every_sample_has_gen_record` (`tests/test_samples_records.py`): every `samples.json` entry has `gen`; the file exists; the reco record's `based_on` contains the gen record's identifier.
  - `test_zz_link_marked_unverified`: the `p8_ee_ZZ_mumubb_ecm240` reco record has `physics()["basedOnVerified"] is False` and a non-empty `basedOnNote`; the other two reco records have no `basedOnVerified`.
- [ ] **Step 2: Run** the two test files; expected FAIL.
- [ ] **Step 3: Implement** `--based-on` in `make_record.py`.
- [ ] **Step 4: Measure** the three files from `https://fccsw.web.cern.ch/tutorials/gen-to-ana/bnl-cern-2026/gen/<name>/<name>.edm4hep.root` (download to scratch, outside the repo): sha256, size, `events` entries via `uv run --no-project --with uproot python -c ...`. Compare the signal and WW event counts with their reco records' `numberOfEvents` (10000) and report the result.
- [ ] **Step 5: Write the gen records** with `make_record.py`: location = that HTTPS directory; `--prop ecm=240 numberOfEvents=<measured>`, `crossSection` for signal (`3.940e-3`) and WW (`0.25792`) only; `--def reaction=... --def ecm=240 --def level=generator`; ZZ_mumu `reaction` `E+ E- --> Z0 Z0, Z0 --> MU+ MU-`; descriptions say "generator-level sample from the tutorial area"; the ZZ description says its cross section is not recorded.
- [ ] **Step 6: Regenerate the three reco records** through the accessors (as done for the identifier change), adding `based_on` = gen identifier; ZZ additionally `basedOnVerified=false`, `basedOnNote="Assumed to be p8_ee_ZZ_mumu_ecm240 with a Z->bb requirement; not verified."`. Definitions unchanged (assert). Update `samples.json` (`gen` fields, `_doc`).
- [ ] **Step 7: Run** the full suite; load all six records with ro-crate-py; `python3 Analysis/ee/reana/record_graph.py Analysis/ee/records Analysis/ee/records/gen` shows each reco → gen edge.
- [ ] **Step 8: Commit** "Add generator-level records and link the reco records to them".

### Task 3: Detector records

**Files:**
- Create: `Analysis/ee/detectors/<det>/` for `IDEA`, `IDEA_B05`, `IDEA_nTrackHits25`, `IDEA_Gas3_TimeSmear100ps`, `IDEA_removedInnerVTXLayer`, `IDEA_allMuons`, each holding `delphes_card.tcl`, `output_settings.tcl` (copies) and `<det>-ro-crate-metadata.json`
- Create: `Analysis/ee/reana/make_detector.py`
- Test: `tests/test_detectors.py`

**Interfaces:**
- Produces: CLI `make_detector.py --name DET --card PATH --output-settings PATH --description TEXT DEST_DIR` — copies both files into `DEST_DIR` as `delphes_card.tcl` / `output_settings.tcl`, writes `DEST_DIR/<DET>-ro-crate-metadata.json` with location `./`, identifier `fcc-tutorial:detector/<DET>`, physics `{"detector": DET}`, definition content `{"level": "detector", "files": {"delphes_card.tcl": sha, "output_settings.tcl": sha}}`, keyword none. Detector record ref used everywhere: path to that JSON.

- [ ] **Step 1: Write the failing tests**
  - `test_make_detector_roundtrip`: tmp card/settings → record loads, `stage_record` reproduces both files.
  - `test_default_detector_matches_current_idea_files` (Review Focus 3): sha256 of `Analysis/ee/detectors/IDEA/delphes_card.tcl` == `Sim/ee/solutions/delphes_card_IDEA.tcl` and `output_settings.tcl` == `Sim/ee/edm4hep_IDEA.tcl`.
  - `test_variants_differ_only_where_expected`: each variant's card == its `Sim/ee/solutions/delphes_card_IDEA_<v>.tcl`; output settings == `Sim/ee/edm4hep_IDEA.tcl` except `IDEA_allMuons` == `Sim/ee/solutions/edm4hep_IDEA_allMuons.tcl`.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** `make_detector.py`; check whether any card `source`s or includes other files (grep `source`/`include`) and, if so, copy those too and list them in the definition.
- [ ] **Step 4: Generate** the six detector directories with it.
- [ ] **Step 5: Run** the full suite and the ro-crate-py load for the six records; commit "Publish the repo's detectors as records".

### Task 4: Per-sample reconstruction with a detector record (default run unchanged)

**Files:**
- Create: `Sim/ee/reana/delphes_reco.py` (generic k4run steering)
- Modify: `reana.yaml`, `reana-c4p.yaml` (`sim-delphes`, parameters, `inputs`)
- Test: `tests/test_specs.py` (new; YAML-level checks)

**Interfaces:**
- Produces: `k4run Sim/ee/reana/delphes_reco.py --input GEN_FILE --output RECO_FILE --card CARD --output-settings SETTINGS` (argument mechanism is the builder's choice, e.g. k4run's `--k4SimDelphesAlg.DelphesCard=`/`--EventDataSvc.input=`/`--OutputWriter.filename=` options or a small argparse before `ApplicationMgr`; record the choice in the file header). Same algorithms and `PodioInput` collections as `delphes_IDEA_mumuH_baseline.py`.
- `sim-delphes` in the serial specs: `stage_in.py --record ${detector_record} work/detector`, then for the signal: k4run `delphes_reco.py` on `work/gen/<signal>.gen.edm4hep.root` → `Analysis/ee/inputs/<signal>/<signal>.edm4hep.root`, then `stage_in.py --metadata-only` as today.

- [ ] **Step 1: Write the failing tests** in `tests/test_specs.py` (load YAML with pyyaml):
  - `test_detector_record_parameter`: both specs have `detector_record` with the default from Global Constraints; `inputs.directories` include `Analysis/ee/detectors`.
  - `test_sim_delphes_uses_generic_steering`: the `sim-delphes` commands reference `Sim/ee/reana/delphes_reco.py` and `${detector_record}`, and no longer `delphes_IDEA_mumuH_baseline.py`.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with pyyaml pytest tests/test_specs.py -q`; expected FAIL.
- [ ] **Step 3: Implement** `delphes_reco.py` and the spec edits.
- [ ] **Step 4: Verify**: full suite; `uv run --no-project --with pyyaml python run_local.py --dry-run` shows the detector stage-in and the new k4run line with substituted paths; `uvx --python 3.11 --with 'setuptools<81' --from reana-client==0.9.6 reana-client validate -f reana.yaml` and `-f reana-c4p.yaml` valid.
- [ ] **Step 5: Commit** "Reconstruct with a detector record and a generic steering file".

### Task 5: The recipe crate

**Files:**
- Create: `recipe/ro-crate-metadata.json`, `Analysis/ee/reana/recipe.py`
- Test: `tests/test_recipe.py`

**Interfaces:**
- Recipe crate (Workflow RO-Crate): root `conformsTo` `https://w3id.org/workflowhub/workflow-ro-crate/1.0` (check the current version), `mainEntity` = `reana.yaml` as `["File","SoftwareSourceCode","ComputationalWorkflow"]` with `step` → one `HowToStep` per `reana.yaml` step (`@id` `#step-<name>`, `name` = the REANA step name, `position`), each with `input`/`output` → `FormalParameter`s (`@id` `#port-<step>-<port>`, `name`, `additionalType` `Dataset` or `PropertyValue`, `description` stating the layout, e.g. `inputs/<name>/ + inputs/<name>.sample.json`, and `valuePattern`-style layout field of the builder's choice), and `hasPart` → `File` entities for the files that define the step (repo-relative ids). Connections between steps as `ParameterConnection` (`sourceParameter`, `targetParameter`). Ports for `sim-delphes`: inputs `gen-samples`, `detector`; output `reco-samples`. `stage-in-backgrounds` output `reco-samples` (same layout). `stage1` input `reco-samples`.
- `recipe.load(path: Path = "recipe/ro-crate-metadata.json") -> Recipe`; `Recipe.steps() -> List[Step]`; `Step(name: str, inputs: List[Port], outputs: List[Port], files: List[str], parameters: List[str])`; `Port(id: str, name: str, kind: str, layout: str)`; `Recipe.downstream(step_names: List[str]) -> List[str]` (steps reachable through connections, in recipe order); `Recipe.consumers(port_id) -> List[str]`.

- [ ] **Step 1: Write the failing tests**
  - `test_recipe_matches_reana_yaml`: the recipe's step names equal `reana.yaml`'s step names in order (drift check, anti-goal).
  - `test_defining_files_exist`: every `hasPart` file path exists in the repo.
  - `test_downstream_of_sim_delphes`: `downstream(["sim-delphes"]) == ["sim-delphes", "stage1", "cut-variable-shapes", "stage2", "plots", "stage-out"]` (adjust only if `reana.yaml`'s order differs; the assertion must not include `gen-whizard`, `gen-pythia`).
  - `test_recipe_loads_in_rocrate_py`: loads unmodified.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** the crate (hand-written JSON) and `recipe.py`.
- [ ] **Step 4: Run** full suite; commit "Describe the serial recipe as a Workflow RO-Crate".

### Task 6: Every step records its products; chained definitions; port checks

**Files:**
- Modify: `Analysis/ee/reana/stage_out.py`, `Analysis/ee/reana/records.py`, `reana.yaml`, `reana-c4p.yaml`, `run_local.py` (only if needed for `records-out`)
- Test: `tests/test_stage_out.py`, `tests/test_specs.py`

**Interfaces:**
- Consumes: `recipe.load`, `Step`, `Port` (Task 5); `stage_in.stage_record` (Task 1).
- Produces (`stage_out.py` CLI changes):
  - `--url` may be empty: no upload, no token needed, record without locations, run id still applies.
  - `--recipe PATH --step NAME --port PORT_NAME`: the step must exist and have that output port; the given files must match the port's layout, else exit 1 naming step and port (Review Focus 5).
  - `--input-record REF` (repeatable): input product records (generator record, detector record, upstream product records). Definition content gains `"step": NAME` and `"inputs": sorted list of the input records' definition ids` (Review Focus 4); `isBasedOn` = their identifiers.
  - `--kind sample|product`: `sample` (per-sample products) keeps today's behaviour (physics copied per R3 from the `samples.json` record, writes the record and also `--sample-json-out PATH` in the `.sample.json` format with the new product's identifier and definition); `product` (analysis outputs) has no physics and takes `--name` freely (`stage1-ntuples`, `stage2-histograms`, `plots`).
  - The `CreateAction` links to its step: a `ControlAction` with `instrument` = the recipe's `HowToStep` (`<recipe path or URL at commit>#step-<name>`) and `object` = the `CreateAction`, as in Provenance Run Crate.
- Specs: each producing step ends with its `stage_out.py` call (`--url "${stage_out_url}"`): `gen-pythia` (signal gen product, input records none), `sim-delphes` (signal reco, inputs: gen product record + `${detector_record}`), `stage1` (`stage1-ntuples`, inputs: the three reco records — the signal's new one and the two staged-in background records), `stage2` (`stage2-histograms`), `plots` (`plots`). The separate `stage-out` step is removed; `records-out` stays an output directory.

- [ ] **Step 1: Write the failing tests**
  - `test_definition_chains_through_inputs`: same step/files/params, inputs `[A, B]` vs `[B, A]` → same id; detector input `D1` vs `D2` → different ids (Review Focus 4).
  - `test_gen_definition_unaffected_by_detector`: a gen product recorded without detector input has the same definition in two runs that use different detectors.
  - `test_port_mismatch_fails`: `--kind sample` with an empty file list or a missing `.sample.json` for the port `reco-samples` → exit 1, message contains `sim-delphes` and `reco-samples`, no record written (Review Focus 5).
  - `test_record_without_upload`: empty `--url`, no `S4P_TOKEN` → record written, `locations == []`, no HTTP request.
  - `test_control_action_links_step`: record has a `ControlAction` whose `instrument` ends with `#step-sim-delphes`.
  - `test_each_producing_step_records` (`tests/test_specs.py`): `gen-pythia`, `sim-delphes`, `stage1`, `stage2`, `plots` each contain a `stage_out.py` call with `--recipe` and their own `--step`; no step named `stage-out` remains; the recipe (Task 5) is updated to match, `test_recipe_matches_reana_yaml` still passes, and `test_downstream_of_sim_delphes` drops `stage-out` from its expected list.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**. Keep existing stage-out tests green except where the CLI change requires updating them (no weakened assertions).
- [ ] **Step 4: Verify** full suite, dry-run (every producing step shows its record call; with `stage_out_url` empty no upload), `reana-client validate` both specs.
- [ ] **Step 5: Commit** "Record the products of every step with chained definitions".

### Task 7: Plan check and the restart spec

**Files:**
- Create: `Analysis/ee/reana/plan.py`, `reana-from-reco.yaml`
- Test: `tests/test_plan.py`

**Interfaces:**
- Consumes: `recipe.load`, `Recipe.downstream`, records accessors.
- Produces: CLI `plan.py --recipe recipe/ro-crate-metadata.json --records DIR... --change PORT=REF` (repeatable; e.g. `detector=Analysis/ee/detectors/IDEA_B05/IDEA_B05-ro-crate-metadata.json`) → prints, as JSON with `--json` or text by default: `rerun` (step names in order), `stage_in` (port → record identifiers to stage in for the first re-run step's other inputs), `unchanged` (steps whose products are reused). Function `plan(recipe: Recipe, records: List[dict], changes: Dict[str, str]) -> Dict[str, list]`.
- `reana-from-reco.yaml`: what a restart at `sim-delphes` is. Steps: stage-in generator samples for **all** samples (`stage_in.py --key gen`), stage-in detector (`${detector_record}`), `sim-delphes` for every sample with `delphes_reco.py` and record writing, then `stage1`, `cut-variable-shapes`, `stage2`, `plots` as in `reana.yaml`. Same parameters as `reana.yaml` minus the generator seeds.

- [ ] **Step 1: Write the failing tests**
  - `test_plan_detector_change`: with the committed records + a records dir from a fake default run (built in the test with `build_record`), changing `detector` → `rerun == ["sim-delphes", "stage1", "cut-variable-shapes", "stage2", "plots"]`, `stage_in["gen-samples"]` lists the three gen identifiers, `"gen-whizard"` and `"gen-pythia"` in `unchanged`.
  - `test_restart_spec_matches_plan`: the non-stage-in steps of `reana-from-reco.yaml` equal `plan(...)["rerun"]` for the detector change (proves the description is sufficient).
  - `test_plan_unknown_port_fails`: `--change nosuchport=x` → exit 1 naming the available ports.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** `plan.py` and `reana-from-reco.yaml`.
- [ ] **Step 4: Verify** full suite; `reana-client validate -f reana-from-reco.yaml`; `uv run --no-project --with pyyaml python run_local.py -f reana-from-reco.yaml --dry-run -p detector_record=Analysis/ee/detectors/IDEA_B05/IDEA_B05-ro-crate-metadata.json`.
- [ ] **Step 5: Commit** "Add the plan check and the restart-at-reconstruction spec".

### Task 8: Standard-profile conformance

**Files:**
- Modify: `Analysis/ee/reana/records.py` (run records), `recipe/ro-crate-metadata.json`
- Test: `tests/test_conformance.py`

**Interfaces:**
- Records with a `CreateAction` add root `conformsTo` `https://w3id.org/ro/wfrun/process/0.6` and `https://w3id.org/ro/wfrun/workflow/0.6` (confirm current versions), `mainEntity` = the spec, and `containerImage` on the action as a `ContainerImage` entity (`registry`, `name`, `tag` parsed from the image string). Source records (no `CreateAction`) claim no run profile.

- [ ] **Step 1: Write the failing test** `test_profiles_validate`: run `rocrate-validator` (PyPI `roc-validator`; find the CLI and profile names with `--help`) on: the recipe crate (Workflow RO-Crate profile) and a run record produced by `stage_out.py` in a test (Workflow Run Crate profile); assert no MUST-level failures; write SHOULD-level findings to the test log. Mark the test to skip with a clear reason if the validator cannot be installed for the test interpreter, and run it with an interpreter where it installs.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** the record and recipe changes; keep ro-crate-py loading.
- [ ] **Step 4: Run** full suite + the validator test; commit "Make run records and the recipe conform to the workflow profiles".

### Task 9: Evaluation and documentation

**Files:**
- Create: `docs/superpowers/evaluations/2026-11-26-detector-swap.md`, `docs/superpowers/evaluations/detector-swap/` (artifacts: cloned specs, plan outputs)
- Modify: `REANA.md`

- [ ] **Step 1: Parameter path**, for each of the five variants: `plan.py --change detector=<variant record>` (save output), `run_local.py -f reana-from-reco.yaml --dry-run -p detector_record=<variant record>`, `reana-client validate`. Record every manual step needed beyond "point at the record".
- [ ] **Step 2: Clone path**, for `IDEA_B05` and `IDEA_allMuons`: act as a user who copies the `sim-delphes` step (in a copy of `reana-from-reco.yaml` and in a copy of the recipe entry) and changes it; record what had to be touched, whether `test_recipe_matches_reana_yaml`-style checks catch drift, and whether `plan.py` handles the clone.
- [ ] **Step 3: Write the evaluation**: a table (variant × path → files touched, steps needed, what failed, what the contract did not cover); the ZZ unverified link and its consequence; the collection-level gap (`allMuons` adds `MuonRaw`); the commands for the user to run each variant on reana.cern.ch (`reana-client run -f reana-from-reco.yaml -w <name> -p detector_record=...`); a section left for the physics results.
- [ ] **Step 4: REANA.md**: detectors as records (bringing your own: `make_detector.py`), generator records, the recipe crate, per-step records, `plan.py`, `reana-from-reco.yaml`, the `detector_record` parameter.
- [ ] **Step 5: Verify** every command in the evaluation and REANA.md runs as written (dry-run/validate level); commit "Evaluate the detector swap and document it".

## Not covered here

Physics runs on reana.cern.ch (the user runs them; results go into the evaluation's results section), Snakemake/CWL/yadage, collection-level contracts, a standalone Workflow Run Crate per run (deferred), DRPHub's restart itself.
