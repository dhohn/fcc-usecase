> Note (2026-11-27): the serial, Snakemake and Yadage specs this evaluation covers (`reana.yaml`, `reana-from-reco.yaml`, `run_local.py`, `plan.py`) were removed in phase 1 of the CWL migration. The commands named below no longer exist; CWL is the only workflow description now, see REANA.md.

# Evaluation: swapping the detector through RO-Crate records

Date: 2026-11-26. Spec: `docs/superpowers/specs/2026-11-26-detector-swap-recipe-design.md`.
Artifacts: `docs/superpowers/evaluations/detector-swap/`.

The question: can a user bring each of the five detector variants of the tutorial
(`IDEA_B05`, `IDEA_allMuons`, `IDEA_nTrackHits25`, `IDEA_Gas3_TimeSmear100ps`,
`IDEA_removedInnerVTXLayer`) to the REANA workflow, and how much do they have to
touch? Two paths were tried: the **parameter path** (point `detector_record` at the
variant's record) and the **clone path** (copy the `sim-delphes` step and the
recipe entry and change the copy).

## What was verified, and what was not

Verified (dry-run and validate level, on this machine):

- `plan.py` output for each variant (saved as `plan-<variant>.json`).
- `run_local.py -f reana-from-reco.yaml --dry-run -p detector_record=<record>` for each
  variant: the commands are generated with the variant's record (`dry-<variant>.txt`
  keeps the relevant lines).
- `stage_in.py --record <record> <dir>` stages in `delphes_card.tcl` and
  `output_settings.tcl` for all six detector records (size and sha256 checked).
- `reana-client validate` (0.9.6, Python 3.11) on `reana-from-reco.yaml` and `reana.yaml`.
- The clone path (below), including the drift checks and `plan.py`.
- The full test suite.

**Not** verified:

- No `k4run` execution anywhere: no Key4hep stack locally. Nothing here shows that a
  variant's events differ from IDEA's, or that a run succeeds.
- The two Delphes property overrides (`--k4SimDelphesAlg.DelphesCard=`,
  `--k4SimDelphesAlg.DelphesOutputSettings=`) in `Sim/ee/reana/delphes_reco.py` have never
  been executed. A real run on reana.cern.ch is their first execution; if the algorithm
  does not expose these property names, `sim-delphes` fails right there.
- The ZZ link, see below.
- There is no Compute4PUNCH counterpart of `reana-from-reco.yaml`; the restart works on
  reana.cern.ch only. A C4P restart spec still has to be written.
- `reana-client validate` has no `-p` option, so validation covers the spec with its default
  record, not each variant. The per-variant check is the dry-run.
- Licence: run records claim the repository's CC BY-SA 4.0 licence for now (the validator's
  default profile requires a root licence). This is the current choice; a data licence
  can replace it later.
- The conformance test (`tests/test_conformance.py`, roc-validator 0.14.0) passes the
  Workflow RO-Crate 1.0/1.1, Process Run Crate 0.6 and Workflow Run Crate 0.6 profiles at
  MUST level, except `workflow-ro-crate-1.1_2.1`, which is skipped: a validator bug
  (its shapes use `bioschemas.org/terms/ComputationalWorkflow`, while the RO-Crate contexts
  map to `bioschemas.org/ComputationalWorkflow`).

## Results

| Variant | Differs from IDEA by | Parameter path | Clone path | What the contract did not cover |
|---|---|---|---|---|
| `IDEA_B05` | `set B 0.5` (IDEA: 2.0) in the card; output settings unchanged | One `-p detector_record=...`. plan: rerun `sim-delphes`..`plots`; dry-run and stage-in fine. No other file touched. | Copy of step and recipe entry: see below | Nothing found at this level |
| `IDEA_allMuons` | card adds `MuonFilter/muons MuonRaw Muon` branch; **output settings** add `MuonRaw` to `MuonCollections` | Same, one parameter. | See below | The record says nothing about **collections**: the variant adds `MuonRaw`, and nothing checks that stage 1 or the analysis uses or ignores it. The detector record's `output_settings.tcl` is the only place it appears. |
| `IDEA_nTrackHits25` | `NMinHits 25` (IDEA: 6) | Same | not tried | Nothing found |
| `IDEA_Gas3_TimeSmear100ps` | `GasOption 3` (IDEA: 0) and time smearing 100 ps (IDEA: 30 ps) in two places of the card | Same | not tried | Nothing found |
| `IDEA_removedInnerVTXLayer` | one VTXLOW layer removed from the card (the line `1 VTXLOW -0.0965 ...`) | Same | not tried | Nothing found |

Parameter path, all five: files touched = none (the record directories already exist in
the repository); steps needed = one `-p` flag, and submitting `reana-from-reco.yaml`
instead of `reana.yaml`. Nothing failed at dry-run level. The plan is the same for all
five and is what `reana-from-reco.yaml` implements:

- rerun: `sim-delphes`, `stage1`, `cut-variable-shapes`, `stage2`, `plots`
- unchanged: `gen-whizard`, `gen-pythia`
- superseded: `stage-in-backgrounds`: its backgrounds were reconstructed with IDEA, so all
  three samples are reconstructed again from their generator-level records
- stage in: the new detector record, and the three generator records
  (`fcc-tutorial:gen/wzp8_ee_mumuH_Hbb_ecm240`, `.../p8_ee_WW_mumu_ecm240`, `.../p8_ee_ZZ_mumu_ecm240`)

Manual steps beyond "point at the record": none for the five variants. To add a sixth
variant, run `make_detector.py` (see REANA.md); the exact `make_detector.py` commands that
made the five records were not kept in the repository.

### The ZZ link is unverified

`p8_ee_ZZ_mumubb_ecm240` (the pre-simulated background used by the analysis) is linked to
the generator record `p8_ee_ZZ_mumu_ecm240`. That link is **not verified**: the reco record says
`basedOnVerified=false` with a note. The generator record has no cross section. The
consequence for the swap: when the detector changes, the ZZ background is
reconstructed again from `p8_ee_ZZ_mumu_ecm240`, so the swapped result is only as good
as that link. If that generator sample is not what the pre-simulated sample came from, the ZZ
background in a swapped run differs from the IDEA run for a reason that has nothing to do
with the detector. The link is to be verified later. The generator records have 10000
events each, matching the reco records.

### The collection-level gap

`IDEA_allMuons` adds the `MuonRaw` collection to the output. The detector record
describes the card and output settings as files; it does not say which collections the
output then holds. A downstream step that reads `MuonRaw` cannot learn from the records
that only the `allMuons` variant provides it, and stage 1 as it is does not read it. A
collection-level contract is out of scope here.

## Clone path (`IDEA_B05`, `IDEA_allMuons`)

Done with `detector-swap/make_clone.py`, which copies `sim-delphes` in a copy of
`reana-from-reco.yaml` (`reana-clone-<variant>.yaml`, as the brief says) and in a copy of the
recipe crate (`recipe-clone-<variant>.json`); the originals are not edited. The recipe
describes the steps of `reana.yaml`, not those of `reana-from-reco.yaml`, so the two copies
never had the same step list (see the drift finding). The script rewrites the spec with
PyYAML, so the copy has no comments.

What had to be touched:

- Spec copy: a new step (`sim-delphes-b05`) with the record path written in place of
  `${detector_record}`, `--step sim-delphes-b05` in its `stage_out.py` call, **and** a
  copy of `stage-in-detector` (`stage-in-detector-b05`, staging to `work/detector-b05/`)
  with the card paths of the new step changed to match: in `reana-from-reco.yaml` the card
  comes from `work/detector/`, which `stage-in-detector` fills from the
  `detector_record` parameter, so pinning the record alone would still reconstruct with
  the default card.
- Recipe copy: a new `HowToStep`, its input and output ports (3), parameters (4), the two
  `ParameterConnection`s, the `position` of every later step (+1) and the main entity's
  `step` list.

Findings:

- **The clone runs side by side, not instead.** In a serial spec both `sim-delphes`
  steps write `Analysis/ee/inputs/<name>/`, so the later one overwrites the first, and
  stage 1 onwards sees one of them. A real parallel branch needs `stage1` to `plots`
  cloned too (and their records). Not attempted.
- **Drift checks do not see a clone.** `tests/test_recipe.py` reads fixed paths (`reana.yaml`,
  `recipe/ro-crate-metadata.json`). With both clones present, `tests/test_recipe.py` and
  `tests/test_specs.py` pass (20 passed) without having looked at them. Run by hand on the
  clone pair (`check_clone.py`, `clone-drift-checks.txt`): `test_recipe_matches_reana_yaml`-style
  step-name equality cannot hold for `reana-from-reco.yaml` at all, clone or not: the recipe
  has `gen-whizard`, `gen-pythia` and `stage-in-backgrounds`, the spec has `stage-in-gen`,
  `stage-in-detector` (and the clone's `stage-in-detector-<x>`). On the steps present in
  both, `test_parameters_are_the_ones_the_commands_use` fails for the clone step: the recipe
  entry still lists `detector_record`, while the spec copy no longer uses it. Nothing
  makes the user edit the recipe copy to match.
- **`plan.py` does not handle the clone by name.** `--change detector=<record>` matches the input port
  `detector` of both steps, and `plan.py` stops: `cannot tell which of the inputs
  #port-sim-delphes-b05-gen-samples, #port-sim-delphes-gen-samples the record
  fcc-tutorial:gen/p8_ee_WW_mumu_ecm240 belongs to`. With the full port id
  (`--change "#port-sim-delphes-b05-detector=<record>"`) it works: rerun
  `sim-delphes-b05`, `stage1`..`plots`, and `sim-delphes` is reported as *superseded*
  (`plan-clone-fullportid-IDEA_B05.txt`). The second run in that file, with no generator records,
  gives an empty `gen-samples` list.
- **`stage_out.py`** refuses the clone's step against the original recipe (`step
  'sim-delphes-b05' is not in recipe ...`); with the recipe copy it gets as far as the port
  layout check (`clone-stage-out.txt`). The spec copy has to point `--recipe` at the recipe
  copy (not done in `reana-clone-*.yaml`, which still say `recipe/ro-crate-metadata.json`).
- `reana-client validate` and `run_local.py --dry-run` accept the clone specs
  (`clone-run.txt`): REANA's validator knows nothing about the recipe.

Conclusion: the clone path takes about a dozen coordinated edits in two files that nothing
checks against each other, and it only becomes a separate branch if five steps are cloned.
The parameter path takes one flag. Cloning is only worth it to change something other
than the detector.

## Running each variant on reana.cern.ch

From the repository root, with `REANA_SERVER_URL` and `REANA_ACCESS_TOKEN` set.
Generator-level samples are downloaded from the locations in their records.

```bash
reana-client run -f reana-from-reco.yaml -w gentoana-zh-idea-b05    -p detector_record=Analysis/ee/detectors/IDEA_B05/IDEA_B05-ro-crate-metadata.json
reana-client run -f reana-from-reco.yaml -w gentoana-zh-idea-allmuons -p detector_record=Analysis/ee/detectors/IDEA_allMuons/IDEA_allMuons-ro-crate-metadata.json
reana-client run -f reana-from-reco.yaml -w gentoana-zh-idea-ntrackhits25 -p detector_record=Analysis/ee/detectors/IDEA_nTrackHits25/IDEA_nTrackHits25-ro-crate-metadata.json
reana-client run -f reana-from-reco.yaml -w gentoana-zh-idea-gas3 -p detector_record=Analysis/ee/detectors/IDEA_Gas3_TimeSmear100ps/IDEA_Gas3_TimeSmear100ps-ro-crate-metadata.json
reana-client run -f reana-from-reco.yaml -w gentoana-zh-idea-novtx -p detector_record=Analysis/ee/detectors/IDEA_removedInnerVTXLayer/IDEA_removedInnerVTXLayer-ro-crate-metadata.json
```

Also run the IDEA record once the same way as a reference. Add
`-p stage_out_url=... -p git_commit=$(git rev-parse HEAD)` to publish the records.
The first run is also the first test of the Delphes property overrides.

## Physics results

(To be filled in from the user's own reana.cern.ch runs: per variant, the cut flow of
`outputs/stage2` and the plots, compared with the IDEA reference.)
