# Running on REANA

The FCC-ee e+e- -> Z(mu+mu-)H(bb) chain is described in [CWL](https://www.commonwl.org/)
(`cwlVersion: v1.0`, the version REANA's cwltool 3.1.20210628163208 runs). CWL is the only
workflow description in this repository. Submit from the repository root:

| REANA specification | Where | What it runs |
|---|---|---|
| [`reana-cwl.yaml`](reana-cwl.yaml) | reana.cern.ch (Kubernetes) | [`workflows/cwl/gentoana.cwl`](workflows/cwl/gentoana.cwl) with [`gentoana-job.yml`](workflows/cwl/gentoana-job.yml) |
| [`reana-c4p.yaml`](reana-c4p.yaml) | Compute4PUNCH | the same, wrapped by [`workflows/cwl/c4p.cwl`](workflows/cwl/c4p.cwl) (wlcg-wn image, `compute4punch` backend) |

```bash
reana-client run -w gentoana-zh-cwl -f reana-cwl.yaml
```

## Status

On reana.cern.ch (CWL engine 0.9.4, cwltool 3.1.20210628163208) reconstruction, analysis and
plots have run from generator-level records; the generation steps (WHIZARD, Pythia) have not
run on REANA yet. On Compute4PUNCH every job is held at input transfer: REANA lists each
directory of the workspace in `transfer_input_files`, which HTCondor's
`preserve_relative_paths` mishandles for nested directories (reported to REANA and HTCondor).
Stage-out to Storage4PUNCH has been tested against a local WebDAV server only; `root://`
locations are untested (the committed records are all https).

## The workflows

Every tool runs in `ghcr.io/key4hep/key4hep-images/alma9` (on Compute4PUNCH in `wlcg-wn`, the
only image on its allowlist, set by `c4p.cwl`); Key4hep and the FCCAnalyses process
dictionaries come from CVMFS (`sw.hsf.org`, `fcc.cern.ch`, switched on by
`workflow.resources.cvmfs`), set up by [`k4env.sh`](Analysis/ee/reana/k4env.sh) with the
`key4hep_release` parameter.

```
gentoana.cwl
  generate.cwl      gen-whizard -> gen-pythia            (signal bundle)
  stage-in-gen      scattered over the background generator records
  analysis.cwl      (step reco-ana)
    stage-in-detector, stage-in-model
    reco            per sample, scattered
    stage1 -> cut-variable-shapes -> stage2 -> plots
```

The tools are in [`workflows/cwl/tools/`](workflows/cwl/tools). `analysis.cwl` names its bundle
outputs `*_bundle` and `gentoana.cwl` its step `reco-ana`, not `analysis`: `cwltool --pack`
confuses a step or output with an input of the same id.

REANA's CWL engine runs all jobs of a run in one shared directory, copies that directory into
each job's output while other jobs are still writing, and reports a job as finished whatever
its exit code. So every tool works in a private hidden directory (`.job-XXXXXX`) and moves its
finished output into place with a single `mv` at the end. A failed job moves nothing, its
output glob matches nothing, and the workflow fails.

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
bundles `stage1`, `shapes`, `stage2` and `plots`. cwltool names a final directory output by its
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
is `IDEA`. The detector
card the reconstruction uses can only come from the staged detector record: no workflow or tool
input names a card path, and the reco record's input records include the detector record that
was staged. To swap the detector, point `detector` of the job file at another directory (a
change that re-runs from reconstruction on).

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
  `fcc-tutorial:<name>/<run-id>` for a published one.

There is no default Storage4PUNCH endpoint.

## The recipe crate

[`recipe/ro-crate-metadata.json`](recipe/ro-crate-metadata.json) is a Workflow RO-Crate that
describes the steps and ports of the CWL: steps `#step-<cwl step id>`, ports
`#port-<cwl step id>-<cwl port id>` with a bundle kind (`sample`, `product`, `record`, `file`,
`directory`, `parameter`), and the connections between them. It is generated, never edited by
hand; after any change of a step or port of the workflows, regenerate it from the repository
root:

```bash
python3 tools/make_recipe.py --cwl workflows/cwl/gentoana.cwl \
    --out recipe/ro-crate-metadata.json
```

The generator packs the CWL with a pinned cwltool (3.3.20261106131234) and produces byte-stable
output; a test regenerates it and fails on any difference.
[`recipe.py`](Analysis/ee/reana/recipe.py) reads and validates the crate.

### Tests

```bash
uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests -q
```

## Running locally

`cwltool workflows/cwl/gentoana.cwl - < workflows/cwl/gentoana-job.yml` from the
repository root runs the workflow without REANA; it needs CVMFS and the Key4hep image (x86_64).
