# Pluggable data steps for the REANA workflows

Status: draft for review, 2026-11-26

## Intent

The REANA workflows of this tutorial hard-wire where their samples come from
(`curl` from `fccsw.web.cern.ch`) and what they are (cross sections in
`Analysis/ee/samples.json`). We want samples to be **data entities** in the
sense of FAIR Digital Objects: something with an identifier and metadata that a
data step turns into files, independent of the compute steps that use them.

Why:

- swap where samples come from (HTTP today, Storage4PUNCH via WebDAV or xrootd
  next, Rucio later) without touching compute steps
- reuse outputs between runs: a run can publish what it produced, and a later
  run (the same user's or someone else's) can consume it instead of
  regenerating it
- give students and other users building blocks: a sample is a record you can
  point at, a compute step is a step you can run on any sample that satisfies
  its input contract

This is an experiment in this repository to see what sticks. Integration with
PUNCH4NFDI's DRPHub and its registry comes later; the record format is chosen
so that it can map onto DRPHub's DataCite-based metadata model without a
rewrite.

## Goals

1. A per-sample **data record** (RO-Crate) that carries the sample's
   identifier, its physics metadata and every place it can be fetched from.
2. A **stage-in** data step that resolves records into the directory layout
   the analysis already reads, trying the listed access methods in order.
3. A **stage-out** data step that uploads chosen outputs to Storage4PUNCH and
   writes a record for them, so another run can stage them in.
4. Physics metadata travels with the data: swapping a sample's record also
   swaps its cross section. No silent mis-normalisation.
5. Stage-in and stage-out fully on the serial `reana.yaml` (CERN and C4P),
   `Analysis/ee/reana.yaml` and `run_local.py`. Snakemake, CWL and yadage get
   the minimal stage-in migration so they keep working; stage-out comes to
   them later.

## Non-goals

- Rucio access (later; the record format leaves room for it).
- EOS access.
- A catalog or registry service. Records are files; finding them is by path or
  URL for now.
- Persistent identifiers (DOI, Handle). Records get a local identifier; the
  field is there so a PID can replace it later.
- A spec builder that composes workflows from blocks (approach B, see below).
  Chain shapes stay hand-written specs.
- Changing the Gen, Sim or analysis physics.
- Rerunning a workflow to reproduce a missing dataset. That belongs to the
  DRPHub web app, which can read a record's provenance, submit the producing
  workflow (and, recursively, the workflows of its inputs) and register the
  result. This repo only makes sure every record it publishes carries
  provenance complete enough for that.

## Anti-goals

- Students having to understand RO-Crate, tokens or storage to run the
  tutorial. The default path (public HTTP samples, no token) must stay one
  `reana-client run` with no setup beyond today's.
- Anything that only works on the serial engine by construction. Snakemake is
  the next engine to support (see Snakemake constraints); the design must not
  require runtime decisions Snakemake cannot express.
- A second source of truth for a sample's cross section.

## Constraints

- REANA 0.9 (reana.cern.ch) and the PUNCH4NFDI REANA instance (C4P backend).
  Serial specs have no includes; one run is one spec; runs do not share a
  workspace. Reuse between runs therefore goes through external storage.
- Jobs run in `ghcr.io/key4hep/key4hep-images/alma9` (CERN) or `wlcg-wn` (C4P),
  with Key4hep from CVMFS. Available without Key4hep: `bash`, `curl`,
  `python3` (stdlib only). `xrdcp` comes with the Key4hep stack
  (`Analysis/ee/reana/k4env.sh`).
- Storage4PUNCH is reached via WebDAV (`davs://`, HTTPS with a bearer token)
  or xrootd (`root://` with a token). The token reaches jobs as a REANA secret
  (environment variable). The C4P specs already use the `HELMHOLTZ_TOP`
  secret (a mytoken for the REANA producer).
- `run_local.py` runs containers with `apptainer exec --cleanenv`, so secrets
  must be forwarded explicitly.
- Snakemake on REANA is 7.32 (see REANA.md): it must know every output path
  when it parses the workflow, and its remote-file support predates storage
  plugins.

## Approaches considered

- **A. Data records + stage-in/stage-out steps (chosen).** Records describe
  samples; a generic stage-in step materialises them into `inputs/`; an
  optional stage-out step publishes outputs and writes records. Compute steps
  are unchanged apart from reading metadata from the per-sample files.
  Chain shapes stay one hand-written spec each.
- **B. A plus a spec builder.** Steps become blocks with declared inputs and
  outputs; a script composes `reana.yaml` (and the other engines) from a chosen
  chain. Real compute-side building blocks and an end to ten near-duplicate
  specs, at the cost of a tool to maintain and a layer between students and
  REANA. Deferred: can be built on top of A if A sticks.
- **C. Snakemake as the composition layer.** Rules as blocks, remote files as
  inputs. Rejected: REANA's Snakemake 7.32 predates storage plugins, and serial
  and CWL users would get nothing.

## Design

### Contract between data steps and compute steps

The contract is what the analysis already relies on, made explicit:

- every sample `<name>` listed in `samples.json` has its files in
  `Analysis/ee/inputs/<name>/` (one or more `*.edm4hep.root` files;
  fccanalysis reads a directory per process)
- next to it, `Analysis/ee/inputs/<name>.sample.json` holds the merged
  metadata the analysis needs for that sample (`role`, `group`,
  `crossSection`, and the identifier of the record it came from).
  It sits beside the directory, not inside it, so fccanalysis never sees it as
  an input file.

Data steps write both. Compute steps read only these. Anything that produces
`inputs/<name>/` (stage-in, or `sim-delphes` in the full chain) also writes
`inputs/<name>.sample.json`. One file per sample, so parallel jobs (Snakemake,
CWL, yadage) never write the same file.

### `samples.json`: the analysis's choice of samples

`samples.json` stays the single place where a user says *which* samples the
analysis uses and how they are grouped and drawn. Each sample entry has:

- `role` (`signal` / `background`) and `group`, as today
- `record`: path (relative to `samples.json`) or HTTPS URL of the sample's
  data record. Every sample has one, including the signal.

`crossSection` is no longer in `samples.json`; it comes only from the record.
One `samples.json` serves both the full chain and the analysis-only spec.
Whether a run *produces* a sample or *stages it in* is decided by the spec,
not by `samples.json`:

- the analysis-only spec stages in all samples
- the full chain stages in the backgrounds and simulates the signal; after
  `sim-delphes` it runs `stage_in.py --metadata-only` for the signal, which
  writes `inputs/<signal>.sample.json` from the same record without fetching
  any files

So the signal's cross section has one source (its record) in both runs.
Reusing a published signal means pointing the signal's `record` at the
published record; the full chain then simulates the signal again but uses that
record's metadata, which is the same physics.

`groups` (labels, colours) stay as they are.

### The data record

One RO-Crate per sample, stored as a detached crate (RO-Crate 1.2 naming,
`<name>-ro-crate-metadata.json`). Records for the three current samples live in
`Analysis/ee/records/`.

The root `Dataset` carries:

| Field | Meaning |
|---|---|
| `identifier` | local identifier now (e.g. `fcc-tutorial:p8_ee_WW_mumu_ecm240`), a PID later |
| `name`, `description`, `license`, `datePublished`, `creator` | DataCite-mappable descriptive metadata |
| `additionalProperty` | physics metadata as `PropertyValue`s, see Vocabulary |
| `hasPart` | the sample's files |
| `distribution` | where the sample can be fetched from: one `DataDownload` per location |
| `exampleOfWork` | the sample definition this dataset realises (see Equivalence) |
| `CreateAction` | provenance: the run that produced it, complete enough to rerun (see Provenance) |
| `isBasedOn` | the input datasets the producing run staged in, and nothing else |

Each file in `hasPart` is a `File` with `name`, `contentSize` and `sha256`. A
file carries no URL itself: in schema.org `distribution` exists only on
`Dataset`, and a `File` (`MediaObject`) has a single `contentUrl`.

Locations are modelled on the sample, as DataCite-style catalogs do. Each
`DataDownload` in the `Dataset`'s `distribution` is one copy of the whole
sample:

- `contentUrl`: the base URL of that copy, ending in `/`. A file's URL at that
  location is the base URL plus the file's `name`.
- `conditionsOfAccess`: `"bearer token"` when the location needs the
  Storage4PUNCH token; absent for public locations.

The URL scheme selects the access method: `https://` (public HTTP, or WebDAV
when `conditionsOfAccess` asks for a token), `davs://` (WebDAV with a token),
`root://` (xrootd with a token). A Rucio DID can later be one more
`DataDownload` with its own scheme.

Sketch (values illustrative):

```json
{ "@id": "#p8_ee_WW_mumu_ecm240", "@type": "Dataset",
  "identifier": "fcc-tutorial:p8_ee_WW_mumu_ecm240",
  "additionalProperty": [
    {"@type": "PropertyValue", "name": "crossSection", "value": 0.25792, "unitText": "pb"}
  ],
  "hasPart": [{"@id": "#p8_ee_WW_mumu_ecm240.edm4hep.root"}],
  "distribution": [
    {"@type": "DataDownload",
     "contentUrl": "https://fccsw.web.cern.ch/tutorials/gen-to-ana/bnl-cern-2026/delphes/p8_ee_WW_mumu_ecm240/"},
    {"@type": "DataDownload",
     "contentUrl": "davs://<storage4punch>/<base>/p8_ee_WW_mumu_ecm240/<run-id>/",
     "conditionsOfAccess": "bearer token"}
  ] }
{ "@id": "#p8_ee_WW_mumu_ecm240.edm4hep.root", "@type": "File",
  "name": "p8_ee_WW_mumu_ecm240.edm4hep.root",
  "contentSize": "…", "sha256": "…" }
```

The analysis needs `crossSection`; the other properties are for people and for
later DRPHub harvesting.

### Vocabulary

HEP has no single controlled vocabulary for dataset metadata. The records use
the established pieces for each part:

- **Property names** follow FCC's `procDict` keys, so values go into
  `fccanalysis` without renaming: `crossSection`, `kfactor`,
  `matchingEfficiency`, `numberOfEvents`. Plus `ecm`, `detector` and
  `reaction` for the descriptive ones.
- **Units** use QUDT URIs in `unitCode` where QUDT has the unit, and always
  `unitText` for people. Checked against the QUDT unit vocabulary
  (`https://qudt.org/vocab/unit/`, 2026-11-26):
  - `ecm`: `unitCode` `http://qudt.org/vocab/unit/GigaEV` (exists, UCUM
    `GeV`), `unitText` `GeV`
  - `crossSection`: QUDT has `unit:BARN` but no picobarn. Values stay in pb
    (what `procDict` and the analysis use), with `unitText` `pb` and no
    `unitCode`. If QUDT adds a picobarn unit, or DRPHub prescribes one, it
    goes in `unitCode` then. Converting values to barn to fit QUDT is
    rejected: it would break the direct hand-over to `fccanalysis`.
  - counts (`numberOfEvents`) and factors (`kfactor`, `matchingEfficiency`)
    are dimensionless and carry no unit.
- **Process**: `reaction` holds a HEPData reaction string
  (e.g. `E+ E- --> Z0 H`, then the decays as in HEPData's conventions).
  Optionally `finalStatePdgIds`: the PDG Monte Carlo numbers of the final
  state (e.g. `[13, -13, 5, -5]`).
- **Topic**: the root `Dataset`'s `keywords` include PhySH concept URIs
  (`https://physh.org/`) for the subject; the builder picks the concepts.

When DRPHub publishes its discipline-specific vocabulary, the names and URIs
inside the records change to its terms; the record structure stays.

### Stage-in

A stdlib-only Python script `Analysis/ee/reana/stage_in.py`:

```
stage_in.py <samples.json> <dest-dir> [<name> ...]
```

For each sample named on the command line (default: all in `samples.json`):

1. load the record (file or HTTPS URL)
2. for each file in `hasPart`, try the `distribution` locations in order
   (base URL + file name) until one succeeds; write to
   `<dest-dir>/<name>/<file name>`
3. verify `sha256` (and size); a mismatch fails the step
4. write `<dest-dir>/<name>.sample.json`

`stage_in.py --metadata-only <samples.json> <dest-dir> <name>` does step 1
and 4 only. The full chain runs it right after `sim-delphes`.

Access methods:

- `https://` without token: `curl -fsSL --retry 3`, as `fetch_inputs.sh` does
  today
- `https://` / `davs://` with token: `curl` with
  `Authorization: Bearer <token>` (`davs://` rewritten to `https://`)
- `root://`: `xrdcp` with the token in `BEARER_TOKEN` (WLCG token discovery),
  run through `k4env.sh` because `xrdcp` comes from the Key4hep stack

The token comes from an environment variable (see Tokens). A distribution that
needs a token is skipped with a log line when no token is set, so public
records keep working without any secret.

If no location delivers a file, stage-in fails with a message giving the
record identifier and, when the record has a `CreateAction`, the producing
repository, commit, spec and parameters, so the user (or DRPHub) knows what
to rerun. Stage-in never reruns anything itself.

`fetch_inputs.sh` and the `fetch-backgrounds` / `fetch-inputs` steps are
replaced by stage-in. `samples.py` keeps printing names by role (it now reads
`samples.json` for names and roles only).

### Stage-out

A stdlib-only Python script `Analysis/ee/reana/stage_out.py`:

```
stage_out.py <dest-base-url> <record-out> <name> <dir-or-files...> --meta key=value ...
```

1. upload the files to `<dest-base-url>/<name>/<run-id>/` on Storage4PUNCH
   (WebDAV `PUT` with the token; `davs://`). `<run-id>` is the REANA workflow
   name and run number when available, else a UTC timestamp. Stage-out
   refuses to write if that directory already exists, so a published record
   never has its files replaced underneath it.
2. compute `sha256` and size
3. write a record with the upload location as a `DataDownload`, the given
   physics metadata, and a `CreateAction` as described in Provenance
4. the record goes to `<record-out>` in the workspace (declared as a workflow
   output, so `reana-client download` fetches it) and is also uploaded next
   to the data, so a later run can stage in from its URL directly

In the full chain, stage-out is an optional final step that publishes the
simulated signal (`inputs/<signal>/`) with metadata copied from the signal's
record (`inputs/<signal>.sample.json`) and provenance pointing at this run.
It runs only when the `stage_out_url` parameter is non-empty, so the default
run needs no token.

### Provenance

Every record stage-out writes has a `CreateAction`, modelled as in the
Workflow Run RO-Crate profiles, so a tool (DRPHub first) can rerun the
producing workflow without a human reading logs:

| Field | Content |
|---|---|
| `result` | the record's `Dataset` |
| `instrument` | the spec as a `ComputationalWorkflow`: `@id` the spec's URL at the commit (`https://github.com/HEP-FCC/LiveSoftwareTutorials/blob/<commit>/reana.yaml`), `codeRepository`, `version` = commit, `programmingLanguage` = REANA serial (a local `ComputerLanguage` entity) |
| `object` | every parameter value as it ran (`PropertyValue`s, not the defaults), and the identifiers of the records the run staged in |
| output location | the step and workspace path the dataset came from (e.g. `sim-delphes`, `Analysis/ee/inputs/<signal>/`) |
| environment | the container image as the spec names it, and its digest when known; the Key4hep release |
| `startTime`, `endTime`, `agent` | when and by whom (REANA user if available) |

Rerunnable only from a pushed commit. The REANA workspace is not a git
checkout, so the commit reaches the job as a parameter, `git_commit`, set at
submit time (`-p git_commit=$(git rev-parse HEAD)`). Stage-out marks the
record `"reproducible": false` (an `additionalProperty`) and logs why when
`git_commit` is empty, unknown on the remote, or the submitted workspace
differs from it (checked by comparing the `sha256` of the spec's
`inputs.files` with the files at that commit).

A rerun yields a statistically equivalent dataset, not the same files: the
generator cards set no seeds. A reproduction is therefore a new record, never
a replacement (see Equivalence). To make reruns comparable, the seeds become
workflow parameters (`whizard_seed`, `pythia_seed`, `delphes_seed`) with fixed
defaults, passed to the steps and recorded in `object`. This is a small change
to the Gen and Sim steps of every spec; the physics configuration stays the
same. If a seed cannot be set from the command line or the spec (for example
Delphes through `k4run`), it stays fixed in its card and the record says so.

The three tutorial samples were not produced by this repository. Their
records describe their origin (FCC central production, winter2023) in
`description` and have no `CreateAction`; they are not rerunnable from here.

### Equivalence

schema.org has no "statistically equivalent" property (`sameAs` claims the
same entity, `isBasedOn` claims derivation from the data). Equivalence is
modelled through a shared **sample definition**:

- each record contains a `CreativeWork` holding the physics-level identity:
  `reaction`, `ecm`, the `sha256` of every card and steering file the
  producing steps read, and every parameter except seeds, `ncpus` and
  `git_commit`. Its identifier is derived from that content:
  `fcc-tutorial:def/<name>-<first 12 hex of sha256 of the canonical JSON>`.
  Changing a card or a physics parameter gives a new definition, so two runs
  can only share one if they used the same recipe. A PID can replace the
  identifier later.
- every `Dataset` points to its definition with `exampleOfWork`. Two
  datasets with the same definition are equivalent; no pairwise list is kept
- a reproduction also names the dataset it reproduces, as an
  `additionalProperty` `relationType` `IsVariantFormOf` with the original's
  identifier, which maps one-to-one onto DataCite related identifiers for
  DRPHub
- `IsIdenticalTo` replaces `IsVariantFormOf` only when every file's `sha256`
  matches the original

The definition is also what DRPHub reruns from: it is the recipe, independent
of any single run.

### Reuse between runs

Run 1 (full chain) publishes its signal with stage-out and keeps the record.
Run 2 (analysis only) points its signal's `record` in `samples.json` at that
record (path in the repo, or its URL on Storage4PUNCH) and stages it in like
any other sample. Nothing else changes. If run 1's files are gone, run 2's
stage-in fails with run 1's provenance in the message, and DRPHub (later) can
rerun run 1 from the record.

### Tokens and authorisation

Storage4PUNCH has no granular authorisation for now: any valid token can read
and write everything. So:

- one REANA secret, `S4P_TOKEN` (placeholder name), holds a Storage4PUNCH
  access token; stage-in and stage-out send it as a bearer token. No mytoken
  exchange in the steps. If the token later has to come from `HELMHOLTZ_TOP`
  or similar, only the token lookup in the two scripts changes.
- the endpoint is a parameter, `stage_out_url` (default empty, so stage-out
  is skipped). There is no default endpoint in the repo until a real one is
  known.
- published records list `davs://` (and, if the endpoint offers it,
  `root://`) locations with `conditionsOfAccess: "bearer token"`. Anyone with a token can
  stage them in; that is what reuse by other users relies on.
- the three tutorial samples are not mirrored now; their records list the
  public HTTPS URLs only.
- `run_local.py` forwards `S4P_TOKEN` into the container (it uses
  `--cleanenv`), taking it from the host environment.

### Analysis scripts

Only `Analysis/ee/solutions/02_selection_and_hist.py` reads `crossSection`; it
reads it from `inputs/<name>.sample.json` instead of `samples.json`. The other
solutions and top-level scripts read `samples.json` for names, roles and
groups only, which does not change.

The student-facing files and instructions stay as they are: the exercise
scripts (including the `crossSection: FILLME` in
`Analysis/ee/02_selection_and_hist.py`) and the `.md` pages with their
`wget` instructions. Consequence: someone who follows the `wget` path by hand
and then runs the *solution* stage 2 has no `.sample.json` files. The solution
then fails with a message naming the missing file and the command that writes
it (`python3 reana/stage_in.py --metadata-only samples.json inputs <name>`).

### Specs

- `reana.yaml`: `fetch-backgrounds` becomes `stage-in` for the backgrounds;
  `sim-delphes` is followed by `stage_in.py --metadata-only` for the signal;
  optional `stage-out` at the end (a shell `if` on `stage_out_url` inside the
  step, since serial has no optional steps). New parameter: `stage_out_url`
  (default empty). `input_url` is removed (the records hold the URLs).
- `Analysis/ee/reana.yaml`: `fetch-inputs` becomes `stage-in` for all
  samples.
- `inputs.files` gain `stage_in.py`, `stage_out.py` and the records directory;
  `fetch_inputs.sh` is deleted.
- `run_local.py`: forwards the token variable; otherwise unchanged.
- `reana-c4p.yaml`: same changes as `reana.yaml`.
- Snakemake, CWL, yadage (CERN and C4P): because the analysis scripts change,
  these must change in the same phase or they break. Minimal migration only:
  their fetch step/rule/stage calls `stage_in.py` per sample instead of
  `fetch_inputs.sh`, their sim step also runs `stage_in.py --metadata-only`, and
  `input_url` is dropped. No stage-out there yet. Snakemake gets the
  per-sample structure described below.

### Snakemake constraints (next engine)

The design must stay expressible in Snakemake, so:

- stage-in works per sample (`stage_in.py ... <name>`), so a Snakemake rule
  can have one job per sample with output `inputs/<name>/` (a `directory()`
  output, since the file names inside come from the record)
- sample names and roles come from `samples.json` alone, readable at parse
  time without network access; records are only read at run time
- per-sample metadata lives in its own file (`inputs/<name>.sample.json`),
  so parallel jobs never write the same file

### Documentation

`REANA.md` gets a section on records, stage-in, stage-out and reuse, and the
Parameters and Outputs sections are updated.

## Decided by the user

- Approach A.
- Start in this repo; integrate with DRPHub later.
- Storage4PUNCH via WebDAV and xrootd with a token; no EOS; Rucio later.
- Keep Snakemake in mind as the next engine.
- Student instructions and exercise files stay unchanged.
- Storage4PUNCH endpoint and token are placeholders for now; no granular
  authorisation (everyone reads and writes everything).
- Reproducing missing datasets is DRPHub's job (in its web app); records here
  carry the provenance it needs.

## Left to the builder

- Exact RO-Crate JSON-LD (context, `conformsTo`, profile) as long as the
  fields above are present and it validates with `rocrate` (ro-crate-py).
- Order of `distribution` locations when a record lists several (document the choice).
- Whether the analysis scripts merge per-sample files themselves or a tiny
  shared helper does it.
- Log format, retry counts, error messages.
- Tests for stage-in/stage-out against a local HTTP server.
- How `stage_in.py` gets the Key4hep release for `xrdcp` (environment variable
  or argument).
- CWL/yadage wiring of the `.sample.json` files between steps (they do not
  share `inputs/` the way serial does).
- `license` and `creator` values in the three committed records (neutral
  values, no license claim, unless the FCC owners say otherwise); `sha256`,
  size and `numberOfEvents` measured from the files.

## Open questions

- Real Storage4PUNCH endpoint and token source, to replace the placeholders
  before stage-out is tested end to end.
