# CWL as the single source, and a detector-design loop on top

Date: 2026-11-27. Builds on `2026-11-26-pluggable-data-steps-design.md` (records,
definitions, stage-in/out) and `2026-11-26-detector-swap-recipe-design.md`
(detector records, chained definitions, recipe, plan check), as implemented on
branch `reana` (head `2a9b0e7`) and evaluated in
`docs/superpowers/evaluations/2026-11-26-detector-swap.md`.

## Intent

This repo is a jumping-off point for a new way of working with PUNCH4NFDI's
DRPHub: every product is a record, every step is described, and a workflow can
be restarted from published products. It is no longer a tutorial; tutorial
conventions (frozen student files, several engine variants side by side, the
serial spec as the main path) do not bind us.

Two things go wrong today:

- **Two descriptions of one workflow.** `reana.yaml` and the hand-written recipe
  crate (`recipe/ro-crate-metadata.json`) repeat steps, order, parameters and
  defining files, and only the recipe has ports and connections. Drift checks
  guard one fixed pair; copies (the evaluation's clones) drift unseen, and a
  clone can silently reconstruct with the default card.
- **The detector swap was tested as "can a variant be plugged in", not as the
  work a physicist actually does with it.**

The user this design serves: **a physicist optimising the IDEA inner tracker**.
They change the geometry (number or placement of layers, the strip stereo
angle, material; tilting and layer count are examples, not the list), judge a
design by **tracking efficiency and impact-parameter (d0/z0) resolution** now and
**b-tagging performance** later, choose each next design from the last result,
and expect **many iterations**.

## Goals

1. **CWL is the single authored description of the workflow.** Hand-written CWL
   (`cwlVersion: v1.0`, see Constraints) over scripts that take explicit input
   and output arguments. Everything structural (the recipe crate, ports,
   connections, what re-runs after a change) is derived from it, never kept
   alongside it.
2. **The whole chain runs as CWL on reana.cern.ch**, at parity with branch
   `reana`: generator records, detector records, per-sample reconstruction,
   stage 1, stage 2, plots, per-step product records with chained definitions,
   the ZZ "unverified link" marker, token rules.
3. **A design is a few edits, not a hand-edited card.** A design is a set of
   edits against a named baseline detector (IDEA): change fields of rows of the
   `TrackCovariance` `DetectorGeometry` table, add or remove rows, and set other
   card values (`NMinHits`, `B`, ...). A tool turns the edits into a card and a
   detector record that carries the edits.
4. **A tracking-performance step**: tracking efficiency and d0/z0 resolution vs
   pT and θ, measured on the existing ZH → μμbb samples (decision: no dedicated
   single-particle samples for now).
5. **One run per design.** Generator samples are staged in from their records and
   never regenerated during the loop; reconstruction and everything after it
   re-run.
6. **Comparison across runs**: a tool takes the records of the runs you name and
   overlays the performance curves, with a table of each design's edits and
   headline numbers. It finds everything through records, never through folder
   names, and every curve names the detector record (and so the card) behind it.
7. **A Provenance Run Crate per run**, assembled by us until REANA can produce it,
   and **restart planning from CWL + run crates** (the successor of `plan.py`).
8. **REANA change requests**, written up from the findings below, so the
   platform can take over provenance (and later record inputs and restarts).

**Success:** going from "idea for a design" to "overlay against my earlier
designs" takes one command to describe and submit the design, and one to
compare; every number in the comparison traces back to a record.

## Non-goals

- b-tagging performance as a figure of merit (later; see Open questions).
- Dedicated single-particle performance samples (decision (b): measure on ZH).
- A design scan submitted as one workflow (CWL `scatter` over designs). A grid is
  several runs submitted by a small driver; each design keeps its own run,
  records and restart (decision: one run per design).
- Keeping the serial (`reana*.yaml`), Snakemake and Yadage specs working. They
  are removed once the CWL chain is at parity (builder's call when, within the
  phase plan below; see "My calls").
- Compute4PUNCH in the first phases (reana.cern.ch Kubernetes first).
- DRPHub's own restart service; we provide the description and a stand-in plan.
- Changing generator or analysis physics beyond the new performance step.

## Anti-goals (failure even if it technically works)

- Regenerating generator samples for each design.
- The physicist editing `.tcl` files or CWL to try a design.
- A comparison that cannot say exactly which card produced which curve.
- A second hand-maintained structural description next to the CWL (the problem
  this design exists to remove).
- Silent defaults: a design whose card silently falls back to the baseline
  (the clone failure from the evaluation) must be impossible by construction.

## Constraints and facts the builder must respect

- **REANA's CWL engine** (`reana-workflow-engine-cwl` master, 0.95.0a7) runs
  `cwltool==3.1.20210628163208` (pinned in `reana-commons`). The repo's CWL says
  REANA passes most conformance tests for v1.0; the engine's badges show
  `scatter` 100%, `step_input` 100%, `multiple_input` 100%,
  `initial_work_dir` 69%, `inline_javascript` 94%. So: **v1.0, avoid
  `InitialWorkDirRequirement` and JavaScript where possible**; explicit-I/O
  scripts make that easy. Per-sample steps may use `scatter`.
- **Provenance on REANA today: none.** Two blockers:
  (A) `reana_commons/validation/operational_options.py` allows only `TARGET`
  (`--target`) for CWL, so `--provenance` cannot be passed;
  (B) REANA's `Pipeline.executor` (`pipeline.py`) and `ReanaPipelineJob.run`
  (`cwl_reana.py`) are forks of cwltool's executor and job runner with the
  provenance calls removed (no `record_process_start` / `record_process_end` /
  `prov_obj`), so step executions would not be recorded even if (A) were lifted.
- **Locally, `cwltool --provenance` + `runcrate convert` work**, with both
  REANA's cwltool pin (needs `rdflib==5.0.0` + `rdflib-jsonld`) and current
  cwltool 3.3.20261106. The crate has the prospective part (HowToSteps,
  FormalParameters, ParameterConnections derived from the CWL) and the
  retrospective part (a CreateAction per step, ControlActions, OrganizeAction,
  files linked to ports via `exampleOfWork`). roc-validator 0.14
  (`provenance-run-crate-0.6`) fails only generic `ro-crate-1.3` checks
  (conformsTo values not Profile entities; SoftwareApplication without
  `url`/`version`), and runcrate declares the 0.1 profile versions.
- **The analysis scripts read fixed paths** (`02_selection_and_hist.py`:
  `inputDir = "outputs/stage1/"`; `03_plot.py`, `plot_cut_vars.py`:
  `samples.json` in the working directory). The top-level `Analysis/ee/0*_*.py`
  contain `FILLME` placeholders; the runnable versions are in
  `Analysis/ee/solutions/`. These become ours to rewrite with explicit
  arguments; the `FILLME` copies are retired.
- **Stage 1 already runs the ParticleNet jet-flavour tagger**
  (`fccee_flavtagging_edm4hep_wc_v1`, downloaded at run time from
  fccsw.web.cern.ch), trained on baseline IDEA. Its scores under a modified
  geometry are not a valid b-tagging figure of merit without retraining (relevant
  for the later b-tagging phase). The model download becomes a staged-in
  record input, so it enters the definition chain.
- **The geometry table**: `TrackCovariance` → `DetectorGeometry` in the IDEA card,
  13 documented columns per row (type, label, zmin, zmax, r/z, thickness, X0,
  n_meas, stereo up, stereo down, reso up, reso down, flag). `TrackCovariance`
  models cylinders and disks; a physical sensor tilt is not directly
  expressible. The stereo angle is the closest field. An edit that approximates
  the intended change must say so in the detector record.
- **Key4hep in CWL on REANA already works**: the existing `workflows/cwl/gentoana.cwl`
  runs on reana.cern.ch with image `ghcr.io/key4hep/key4hep-images/alma9:latest`,
  the stack from CVMFS (`workflow.resources.cvmfs` in `reana-cwl.yaml`, mounted
  into every job) sourced through `Analysis/ee/reana/k4env.sh` with the
  `key4hep_release` parameter, and stage-in and stage 1 download over the
  network (CWL v1.0 has no NetworkAccess restriction). Phase 1 keeps that set-up.
- **Sizes and samples**: three samples (signal, WW, ZZ), 10000 events each; the
  generator files are published under
  `https://fccsw.web.cern.ch/tutorials/gen-to-ana/bnl-cern-2026/gen/` and their
  records (`Analysis/ee/records/gen/`) carry measured sha256, size and event
  counts. Reconstruction of 3 × 10k events with Delphes is minutes, so
  reconstructing all samples in every design run fits the loop.
- The EDM4hep output already has what the performance step needs:
  `EFlowTrack` with track states, `MCRecoAssociations`, the generator
  particles (`edm4hep_IDEA.tcl`).
- **Carried over unchanged** from branch `reana` (they become tool commands):
  `records.py` (record format, identifiers, definitions, licence CC BY-SA 4.0
  for now), `stage_in.py` (escape refusal, token rules), `stage_out.py`
  (per-step records, chained definitions, port checks, unverified marker),
  `make_detector.py` (extended, Goal 3). Token rules stay: token only to https
  hosts in `S4P_TOKEN_HOSTS`, never in argv.
- **Retired**: `recipe/ro-crate-metadata.json` and `recipe.py` (replaced by the
  CWL and a crate generated from it), the spec↔recipe drift tests, the serial
  specs, `reana-from-reco.yaml` (its role is taken by the restart planning of
  Goal 7), Snakemake and Yadage.
- No Co-Authored-By trailers; explicit `git add` paths; `uv run --no-project`
  (untracked `pyproject.toml` requires Python ≥ 3.14).

## Approaches considered

- **A. The whole chain in CWL first, then the design loop.** Cleanest end
  state; longest road before a physicist sees a comparison; ports steps (event
  generation) the loop never re-runs. **Chosen.**
- **B. The loop on the current serial branch, CWL later.** Fastest to a
  comparison, but builds on the hand-kept recipe we decided to replace; much of it
  would be redone.
- **C. CWL for exactly the loop** (stage-in generator records, stage-in
  detector, reconstruct, analyse): a fraction of A's porting, nothing
  throwaway, generation stays serial. Recommended by me, not chosen: the user
  wants the single source to cover the whole chain before building on it.

Other decisions made in the conversation:

- CWL hand-written, over scripts with explicit I/O arguments (not generated
  from a DSL or from Snakemake).
- Performance measured on the ZH sample (b), not single-particle samples (a).
- One run per design (b); a grid is several runs.
- A design = edits against a baseline geometry table; tilt and layer count are
  examples.
- REANA changes can be requested; our side must still work on today's REANA.

## The design

### The CWL workflow

- **Two sub-workflows, one top-level workflow** (my call, from goals 2 and 5 and
  CWL v1.0 having no conditional `when`): `generate.cwl` (WHIZARD → Pythia for
  the signal, producing generator products with records) and `design.cwl`
  (stage-in generator records and the detector record → per-sample
  reconstruction → stage 1 → shapes → stage 2 → plots, and tracking
  performance). `gentoana.cwl` composes them (`SubworkflowFeatureRequirement`,
  100% on REANA's badges) for a full-chain run; the design loop submits
  `design.cwl` alone, so generation never re-runs in the loop. Each part is
  described exactly once, so the single-source goal holds.
- `workflows/cwl/` holds these workflows and one `CommandLineTool` per step. Each
  tool's ports are real CWL types: `File`/`Directory` for products, `File` for
  records, scalars for parameters. A product and its record travel together
  (a record per product port, e.g. as a `File` with the record JSON alongside the
  product, or a record type; builder's call, but every product port must have
  its record).
- Steps: generator stage-in or generation (WHIZARD, Pythia for the signal),
  detector stage-in, per-sample reconstruction (`scatter` over samples), stage 1,
  cut-variable shapes, stage 2, plots, tracking performance. The backgrounds,
  which have no in-repo generation, are staged in at generator level from their
  records (so every sample is reconstructed with the run's detector; this
  resolves the "superseded stage-in-backgrounds" case of the previous design by
  construction).
- Per-sample products are a `Directory` per sample (plus its `.sample.json`);
  the product record lists every file in it with size and sha256, as records
  do today for multi-file products (my call).
- A separate detector stage-in step takes the detector record (`File`) and
  outputs the card and output settings as `File`s with the record; the
  reconstruction tool takes those (my call).
- The detector is one workflow input (the detector record). Nothing in the
  workflow names a card path; the card comes only from the staged-in record.
  Combined with per-step port checks this makes the clone failure impossible.
- Each producing tool writes its product's record (today's `stage_out.py`
  logic, upload optional) with chained definitions; `--recipe/--step/--port`
  now refer to the CWL (step id, port id), not a hand-written crate.
- `cwltool --validate` on the workflow is a test, run with **REANA's pinned
  cwltool** (`3.1.20210628163208`, with `rdflib==5.0.0`, `rdflib-jsonld`, Python
  3.9, via `uv run --no-project`) as the authority, and with current cwltool as
  a second check (my call). Crate generation may use current tools; its output,
  not its environment, is what gets committed and tested.

### The recipe crate, generated

A Workflow RO-Crate (`mainEntity` = the packed CWL, `ComputerLanguage` CWL)
generated from the CWL, with HowToSteps / FormalParameters /
ParameterConnections derived the way `runcrate` derives them (reusing
`runcrate`'s or `cwl-utils`' code is preferred over writing our own).
Committed, never edited by hand; a test regenerates it and fails on any diff.
Records' `ControlAction.instrument` points at its `#step-...` ids.

### Parametric detectors

`make_detector.py` gains a design mode: `--baseline IDEA` plus edits, given on
the command line or in a small design file, e.g.

```
baseline: IDEA
edits:
  - row: {label: VTXLOW, index: 0}     # first VTXLOW row
    set: {r: 0.0125}
  - remove: {label: VTXLOW, index: 2}
  - card: {NMinHits: 5}
approximates: "strip tilt modelled as stereo angle"   # optional, free text
```

It writes the card and output settings, and a detector record whose physics
carries the baseline, the edits and any `approximates` note, and whose
definition covers the card (as now), so equal designs get equal definitions. The
exact edit syntax is the builder's call, but it must be able to address rows
unambiguously and refuse edits that match nothing. Edits also cover the output
settings (the `allMuons` variant changes `MuonCollections`). Applying no edits
to IDEA reproduces today's IDEA card byte for byte (test). The five existing
variants become design files, and each must reproduce its committed card and
output settings byte for byte (test; my call): this proves the edit language
on real changes (a value, a row removed, card settings, output settings).

### Tracking performance

A new analysis step over each sample's reconstructed output. Definitions
(agreed with the user):

- **Efficiency denominator**: stable charged generator particles from the
  primary interaction, including b-hadron (and other heavy-flavour) decay
  products, excluding secondaries from material interactions, with
  pT > 0.5 GeV and |cos θ| < 0.98.
- **Efficiency numerator**: those particles with a reconstructed track linked
  through `MCRecoAssociations`.
- **Resolution**: d0 and z0 residuals of the matched tracks against each
  particle's true production point (so displaced decay tracks are measured
  correctly).

Efficiency and resolution vs pT and θ; binning and the fit or RMS method are the
builder's call, documented in the step. Output: histograms plus
a small JSON summary of headline numbers (the builder picks them, e.g.
efficiency in the barrel above 1 GeV, d0 resolution at a reference pT and θ).
Recorded like every product, input records = the reco records.

### Runs and the driver

`design-run` (name the builder's call): takes a design file, makes the detector
record, submits one REANA CWL run with that record as input, and on completion
assembles the run crate. Submitting a grid = calling it once per design. It
uses `reana-client` with the standard `REANA_SERVER_URL` / `REANA_ACCESS_TOKEN`
environment (never a token in argv, as with the S4P token), downloads the
workspace's records with `reana-client download`, and assembles a crate for
failed runs too, covering the steps that recorded products (my call).

### Run crate assembly (interim)

After a run, assemble a Provenance Run Crate from the CWL and the per-step
records: prospective part from the CWL (as in the generated recipe),
retrospective part from the records' CreateActions, files linked to ports via
`exampleOfWork`. It should validate against `provenance-run-crate-0.6` at MUST
level (fixing the generic issues `runcrate`'s output has). When REANA produces
crates (change requests below), this becomes a fallback and the two must agree
on structure. Locally (`cwltool`), `runcrate` output is the reference to compare
against.

### Comparison

`compare` (name the builder's call): takes run crates or run identifiers, finds
each run's detector record and tracking-performance products through the
records, overlays efficiency and resolution curves, and writes a table of design
edits and headline numbers. Every curve's label names its detector record. Its
output is itself a recorded product with the compared runs' records as inputs.

### Restart planning

The successor of `plan.py`: given a run crate and a changed input (the detector
record), say which steps re-run and which products are reused, from the CWL graph
and the crate's `exampleOfWork` links. For the design loop this always says
"generator products reused, reconstruction onward re-runs"; the check exists so
DRPHub (or a person) can rely on the description, as before.

### REANA change requests (text, not code)

Ideas only, independent of our workflow (which is still changing):

1. **Provenance:** record it for CWL runs and produce a run crate for every run,
   failed ones included.
2. **Honest job status:** a job that exits non-zero is reported as failed.
3. **Isolated jobs:** each job gets its own working directory; jobs neither see
   nor copy each other's files.
4. **Current CWL engine:** keep the cwltool version recent.
5. **Later:** take workflow inputs as records (stage-in with checksum checks in
   the platform); restart part of a run from an earlier run's crate.

## Phases

Each phase gets its own plan and ends with something that runs.

1. **CWL at parity.** Explicit-I/O scripts, the CWL workflow and tools for the
   whole chain, per-step records, generated recipe crate, local `cwltool` run
   (where Key4hep is unavailable locally, `--validate` plus small-scale steps;
   the builder states what ran), validation on reana.cern.ch. Serial/Snakemake/
   Yadage specs removed at the end of this phase.
2. **Design loop.** Parametric detectors, tracking-performance step, the driver.
3. **Comparison and provenance.** Run crate assembly, comparison, restart
   planning on run crates.
4. **REANA requests.** The written requests, with the evidence from this
   document and phase 3's assembled crates as the target format.

## Left to the builder

- How a product and its record travel together in CWL types.
- Edit syntax details for designs; binning and resolution method; headline
  numbers.
- Tool and script names; driver and comparison CLI shape.
- Whether to reuse `runcrate`/`cwl-utils` code or write the crate generator.
- Exactly when in phase 1 the old specs are deleted.

## My calls (made without asking; correct me)

- Serial, Snakemake and Yadage specs are dropped, not kept in parallel.
- reana.cern.ch (Kubernetes) first; Compute4PUNCH after phase 3.
- b-tagging is out of scope until the tracking-performance loop works.
- Backgrounds are reconstructed from generator level in every run (no reco-level
  stage-in of backgrounds any more).
- CWL v1.0, because of REANA's engine.
- Generation and the design part are two sub-workflows under one top-level
  workflow; the loop submits only the design part.
- A per-sample product is a directory, its record lists every file.
- Detector stage-in is its own step that outputs card and settings as files.
- REANA's pinned cwltool is the authority for `--validate`.
- The five existing variants become design files that must reproduce their
  committed cards byte for byte.
- The driver authenticates with `REANA_SERVER_URL` / `REANA_ACCESS_TOKEN` and
  assembles crates for failed runs too.

## Open questions

- b-tagging phase: retrain the tagger per geometry, or use a proxy (e.g. IP
  significance of tracks in b-jets)? Decide when that phase starts.
- Where the background generator-level samples come from long-term (carried
  over from the previous design); the ZZ link remains unverified.
- Whether DRPHub wants per-product records, a run crate, or both (carried over).
- Which REANA version reana.cern.ch runs (`/api/info` needs a login).
