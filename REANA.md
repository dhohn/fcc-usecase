# Running the tutorial on REANA

The FCC-ee e+e- -> Z(mu+mu-)H(bb) chain is described in [CWL](https://www.commonwl.org/)
(`cwlVersion: v1.0`, the version REANA's cwltool 3.1.20210628163208 runs). CWL is the only
workflow description in this repository. There are two entry points, both submitted from the
repository root:

| REANA specification | CWL workflow | Job file | What it does |
|---|---|---|---|
| [`reana-cwl.yaml`](reana-cwl.yaml) | [`workflows/cwl/gentoana.cwl`](workflows/cwl/gentoana.cwl) | [`gentoana-job.yml`](workflows/cwl/gentoana-job.yml) | full chain: WHIZARD and Pythia for the signal, generator-level backgrounds staged in, then the design loop |
| [`reana-design.yaml`](reana-design.yaml) | [`workflows/cwl/design-from-records.cwl`](workflows/cwl/design-from-records.cwl) | [`design-job.yml`](workflows/cwl/design-job.yml) | no generation: all three samples are staged in at generator level, then the design loop |

```bash
reana-client run -w gentoana-zh-cwl -f reana-cwl.yaml
reana-client run -w design-idea -f reana-design.yaml
```

## Status: validated, not executed

What has been checked: the CWL validates with cwltool 3.1.20210628163208 (REANA's) and with
current cwltool; `reana-client validate` accepts both specifications; the test suite passes;
the non-Key4hep tools (stage-in of the three generator records, the model record and the IDEA
detector) ran locally with `cwltool --no-container`, see
[`docs/superpowers/evaluations/phase1/local-run.txt`](docs/superpowers/evaluations/phase1/local-run.txt).

What has **not** been executed anywhere, and is therefore unverified:

- every Key4hep step: WHIZARD, Pythia, the Delphes reconstruction (`k4run`), `fccanalysis`
  (stage 1, cut-variable shapes, stage 2, plots);
- `fccanalysis` loading the configurations in `Analysis/ee/analysis/` by path (`import env`
  relative to `__file__`, an absolute include path);
- the `k4run` property overrides of [`Sim/ee/reana/delphes_reco.py`](Sim/ee/reana/delphes_reco.py)
  (`--k4SimDelphesAlg.DelphesCard=`, `--k4SimDelphesAlg.DelphesOutputSettings=`);
- how REANA stages `Directory` inputs (the detector, records, tools);
- the link of the pre-simulated `p8_ee_ZZ_mumubb_ecm240` to the generator sample
  `p8_ee_ZZ_mumu_ecm240` (the record says `basedOnVerified: false`).

Your first `reana-client run -f reana-cwl.yaml` or `-f reana-design.yaml` is the first execution
of all of these. Run records claim the licence CC BY-SA 4.0 for now.

## The workflows

Every tool runs in `ghcr.io/key4hep/key4hep-images/alma9`; Key4hep and the FCCAnalyses process
dictionaries come from CVMFS (`sw.hsf.org`, `fcc.cern.ch`, switched on by
`workflow.resources.cvmfs`), set up by [`k4env.sh`](Analysis/ee/reana/k4env.sh) with the
`key4hep_release` parameter.

```
gentoana.cwl
  generate.cwl      gen-whizard -> gen-pythia            (signal bundle)
  stage-in-gen      scattered over the background generator records
  design.cwl        (gentoana.cwl) or design-from-records.cwl (all samples staged in)
    stage-in-detector, stage-in-model
    reco            per sample, scattered
    stage1 -> cut-variable-shapes -> stage2 -> plots
```

The tools are in [`workflows/cwl/tools/`](workflows/cwl/tools). `design.cwl` names its bundle
outputs `*_bundle`; this works around a `cwltool --pack` bug.

### Bundles

Data travels between steps as directories.

- A per-sample bundle is a directory named `<sample>` with the data files, `sample.json` (name,
  role, group, cross section, record, definition) and `record.json`.
- A product bundle (stage 1, shapes, stage 2, plots) is a directory with the output files and
  `record.json`.
- A record never lists `record.json` itself. A consuming step that finds a bundle without a
  `record.json`, or one that does not describe the files next to it, fails with a message naming
  the bundle.
- A record with relative locations (the detector records) must come in as a `Directory`, so
  that its files are mounted next to it. Records with https locations come in as files and are
  downloaded by a job (`stage-in-bundle`, `stage-in-gen`), not as CWL inputs with a URL, because
  cwltool would otherwise fetch them inside the workflow-engine pod where job pods cannot see
  them.

### Final outputs

`outputs/` in the workspace: `mumuH.log` (full chain only), one reconstructed bundle per
sample named after it (`outputs/<sample>`, the names in `samples.json`), and the product
bundles `stage1`, `shapes`, `stage2`, `plots`. cwltool names a final directory output by its
basename, so every product tool writes a bundle directory of its own name; the generator-level
signal bundle is internal (its name is the reconstructed bundle's). The analysis scripts in
[`Analysis/ee/analysis/`](Analysis/ee/analysis) take their paths from `ANA_*`-style environment
variables set by the tools and fail naming the variable when one is unset.

### Parameters

Set in the job file, or `reana-client run -p name=value` for the scalars except `ncpus` (an
`int`; `-p` values arrive as strings):

- `key4hep_release` (default `2026-04-08`)
- `ncpus`: threads for stage 1
- `whizard_seed` (4711), `pythia_seed` (4712): full chain only
- `stage_out_url` (default empty): Storage4PUNCH base URL for publishing; empty uploads nothing
- `git_commit` (default empty): commit of the files you submit, recorded for reproducibility
- `detector`: a directory of `Analysis/ee/detectors/`, see below

## Samples as data records

A sample is a record, not a URL in a script. Each sample has a record in
[`Analysis/ee/records/`](Analysis/ee/records), named `<name>-ro-crate-metadata.json`: a flat
[RO-Crate](https://www.researchobject.org/ro-crate/) 1.2 file (JSON-LD) that ro-crate-py loads.
It holds the identifier (`fcc-tutorial:<name>`), the physics metadata (`crossSection` in pb,
`ecm`, `kfactor`, `matchingEfficiency`, `numberOfEvents`, `detector`, `reaction`), the files with
size and `sha256`, and every location the files can be fetched from.
[`Analysis/ee/samples.json`](Analysis/ee/samples.json) says which samples the analysis uses
(`role`, `group`, `record`, and the generator-level `gen` record).

[`stage_in.py`](Analysis/ee/reana/stage_in.py) downloads a record's files, trying the locations in
order and checking size and `sha256` before a file is moved into place, so a failed download
leaves nothing behind. `--bundle RECORD DIR` writes a bundle (files plus `record.json`); with
`--key gen` it stages the generator-level files of a sample. It rejects file names that would
leave the target directory.

Token rules. A location that needs a token (`conditionsOfAccess: "bearer token"`) is used only
when `S4P_TOKEN` is set, and the token goes only to `https://` (or `root://`) hosts listed in
`S4P_TOKEN_HOSTS` (comma-separated `host` or `host:port`); it never appears in argv. Other
hosts are skipped with a message naming the host and the variable, and `http://` token
locations are always refused. `stage_out.py` applies the same rule to `--url`, and records
fetched by URL are fetched without a token first and with it only after a 401/403. `davs://` is
fetched as `https://`; `root://` uses `xrdcp` through `k4env.sh` and needs `KEY4HEP_RELEASE`
(unverified, the committed records are all https). To pass the secrets to a run:

```bash
reana-client secrets-add --env S4P_TOKEN=<token>
reana-client secrets-add --env S4P_TOKEN_HOSTS=<host of stage_out_url, e.g. host.example:443>
```

Your own files: [`make_record.py`](Analysis/ee/reana/make_record.py) hashes files and writes a
record (`--name`, `--location`, `--prop crossSection=...`, `--out`, files), then add the sample
to `samples.json`.

### Generator records

[`Analysis/ee/records/gen/`](Analysis/ee/records/gen) holds `wzp8_ee_mumuH_Hbb_ecm240`,
`p8_ee_WW_mumu_ecm240` and `p8_ee_ZZ_mumu_ecm240` (identifiers `fcc-tutorial:gen/<name>`, 10000
events each). A reconstructed record is `isBasedOn` its generator record. The ZZ generator
record has no cross section, and its link to `p8_ee_ZZ_mumubb_ecm240` is unverified: a ZZ reco
product carries `basedOnVerified=false` and a note.

### Detectors as records

A detector is a record in `Analysis/ee/detectors/<DET>/` (`<DET>-ro-crate-metadata.json`,
`delphes_card.tcl`, `output_settings.tcl`; identifier `fcc-tutorial:detector/<DET>`). The default
is `IDEA`; five variants from `Sim/ee/solutions/` are there too (`IDEA_B05`, `IDEA_allMuons`,
`IDEA_nTrackHits25`, `IDEA_Gas3_TimeSmear100ps`, `IDEA_removedInnerVTXLayer`). The detector
card the reconstruction uses can only come from the staged detector record: no workflow or tool
input names a card path, and the reco record's input records include the detector record that
was staged. To swap the detector, point `detector` of the job file at another directory (a
change that re-runs from reconstruction on). [`make_detector.py`](Analysis/ee/reana/make_detector.py)
writes a record for your own card.

[`Sim/ee/reana/delphes_reco.py`](Sim/ee/reana/delphes_reco.py) is the generic Delphes steering
file the reconstruction runs.

## Records of the products

Every producing step (`gen-pythia`, `reco`, `stage1`, `cut-variable-shapes`, `stage2`, `plots`)
writes the record of its product with [`stage_out.py`](Analysis/ee/reana/stage_out.py), into
the bundle as `record.json`. With `stage_out_url` set, the files and the record are also
published to Storage4PUNCH (WebDAV) at `<stage_out_url>/<name>/<run-id>/`, which it refuses to
overwrite; empty, nothing is uploaded and no token is needed.

- The definition of each record chains through the definitions of its input records (sorted
  ids), with `--input-bundle` for bundles (a bundle without a matching `record.json` fails,
  naming the bundle) and `--input-record` for single records, so a change upstream changes the
  definition downstream.
- The record names its recipe step and port (`--recipe`, `--step`, `--port`; a `ControlAction`
  links the run to the `HowToStep`). `stage_out.py` refuses to write when the product does not
  match its declared output port, e.g. a directory where a file port is declared.
- Provenance: a `CreateAction` with the spec as it was at `git_commit` (a pinned URL), every
  parameter, the image, the step and the fixed seeds. REANA workspaces are not git checkouts, so
  pass `-p git_commit=$(git rev-parse HEAD)` and push it; otherwise (or if the submitted files
  differ from that commit) the record says `reproducible: false` with a reason.
- Equivalence: a rerun gives statistically equivalent events, not the same files. Each record
  points to a definition `fcc-tutorial:def/<name>-<12 hex>` derived from the reaction, the
  `sha256` of cards and steering files, and the parameters except seeds, `ncpus` and
  `git_commit`. A reproduction is a new record naming the original (`IsVariantFormOf`).
- Identifiers: a dataset's `@id` is `fcc-tutorial:<name>` for a source record and
  `fcc-tutorial:<name>/<run-id>` for a published one. [`record_graph.py`](Analysis/ee/reana/record_graph.py)
  joins records on them (`--format mermaid|dot`).

Open questions: the Storage4PUNCH endpoint and where the token comes from are not settled, so
there is no default endpoint, and stage-out has only been tested against a local server.

## The recipe crate

[`recipe/ro-crate-metadata.json`](recipe/ro-crate-metadata.json) is a Workflow RO-Crate that
describes the steps and ports of the CWL: steps `#step-<cwl step id>`, ports
`#port-<cwl step id>-<cwl port id>` with a bundle kind (`sample`, `product`, `record`, `file`,
`directory`, `parameter`), and the connections between them. It is generated, never edited by
hand; after any change of a step or port of the workflows, regenerate it from the repository
root:

```bash
python3 tools/make_recipe.py --cwl workflows/cwl/gentoana.cwl \
    --cwl workflows/cwl/design-from-records.cwl --out recipe/ro-crate-metadata.json
```

The generator packs the CWL with a pinned cwltool (3.3.20261106131234) and produces byte-stable
output; a test regenerates it and fails on any difference.
[`recipe.py`](Analysis/ee/reana/recipe.py) reads and validates the crate.

## Design-loop entry

`reana-design.yaml` is the entry for changing the design (detector, later more) without
generating again: it takes the generator-level records of all three samples
(`gen_records` in `design-job.yml`) and runs reconstruction, analysis and plots. To try
another detector, edit `detector` in `workflows/cwl/design-job.yml` and submit again, or use the
driver described in the next section. Run crates, comparison and restart planning are
described at the end of the design-loop section.

## Design loop

The loop: describe a detector change in a small JSON file, let `tools/design_run.py` build the
detector and the run inputs, submit, fetch the tracking numbers, look at them, change the file,
repeat. Nothing here has run on REANA yet; see "What has not been run" below.

### 1. Write a design file

A design file lives in `Analysis/ee/designs/<name>.json` and is a list of edits against a
baseline detector (five worked examples are there). The fields are `name` (letters, digits,
`_ -` only, no `.` because REANA run names are `<name>.<run_number>`; it becomes `Analysis/ee/detectors/<name>/`), `baseline` (a detector directory,
relative to the repository root), `description`, `edits`, and optionally `approximates` (free
text, kept in the record). Example, field 1.5 T (IDEA has 2 T), a thinner innermost vertex layer, and 50 ps
instead of 30 ps timing:

```json
{
  "name": "IDEA_my_try",
  "baseline": "Analysis/ee/detectors/IDEA",
  "description": "IDEA with a 1.5 T field, a thinner innermost vertex layer, 50 ps timing",
  "edits": [
    {"set": {"module": null, "name": "B", "value": "1.5"}},
    {"geometry": {"label": "VTXLOW", "index": 0}, "set": {"thickness": "0.0005"}},
    {"replace": {"file": "card", "old": "(abs(eta) > 0.0 && abs(eta) <= 3.0)* 30E-12",
                 "new": "(abs(eta) > 0.0 && abs(eta) <= 3.0)* 50E-12", "count": 2}}
  ]
}
```

The edit kinds, applied in order, each must match or the run stops naming the edit by its
position (0 is the first) and kind. A typo cannot give you an unchanged detector: an edit that changes nothing (a `set` to the value already there, a `replace` with `old` equal to `new`) is refused, and so is a design whose edits together leave the card and output settings identical to the baseline. `"edits": []` is the explicit way to reproduce the baseline.

| Edit | Effect |
|---|---|
| `{"set": {"module": null, "name": "B", "value": "0.5"}}` | change `set B ...` at the top level of the card (outside any module); `"module": "TrackSmearing"` instead changes it inside that module instance. The line must exist exactly once. Single-line values only; a value that opens a block is refused, use `replace`. |
| `{"geometry": {"label": "VTXLOW", "index": 0}, "set": {"thickness": "0.0005"}}` | change columns of one row of the tracker geometry (`DetectorGeometry` of the `TrackCovariance` module). The row is the `index`-th (from 0) row with that label. Columns: `type label zmin zmax r thickness x0 n_meas stereo_up stereo_down reso_up reso_down flag`. |
| `{"geometry": {"label": "VTXLOW", "index": 0}, "remove": true}` | delete that row. |
| `{"geometry": {"after": {"label": "VTXLOW", "index": 1}}, "insert": [13 strings]}` | insert a new row after that one; the 13 values are the columns above, one token each. |
| `{"replace": {"file": "card", "old": "...", "new": "...", "count": 2}}` | exact text replacement in `card` (`delphes_card.tcl`) or `output_settings`; `old` must occur exactly `count` times. The way to edit anything the other kinds cannot, including multi-line text. |

Look in `Analysis/ee/detectors/IDEA/delphes_card.tcl` for the labels, module names and text to
match. Equal cards give equal detector definitions, so a design that changes nothing observable
is recognisable, and a design that changes only `output_settings` or only a global value still
gives a distinct detector record.

### 2. prepare

From the repository root:

```bash
python3 tools/design_run.py prepare Analysis/ee/designs/IDEA_my_try.json
```

This builds the detector with `make_detector.py --design` into
`Analysis/ee/detectors/IDEA_my_try/` (card, output settings and the record, which keeps the
baseline and your edits) and writes `runs/IDEA_my_try/design-job.yml` and
`runs/IDEA_my_try/reana.yaml` (`runs/` is not tracked by git). It refuses to overwrite an
existing detector directory unless you add `--force`; running it again with `--force` on the
same design gives byte-identical files. Without a baseline directory that has a card, output
settings and one record, or with an edit that matches nothing, it stops with the reason and
writes no run inputs.

`git_commit` goes into the job file only when everything the run uploads is committed, so
the run record can point at the exact files. Otherwise `prepare` warns and leaves it empty:
commit the new detector directory (and the design file), then run `prepare ... --force` again.

You can also build only the detector: `python3 Analysis/ee/reana/make_detector.py --design
Analysis/ee/designs/IDEA_my_try.json Analysis/ee/detectors/IDEA_my_try [--force]`.

### 3. submit and fetch

```bash
export REANA_SERVER_URL=...        # your REANA server
export REANA_ACCESS_TOKEN=...      # from your REANA profile
python3 tools/design_run.py submit IDEA_my_try        # reana-client run -w design-IDEA_my_try -f runs/IDEA_my_try/reana.yaml
python3 tools/design_run.py fetch IDEA_my_try results # download the outputs, assemble the run crate in results/
```

`fetch` is described under "Run crates" below. Both commands read the server and token from the
environment only (the token never goes on a command line) and stop with a message if one is missing. `prepare` never submits. Watch the run
with `reana-client status -w design-IDEA_my_try`. Rerunning with `reana-client run` directly
and the same file works too. Use a new `name` per variant: the workflow name is
`design-<name>`.

### 4. What you get: tracking performance

Besides the reconstruction bundles, stage 1, stage 2 and the plots, every design run produces
the bundle `outputs/tracking/` (CWL step `tracking-perf`, script
[`tracking_perf.py`](Analysis/ee/analysis/tracking_perf.py), arithmetic in
[`tracking_summary.py`](Analysis/ee/analysis/tracking_summary.py)) with `tracking_perf.root`
(histograms), `summary.json` and the usual `record.json`. Definitions:

- **Reference particles** (denominator): generator particles with `generatorStatus == 1`,
  non-zero charge, pT > 0.5 GeV and |cos theta| < 0.98. Delphes has no material secondaries, so
  these all come from the primary interaction or its decays.
- **Efficiency**: the fraction of them matched to a reconstructed charged particle with a
  track: same charge, dR(eta, phi) < 0.01, one-to-one, closest pairs first, comparing with the
  truth direction at the closest approach to the beam line (where a track reports it; the
  production direction would lose particles from displaced decays, more so in a stronger field:
  92.5% instead of 99.7% for the ZH signal in IDEA). This kinematic
  matching stands in for the reco-MC links, which k4SimDelphes in the pinned release
  (`2026-04-08`) writes empty: the fix (key4hep/k4SimDelphes#171, merged 2026-11-12) is not in
  any CVMFS build yet. `diagnostics` records the matching used and the number of links per
  sample, so the switch back to links will be visible in the records.
- **Resolution**: for matched tracks, the residual (track minus truth) of d0 and of z0 in
  micrometres. Truth is the helix computed from the particle's production vertex and momentum
  in the card's field (`magFieldBz` from the event; the step fails naming it if absent). The
  resolution is half the width of the central 68% interval of the residuals per bin, so tails do
  not inflate it.
- **Bins**: pT `[0.5, 1, 2, 5, 10, 20, 50, 100]` GeV and |cos theta| `[0, 0.5, 0.7, 0.9, 0.98]`. The
  last pT bin is an overflow bin, every particle with pT >= 50 GeV, labelled `50-inf` in
  `summary.json`.

`summary.json` has `samples`, `headline`, `bins` (per pT and |cos theta| bin: counts, efficiency,
number of residuals, d0 and z0 resolution), `per_sample` and `diagnostics`. `headline` and `bins`
are pooled over all the run's samples (ZH, ZZ and WW together, so they depend on the sample
mix); `per_sample` is `{<sample>: {"headline": ..., "bins": ...}}`, the same quantities for each
sample alone. The numbers to optimise are in `headline`:

- `efficiency_barrel_pt_gt_1`: efficiency for |cos theta| < 0.7 and pT > 1 GeV;
- `d0_resolution_um` and `z0_resolution_um`: resolution in |cos theta| < 0.7 for the pT bins
  `1-2`, `5-10` and `20-50` GeV.

The step fails rather than writing a zero: no reference particles or no matched track at all
stops the run with a message naming the sample.

How to read `diagnostics` (per sample): `d0_residual_median_um` and `z0_residual_median_um`
should be near 0; a clear offset points at a convention problem rather than a detector effect.
The d0 sign check is on displaced tracks (|truth d0| > 0.1 mm, `n_displaced` of them):
`d0_displaced_resolution_um` is their d0 residual width with the sign as is,
`d0_displaced_flipped_resolution_um` with the track d0 sign flipped. The first must be much
smaller than the second; the other way round means the sign convention is wrong. (Prompt tracks
have truth d0 near 0, so a flipped sign would not show in the headline.) The first REANA run
gave 8.2 um against 1001 um for the signal. `d0_truth_correlation`, the Pearson correlation of
track and truth d0, is also given, but a few long-lived decays with large d0 dominate it (it was
+0.15 in that run), so use the residual widths.

Every record of a run from the reco bundle on (reco, tracking, stage 1, stage 2, plots) carries
`detector` (the detector name) and `detectorDefinition` (the detector record's definition id) in
its physics, so a product says which detector it came from. A run whose input records reach one
record with two different detectors is refused.

### What has not been run

Everything above up to the generated files was checked at prepare level: building detectors
from design files, the refusal to overwrite, byte-identical regeneration, the generated job
file and specification (they reference only uploaded paths), and the failure of edits that
match nothing. Not run, and therefore unverified until your first run:

- the tracking script as a whole: the branch names of the EDM4hep output (`Particle`,
  `ReconstructedParticles`, `EFlowTrack` and their relation branches), the D0 sign and units of
  the track states (mm assumed), and the track relation. The step is expected to fail loudly,
  naming the missing column or collection, if one is wrong; fixing it is a change in
  `tracking_perf.py`, not in your design;
- every Key4hep step from the first chapters of this file (see Status above);
- `submit` and `fetch` themselves, against a real REANA server.

Compare designs by the `headline` of each run, checking the diagnostics first.

### Run crates

`fetch` brings a finished run home as a run crate:

```bash
python3 tools/design_run.py fetch IDEA_my_try results         # selective download
python3 tools/design_run.py fetch IDEA_my_try results --all   # also the reconstruction ROOT files
```

`results` must be new, empty, or the result of an earlier fetch of the same run (marked by
`results/.fetched`); a re-fetch clears the earlier bundles first, so no stale bundle hides a failed
step. A directory that is, or contains, the repository is refused. The download goes to
`results/.download` first and is refused if it contains any symbolic link or a top-level name
fetch owns (`inputs`, `records`, `ro-crate-metadata.json`). It makes `results` absolute (`reana-client` runs from the repository root), downloads the
selection in `DOWNLOAD` in [`design_run.py`](tools/design_run.py) (every `outputs/*/record.json`
and `sample.json`, all of `outputs/tracking` and `outputs/plots`; the reconstruction ROOT files
only with `--all`), moves `results/outputs/*` up into `results/`, and then writes
`results/inputs/` and runs [`run_crate.py assemble`](tools/run_crate.py). `inputs/` holds the
detector directory of the run (`detector/`: card, settings, detector record), the generator
and model records named in `runs/<name>/design-job.yml` (`gen-*.json`, `model-*.json`) and, in
`run/`, the design file and snapshots of `design-job.yml` and `reana.yaml` (listed in the crate as
files; the assembler reads records only from `inputs/*.json` and `inputs/detector/`). The detector record's definition id is checked against the
`detectorDefinition` of the fetched records: a mismatch is an error, the local detector was
re-prepared after the run. `results/ro-crate-metadata.json` is a Provenance Run Crate (profile
0.6) with a copy of every record in `results/records/`.

A declared output that did not arrive (a failed step) is a warning, not an error: the crate
marks the step with a `FailedActionStatus` and no `CreateAction`
(`run_crate.py`'s `missing_steps()` lists them). A run whose `git_commit` was empty gives a
crate saying `reproducible: false` with the reason, not one claiming a commit.

Unverified until a real run: that `reana-client download` keeps the workspace-relative path
(`outputs/<x>/...`, handled; a flat layout works too) and that it accepts the file selection
(directories and `*` globs). If it does not, change `DOWNLOAD` only; `--all` is the fallback.

### Comparing designs

```bash
python3 tools/design_run.py compare results_idea results_b05 --out cmp   # needs matplotlib for the plots; --no-plots without
# with matplotlib supplied by uv:
uv run --no-project --with matplotlib python tools/compare.py results_idea results_b05 --out cmp
```

reads only the run crates and the records in them, never folder names. `cmp/` gets
`comparison.json`, `table.md` (one row per run, the headline numbers), `efficiency_pt.pdf`,
`d0_resolution_pt.pdf` and `z0_resolution_pt.pdf` (`--no-plots` skips them) and `record.json`, a
product record based on every run's tracking record. Curves are labelled with the detector
record identifier and a short form of its edits. Runs with the same detector definition (same
cards, whatever the name) are one design with several runs; designs with identical cards under
different names are reported as identical detectors. If the runs used different generator
inputs or a different tracking script, the table says the curves are not like for like and
names what differs.

### Planning a restart

```bash
python3 tools/plan_restart.py results --change stage-in-detector:detector=Analysis/ee/detectors/IDEA_other --json
```

(`--recipe` defaults to the recipe crate.) For a changed input port, in the form
`step:port` or `#port-<step>-<port>`, it prints `rerun` (the steps owning a changed port and
everything downstream, in recipe order), `reuse` (the run's records the re-run steps read from
steps that do not re-run), `stage_in` (the same, per input port of a re-run step) and `changed`
(port to the identifier of what replaces it). A port the run never consumed fails and names the
available ports. This is the stand-in for DRPHub's restart service; it plans, it does not
submit.

### Tests

```bash
uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate --with matplotlib \
    pytest tests -q
```

`--with matplotlib` is needed for the plot test.

## What was removed, and why

Phase 1 moved the whole chain to CWL and removed the earlier descriptions: the serial
specifications (`reana.yaml`, `reana-c4p.yaml`, `reana-from-reco.yaml`, `Analysis/ee/reana.yaml`),
the Snakemake and yadage workflows and their specifications, `run_local.py` (a local runner for
the serial specs), `plan.py` (restart planning for the serial recipe) and the tests of all of
them. Two descriptions of the same chain drift apart (the Snakemake, yadage and earlier CWL specs accepted
`stage_out_url` and `git_commit` but did not record their products); CWL covers bundles, scatter over samples
and sub-workflows, and a recipe crate can be generated from it. Compute4PUNCH specifications
went with the serial ones and are not available until they are made for CWL. The history
is in git (branch `reana` and earlier commits of this branch). To run the CWL locally without
REANA, use `cwltool` with the job file on stdin from the repository root, for example
`cwltool workflows/cwl/design-from-records.cwl - < workflows/cwl/design-job.yml`; this needs
CVMFS and the Key4hep image, and has not been done.
