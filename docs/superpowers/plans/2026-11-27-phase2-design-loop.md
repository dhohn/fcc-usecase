# Phase 2: The Detector-Design Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A physicist describes a tracker design as a small edit file against IDEA, gets a card and a detector record from it, and prepares (optionally submits) one REANA run of `design-from-records.cwl` for it; the run additionally measures tracking efficiency and d0/z0 resolution on the ZH samples.

**Architecture:** `make_detector.py` gains a design mode that applies a JSON edit list (geometry-table rows, `set` values inside a named module, exact text replacements) to a baseline detector directory and writes a new detector directory (card, output settings, record carrying the baseline and the edits). The five existing variants become design files that must reproduce their committed cards byte for byte. A new CWL tool `tracking-perf` runs a new analysis script on the reco bundles. A driver `tools/design_run.py` turns a design file into a detector directory, a per-design job file and REANA spec, and runs `reana-client` only when asked.

**Tech Stack:** Python 3.9 stdlib (make_detector, driver), FCCAnalyses/ROOT RDataFrame in the Key4hep stack (tracking-performance script, executed only on REANA), CWL v1.0, pytest/uv.

**Spec:** `docs/superpowers/specs/2026-11-27-cwl-design-loop-design.md` (Phase 2: Goals 3–5, "Parametric detectors", "Tracking performance", "Runs and the driver"). Builds on Phase 1 (`docs/superpowers/plans/2026-11-27-phase1-cwl-at-parity.md`).

## Global Constraints

- Branch `cwl-design-loop`. No Co-Authored-By/Claude trailers; `git add` explicit paths only; never stage `pyproject.toml`, `.python-version`, `src/`, `.claude/`, `.superpowers/`.
- Every `uv run` uses `--no-project`. Full suite: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests -q`.
- `Analysis/ee/reana/*.py` and `tools/*.py`: stdlib only, Python 3.9, `from __future__ import annotations`.
- Design files are JSON (stdlib), in `Analysis/ee/designs/<name>.json`; generated detector directories go to `Analysis/ee/detectors/<name>/` (already uploaded by `reana-design.yaml`).
- Detector records keep the Phase 1 format: identifier `fcc-tutorial:detector/<name>`, location `./`, files `delphes_card.tcl` and `output_settings.tcl`, definition content `{"level": "detector", "files": {name: sha256}}` (so equal cards give equal definitions); physics gains `baseline` (identifier of the baseline record), `edits` (the edit list as given), and `approximates` (string, only when the design sets it).
- Tracking-performance definitions (binding, agreed with the user): denominator = generator particles with `generatorStatus == 1`, non-zero charge, pT > 0.5 GeV, |cos θ| < 0.98 (in Delphes there are no material secondaries, so all stable charged generator particles are from the primary interaction or its decays); numerator = those with a reconstructed track linked through `MCRecoAssociations`; resolution = residuals of track d0 and z0 against the true helix parameters computed from each particle's production vertex and momentum in the card's field (read `magFieldBz` from the event if present, else fail naming it).
- Resolution estimator: half the width of the central 68% interval of the residual distribution per bin (robust to tails); binning in pT `[0.5, 1, 2, 5, 10, 20, 50, 100]` GeV and |cos θ| `[0, 0.5, 0.7, 0.9, 0.98]`. Headline numbers in `summary.json`: `efficiency_barrel_pt_gt_1` (|cos θ| < 0.7, pT > 1 GeV), `d0_resolution_um` and `z0_resolution_um` for pT bins `[1,2]`, `[5,10]`, `[20,50]` in |cos θ| < 0.7.
- CWL: v1.0, no `InitialWorkDirRequirement`, no JavaScript; validators as in Phase 1 (REANA's cwltool 3.1.20210628163208 is the authority).
- Never submit to reana.cern.ch in tests or verification; the driver submits only with `--submit`.

## Review Focus

1. An edit that matches nothing (unknown row label or index, `set` name absent from the module, `replace` text not found or found more than `count` times) must fail naming the edit, never produce an unchanged card silently. Owned by Task 1.
2. A design file that edits only `output_settings` or only global values must still produce a distinct detector record (different definition id) and a name that cannot collide with an existing detector directory unless `--force` is given. Owned by Task 1 (`--force` and collision test).
3. The tracking step must fail (not write a zero-efficiency summary) when a sample has no matched tracks at all or `MCRecoAssociations` is missing. Owned by Task 2 (static check of the guard in the script plus a test of the summary-writer function on empty input).
4. The driver's generated job file must reference only paths under the REANA spec's upload list, or the run fails remotely after upload. Owned by Task 4.
5. Re-running `make_detector.py --design` for the same design is byte-identical (record included), so repeated iterations do not create spurious "new" detectors. Owned by Task 1.

---

### Task 0: Nested files in bundles

`fccanalysis plots` writes subdirectories (a REANA run's plots download has `plots/sel0_baseline/*.pdf`, `plots/sel4_btag/*.pdf`), but Phase 1's `bundle_files` refuses subdirectories, so the plots step fails on its first real run.

**Files:**
- Modify: `Analysis/ee/reana/stage_out.py` (`bundle_files`, `check_input_bundle`), `Analysis/ee/reana/stage_in.py` (staging records whose file names contain `/`), `Analysis/ee/reana/records.py` (only if the name check needs it)
- Test: `tests/test_stage_out.py`, `tests/test_stage_in.py`

**Interfaces:**
- Produces: a bundle may contain files in subdirectories; the record lists them by bundle-relative POSIX path (`sel0_baseline/m_zmumu_ZH.pdf`); `record.json`/`sample.json` are reserved only at the bundle top level; names with `..`, absolute paths, backslashes or empty segments are refused (as today's escape refusal); `check_input_bundle` compares the recursive file set; stage-in recreates subdirectories under the destination and keeps the resolved-path-inside-destination check.

- [ ] **Step 1: Write the failing tests**: `test_bundle_out_records_nested_files` (a `plots/`-like bundle with `a.pdf` and `sel0/b.pdf` → record lists both relative paths); `test_input_bundle_nested_extra_file_fails`; `test_stage_bundle_recreates_subdirs`; `test_nested_name_escape_refused` (parametrized `../x`, `a/../../x`, `/abs`, `a//b`, `a\\b`).
- [ ] **Step 2: Run** the two test files; expected FAIL.
- [ ] **Step 3: Implement** with `os.walk` (sorted for determinism) and the existing name checks applied per path segment.
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Allow nested files in bundles".

### Task 1: Design mode in make_detector.py

**Files:**
- Modify: `Analysis/ee/reana/make_detector.py`
- Create: `Analysis/ee/reana/card_edits.py` (edit engine), `Analysis/ee/designs/IDEA_B05.json`, `IDEA_nTrackHits25.json`, `IDEA_Gas3_TimeSmear100ps.json`, `IDEA_removedInnerVTXLayer.json`, `IDEA_allMuons.json`
- Test: `tests/test_card_edits.py`, `tests/test_detectors.py`

**Interfaces:**
- Produces:
  - Design file schema: `{"name": str, "baseline": "<path to baseline detector dir>", "description": str, "approximates": str (optional), "edits": [edit, ...]}`; edit kinds:
    - `{"geometry": {"label": "VTXLOW", "index": 0}, "set": {"r": "0.0125"}}` — set columns of the `index`-th row (0-based among rows with that label) of `TrackCovariance`'s `DetectorGeometry`; column names: `type, label, zmin, zmax, r, thickness, x0, n_meas, stereo_up, stereo_down, reso_up, reso_down, flag`; values are strings written verbatim, the row's other fields and spacing kept.
    - `{"geometry": {"label": ..., "index": ...}, "remove": true}`; `{"geometry": {"after": {"label": ..., "index": ...}}, "insert": [13 strings]}`.
    - `{"set": {"module": "TrackSmearing", "name": "NMinHits", "value": "25"}}` — replaces the value of `set <name> ...` inside the named module block (`module <Class> <Name> {`); `"module": null` for top-level `set` lines (e.g. `B`).
    - `{"replace": {"file": "card"|"output_settings", "old": str, "new": str, "count": int}}` — exact text, must occur exactly `count` times.
  - `card_edits.apply(card_text: str, settings_text: str, edits: list) -> tuple[str, str]`; raises `EditError` naming the edit index and kind on any non-match.
  - CLI: `make_detector.py --design DESIGN.json DEST_DIR [--force]` (existing flag mode unchanged); refuses an existing `DEST_DIR` without `--force`.
- [ ] **Step 1: Write the failing tests**
  - `test_no_edits_reproduces_idea`: a design with `edits: []` and baseline IDEA → card and settings byte-identical to `Analysis/ee/detectors/IDEA/`.
  - `test_variant_designs_reproduce_committed` (parametrized over the five variants): `--design Analysis/ee/designs/<v>.json` into tmp → card and settings byte-identical to `Analysis/ee/detectors/<v>/`, record definition id equal to the committed record's.
  - `test_unmatched_edit_fails` (Review Focus 1, parametrized: unknown label, index out of range, unknown column, `set` name not in module, `replace` count mismatch) → `EditError` message contains the edit index.
  - `test_record_carries_edits`: physics has `baseline` = `fcc-tutorial:detector/IDEA`, `edits` equal to the design's, `approximates` only when given.
  - `test_existing_dest_refused_without_force` (Review Focus 2); `test_settings_only_edit_changes_definition`.
  - `test_design_mode_is_deterministic` (Review Focus 5): two runs into two dirs → identical bytes for all three files.
- [ ] **Step 2: Run** `uv run --no-project --python 3.9 --with pytest --with rocrate pytest tests/test_card_edits.py tests/test_detectors.py -q`; expected FAIL.
- [ ] **Step 3: Implement** `card_edits.py` (line-based parser: find the module block by its header and matching `}`, the `DetectorGeometry {` block inside `TrackCovariance`, rows = non-comment lines starting with `1` or `2`) and the CLI; write the five design files (Gas3 needs one `set` for `GasOption` plus `replace` for the two smearing lines; allMuons needs two `replace` edits, one per file).
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Describe detectors as edits against a baseline".

### Task 2: Tracking-performance script

**Files:**
- Create: `Analysis/ee/analysis/tracking_perf.py`, `Analysis/ee/analysis/tracking_summary.py` (pure-Python summary maths, testable locally)
- Test: `tests/test_tracking_perf.py`

**Interfaces:**
- Consumes: `env.require` (Phase 1); env vars `ANA_SAMPLES_JSON`, `ANA_INPUT_DIR` (reco bundle layout `inputs/<name>/`), `ANA_OUTPUT_DIR`.
- Produces: in `ANA_OUTPUT_DIR`: `tracking_perf.root` (histograms: efficiency numerator/denominator in pT × |cos θ|, d0 and z0 residual distributions per bin, for all samples combined and per sample) and `summary.json` (`{"samples": [...], "headline": {...per Global Constraints...}, "bins": {...}}`).
  - `tracking_summary.resolution(residuals: list[float]) -> float` (half-width of central 68% interval; raises `ValueError` on empty input), `tracking_summary.efficiency(num: int, den: int) -> float` (raises on `den == 0`), `tracking_summary.headline(binned: dict) -> dict`.
- [ ] **Step 1: Write the failing tests**: `test_resolution_of_gaussian` (10k N(0, 10) samples → 10 ± 0.5), `test_resolution_robust_to_tails` (adding 1% at ±1000 changes it < 5%), `test_empty_inputs_raise` (Review Focus 3), `test_headline_keys` (exact keys from Global Constraints), `test_script_uses_definitions` (static: the script contains `generatorStatus`, `MCRecoAssociations`, `magFieldBz`, the pT and cos θ cuts `0.5` and `0.98`, and calls `tracking_summary`), `test_script_env_names` (exactly the three env names).
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement**: the script uses ROOT RDataFrame on the EDM4hep files (podio collections `Particle`, `EFlowTrack`/`_EFlowTrack_trackStates`, `MCRecoAssociations` as written by Phase 1's reco), computes truth d0/z0 from production vertex and momentum with `magFieldBz` (helix with the EDM4hep/LCIO sign convention, documented in the file header), fills histograms, collects per-bin residual arrays (`AsNumpy` or `Take`) and passes them to `tracking_summary`. A sample with zero denominator or zero matched tracks fails with a message naming the sample (Review Focus 3).
- [ ] **Step 4: Run** the full suite.
- [ ] **Step 5: Commit** "Add the tracking-performance analysis".

### Task 3: tracking-perf CWL tool and wiring

**Files:**
- Create: `workflows/cwl/tools/tracking-perf.cwl`
- Modify: `workflows/cwl/design.cwl` (new step `tracking-perf`, new output `tracking_bundle`), `workflows/cwl/gentoana.cwl` and `workflows/cwl/design-from-records.cwl` (expose `tracking_bundle`), `recipe/ro-crate-metadata.json` (regenerated with `tools/make_recipe.py`), `reana-cwl.yaml`, `reana-design.yaml` (outputs)
- Test: `tests/test_cwl.py`, `tests/test_recipe_generated.py`

**Interfaces:**
- Consumes: Phase 1 tools pattern (bash wrapper with `set -e`, inputs layout from reco bundles as in `stage1.cwl`, `stage_out.py --recipe --step tracking-perf --port tracking --kind product --bundle-out ... --input-bundle <each reco bundle>`), Task 2 script.
- Produces: step id `tracking-perf`, output port `tracking` (kind `product`), workflow output `tracking_bundle`; definition files `Analysis/ee/analysis/tracking_perf.py`, `tracking_summary.py`.
- [ ] **Step 1: Write the failing tests**: validators on the three workflows; `tracking-perf` consumes `reco/reco_sample` only; its stage_out call chains every reco bundle; the regenerated crate has `#step-tracking-perf` and `downstream(["reco"])` includes it; existing tool-vs-crate tests cover the new tool.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** and regenerate the crate.
- [ ] **Step 4: Run** the full suite and `reana-client validate` on both specs.
- [ ] **Step 5: Commit** "Measure tracking performance in every design run".

### Task 4: The design-run driver

**Files:**
- Create: `tools/design_run.py`
- Test: `tests/test_design_run.py`

**Interfaces:**
- Consumes: Task 1 CLI, `workflows/cwl/design-job.yml`, `reana-design.yaml`.
- Produces: `python3 tools/design_run.py prepare DESIGN.json [--force]` → runs `make_detector.py --design` into `Analysis/ee/detectors/<name>/`, writes `runs/<name>/design-job.yml` (copy of `design-job.yml` with `detector.location` = the new directory, `git_commit` = `git rev-parse HEAD` if the tree is clean, else empty with a warning) and `runs/<name>/reana.yaml` (copy of `reana-design.yaml` with `inputs.parameters.input` = the new job file and `runs/<name>` added to `inputs.directories`); prints the `reana-client` command. `python3 tools/design_run.py submit NAME` runs `reana-client run -w design-<name> -f runs/<name>/reana.yaml` (needs `REANA_SERVER_URL`/`REANA_ACCESS_TOKEN` in the environment; never passes the token in argv); `python3 tools/design_run.py fetch NAME DEST` runs `reana-client download -w design-<name> -o DEST` for the workflow outputs. `runs/` is git-ignored.
- [ ] **Step 1: Write the failing tests** (a fake `reana-client` on `PATH` records its argv and env): `test_prepare_writes_job_and_spec` (job file's `detector` points at the new dir; spec references the job file; YAML loads); `test_job_paths_are_uploaded` (Review Focus 4: every location in the generated job file is under a file or directory in the generated spec's upload lists); `test_submit_calls_reana_client` (argv exactly as above; token only in env, not argv); `test_submit_without_env_fails` (message names `REANA_ACCESS_TOKEN`); `test_prepare_dirty_tree_warns`.
- [ ] **Step 2: Run**; expected FAIL.
- [ ] **Step 3: Implement** (YAML writing: the driver may use `pyyaml` if available and otherwise write the small job file by hand; it runs on the physicist's machine, not in a workflow step — state the choice).
- [ ] **Step 4: Run** the full suite; run `prepare` for `Analysis/ee/designs/IDEA_B05.json` (into a tmp copy or with `--force` against the committed variant: the result must equal the committed `IDEA_B05`) and `reana-client validate -f runs/IDEA_B05/reana.yaml`; save the output to `docs/superpowers/evaluations/phase2/prepare-IDEA_B05.txt`.
- [ ] **Step 5: Commit** "Add the design-run driver".

### Task 5: Documentation

**Files:**
- Modify: `REANA.md` (a "Design loop" section: write a design file, `prepare`, `submit`, `fetch`; the edit language with examples; the tracking-performance definitions and headline numbers; what has not been executed: the tracking script and any REANA run), `.gitignore` (`runs/`)
- [ ] **Step 1:** Write the section; every command in it is run at prepare/validate level and works as written.
- [ ] **Step 2:** Full suite.
- [ ] **Step 3: Commit** "Document the design loop".

## Not covered here

Run-crate assembly, comparison, restart planning (Phase 3); REANA change requests (Phase 4); b-tagging.
