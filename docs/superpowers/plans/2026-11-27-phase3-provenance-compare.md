# Phase 3: Run Crates, Comparison and Restart Planning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a design run, its outputs become one Provenance Run Crate; a comparison tool overlays the tracking performance of any set of run crates, labelled by the detector edits found through the records; a restart planner says, from the CWL recipe and a run crate, what re-runs and what is reused when an input changes.

**Architecture:** `tools/run_crate.py assemble` reads a fetched run directory (the workflow's output bundles, each with `record.json`) plus the generated recipe crate and writes `<run>/ro-crate-metadata.json`: the recipe's prospective entities, one `CreateAction` per product record, a `ControlAction` per step execution and an `OrganizeAction` for the run, every data file linked to its port by `exampleOfWork`, and copies of every record reached through `isBasedOn` that the run directory holds. `tools/compare.py` reads several run crates and writes an overlay bundle (plots, table, its own record). `tools/plan_restart.py` replaces Phase 1's deleted `plan.py` on the new crate format. `design_run.py fetch` assembles the run crate after downloading.

**Tech Stack:** Python 3.9 stdlib for `run_crate.py` and `plan_restart.py`; `compare.py` uses matplotlib (physicist's machine, `uv run --no-project --with matplotlib`); roc-validator (Python 3.11 via uv, tests only); pytest.

**Spec:** `docs/superpowers/specs/2026-11-27-cwl-design-loop-design.md` (Phase 3: Goals 6–7, "Run crate assembly", "Comparison", "Restart planning"). Builds on Phases 1–2.

## Global Constraints

- Branch `cwl-design-loop`. No Co-Authored-By/Claude trailers; `git add` explicit paths only; never stage `pyproject.toml`, `.python-version`, `src/`, `.claude/`, `.superpowers/`.
- Every `uv run` uses `--no-project`. Full suite: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests -q`.
- `tools/run_crate.py`, `tools/plan_restart.py`: stdlib only, Python 3.9, `from __future__ import annotations`. `tools/compare.py` may import matplotlib (lazily, inside the plotting function) and is otherwise stdlib.
- Run crate profiles: root `conformsTo` `https://w3id.org/ro/wfrun/process/0.6`, `https://w3id.org/ro/wfrun/workflow/0.6`, `https://w3id.org/ro/wfrun/provenance/0.6` (check the current provenance version as Phase 1 did for the others and record it), `https://w3id.org/workflowhub/workflow-ro-crate/1.1`; licence CC BY-SA 4.0 (`https://spdx.org/licenses/CC-BY-SA-4.0`) as all records; Profile entities for every `conformsTo`; `SoftwareApplication`s get `url` and `version` (the generic RO-Crate 1.3 checks `runcrate` output failed).
- Entity ids inside a run crate: prospective ids exactly as in `recipe/ro-crate-metadata.json` (`#step-<id>`, `#port-<step>-<port>`), so records' `ControlAction.instrument` references resolve; data files by bundle-relative path `<bundle>/<file>`; copied records under `records/<identifier with ':' and '/' replaced by '_'>.json`.
- Comparison inputs come only from crates and the records inside them (never folder names); every curve label names its detector record identifier and a short form of its edits.
- Restart planning output (JSON): `{"rerun": [step ids in recipe order], "reuse": {port id: [record identifiers]}, "stage_in": {port id: [record identifiers]}, "changed": {port id: identifier}}`.
- Never submit to reana.cern.ch.

## Review Focus

1. A run directory missing a bundle that the recipe says the workflow outputs (e.g. a failed step) must still assemble a crate that says which steps produced nothing (an `ActionStatus` of `FailedActionStatus`/no CreateAction for that step) rather than silently omitting the step. Owned by Task 1.
2. Two run crates of the same design (same detector definition) must compare as the same design (one label, two runs), and two designs with identical cards but different names must be detected as identical detectors (equal definition ids) and labelled so. Owned by Task 2.
3. A comparison whose runs used different generator inputs (different gen record definitions) or a different tracking-script definition must warn that the curves are not like for like, naming what differs. Owned by Task 2.
4. Restart planning for a change on a port the run never consumed (typo, wrong port) must fail naming the available ports, as Phase 0's `plan.py` did. Owned by Task 3.
5. `fetch` followed by `assemble` on a run whose `git_commit` was empty must produce a crate that says it is not reproducible from a commit (carry the records' `reproducible: false` reason to the root), not claim a commit. Owned by Task 1.

---

### Task 1: Run-crate assembly

**Files:**
- Create: `tools/run_crate.py`, `tests/run_fixture.py` (builds a fake run directory by running the real tools' record commands with a fake `k4env.sh`, reusing the helpers in `tests/test_cwl.py` — move shared helpers into `tests/run_fixture.py` and import them from both)
- Test: `tests/test_run_crate.py`

**Interfaces:**
- Produces: `python3 tools/run_crate.py assemble RUN_DIR --recipe recipe/ro-crate-metadata.json [--workflow-name NAME]` → writes `RUN_DIR/ro-crate-metadata.json`; `run_crate.load(path) -> RunCrate` with `RunCrate.records() -> List[dict]`, `RunCrate.record(identifier) -> dict`, `RunCrate.products(step_id) -> List[dict]`, `RunCrate.detector() -> dict` (the detector record the reco records are based on; error if none or several), `RunCrate.based_on_closure(identifier) -> List[str]`.
- RUN_DIR layout: what `design_run.py fetch` downloads, i.e. the workflow's final outputs (`<sample>/` reco bundles, `stage1/`, `shapes/`, `stage2/`, `plots/`, `tracking/`), each with `record.json`; plus `inputs/` holding copies of the input records the run consumed (detector record, gen records, model record) — Task 4's fetch writes those from the job file; the fixture writes them too.

- [ ] **Step 1: Write the failing tests**
  - `test_assemble_fixture_run`: the crate has one `CreateAction` per product record (same `@id`s/`result` files as the records), one `ControlAction` per step execution with `instrument` = `#step-<id>`, an `OrganizeAction` whose `object` lists the ControlActions, every data file with `exampleOfWork` = its output port.
  - `test_crate_validates`: roc-validator `provenance-run-crate-<version>` and `workflow-run-crate-0.6`, no MUST failures (same skip policy and validator-bug skip as `tests/test_conformance.py`).
  - `test_missing_step_marked` (Review Focus 1): remove `tracking/` from the fixture → the crate has a ControlAction for `tracking-perf` with `actionStatus` `FailedActionStatus` (or `PotentialActionStatus`) and no CreateAction for it; `assemble` exits 0 with a warning.
  - `test_not_reproducible_propagates` (Review Focus 5): fixture records with `reproducible: false` → root carries `reproducible: false` and the reasons.
  - `test_detector_found_through_records`: `RunCrate.detector()` returns the IDEA record; for a fixture built with `IDEA_B05`, its identifier and `edits`.
  - `test_assemble_is_deterministic`: two assemblies → identical bytes.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests/test_run_crate.py -q`; expected FAIL.
- [ ] **Step 3: Implement** `run_crate.py`; build the fixture helper.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Assemble a Provenance Run Crate from a run's bundles".

### Task 2: Comparison

**Files:**
- Create: `tools/compare.py`
- Test: `tests/test_compare.py`

**Interfaces:**
- Consumes: `run_crate.load`, `RunCrate.detector()`, `RunCrate.products("tracking-perf")` (the tracking bundle's `summary.json` path from its record).
- Produces: `python3 tools/compare.py RUN_CRATE... --out DIR [--no-plots]` → `DIR/comparison.json` (per run: run id, detector identifier, detector definition id, edits short form, headline numbers; per design group: runs), `DIR/table.md`, `DIR/efficiency_pt.pdf`, `DIR/d0_resolution_pt.pdf`, `DIR/z0_resolution_pt.pdf` (one curve per design group, |cos θ| < 0.7, x = pT bin centres with the overflow bin drawn at 75 GeV and labelled "≥ 50"), `DIR/record.json` (a product record via `stage_out.py --kind product --url ""` with every compared run's tracking record as `--input-record`). Functions: `compare.groups(crates) -> List[Group]` (by detector definition id), `compare.like_for_like(crates) -> List[str]` (warnings), `compare.label(detector_record) -> str` (identifier + edits short form, e.g. `IDEA_B05: B=0.5`).

- [ ] **Step 1: Write the failing tests** (fixtures from Task 1 with two detectors and a duplicate run):
  - `test_groups_by_detector_definition` (Review Focus 2: same design twice → one group of two runs; identical cards under two names → one group, label lists both names).
  - `test_like_for_like_warnings` (Review Focus 3: different gen record definition → warning naming the sample; different tracking script definition → warning).
  - `test_label_short_form` for each of the five committed variant designs (exact strings, e.g. `IDEA_removedInnerVTXLayer: remove VTXLOW[0]`).
  - `test_comparison_json_and_table` (keys, rows, headline numbers copied from the fixtures' `summary.json`).
  - `test_comparison_record_chains_runs` (record `isBasedOn` = the tracking records of all runs).
  - `test_plots_written` (matplotlib available via `--with matplotlib` in the test command; skip with reason otherwise; three PDFs non-empty).
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate --with matplotlib pytest tests/test_compare.py -q`; expected FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** the full suite (with `--with matplotlib` added to the suite command from now on; update REANA.md's test command accordingly in Task 4).
- [ ] **Step 5: Commit** "Compare designs through their run crates".

### Task 3: Restart planning

**Files:**
- Create: `tools/plan_restart.py`
- Test: `tests/test_plan_restart.py`

**Interfaces:**
- Consumes: `recipe.load` (`Recipe.downstream`, `Recipe.consumers`, `Recipe.step_of`, `Recipe.connections` — add what is missing), `run_crate.load`.
- Produces: `python3 tools/plan_restart.py RUN_CRATE --recipe recipe/ro-crate-metadata.json --change PORT=REF [--json]` (repeatable; `PORT` is a port id like `#port-stage-in-detector-detector` or a short `step:port`); output per Global Constraints. `plan(recipe, crate, changes) -> dict`.

- [ ] **Step 1: Write the failing tests**:
  - `test_detector_change`: changing `stage-in-detector:detector` → `rerun` = `["stage-in-detector", "reco", "stage1", "cut-variable-shapes", "stage2", "plots", "tracking-perf"]` in recipe order; `reuse` holds the gen bundles' record identifiers for `stage-in-gen`'s output port and the model record; `stage_in` lists the gen records for the reco inputs.
  - `test_tracking_script_change`: a change on the tracking step's definition input (its `tool_cwl` / script) re-runs only `tracking-perf`.
  - `test_unknown_port_fails` (Review Focus 4): message lists the available ports.
  - `test_plan_matches_design_entry`: for the detector change, `rerun` ∪ the stage-in steps equals the steps of `design-from-records.cwl` (the description is sufficient to construct the restart, as the old `test_restart_spec_matches_plan` showed).
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Plan restarts from the recipe and a run crate".

### Task 4: Fetch integration and documentation

**Files:**
- Modify: `tools/design_run.py` (`fetch` downloads the workflow outputs, writes `inputs/` record copies from the run's job file, then runs `run_crate.py assemble`; new `compare` subcommand delegating to `tools/compare.py`), `REANA.md` (sections "Run crates", "Comparing designs", "Planning a restart"; update the test command), `tests/test_design_run.py`
- Test: `tests/test_design_run.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `python3 tools/design_run.py fetch NAME DEST` → `DEST/` with outputs, `inputs/`, `ro-crate-metadata.json`; `python3 tools/design_run.py compare DEST... --out DIR`.
- `fetch` details (from the Phase 2 final review): `DEST` is made absolute before `reana-client` runs (it runs with `cwd` = repo root); download selectively — every `outputs/*/record.json` and `sample.json`, all of `outputs/tracking/`, and `outputs/plots/` — not the reco ROOT files unless `--all`; a missing declared output (failed step) is a warning, not an error, and the crate marks the step (Review Focus 1); `inputs/` gets the run's detector directory (card, settings, record) and design JSON copied from `Analysis/ee/detectors/<name>/` and `Analysis/ee/designs/<name>.json`, with the detector record's definition id checked against the `detectorDefinition` carried by the fetched reco records (mismatch → error: the local detector was re-prepared after the run), plus snapshots of `runs/<name>/design-job.yml` and `reana.yaml`.

- [ ] **Step 1: Write the failing tests** (fake `reana-client` whose `download` copies a Task 1 fixture into `-o`): `test_fetch_assembles_crate`, `test_fetch_writes_input_records`, `test_compare_subcommand`.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** and write the REANA.md sections; run every documented command at fixture level.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Fetch assembles the run crate; document comparison and restart planning".

## Not covered here

REANA change requests (Phase 4); b-tagging; Compute4PUNCH; DRPHub's own restart service (`plan_restart.py` is the stand-in).
