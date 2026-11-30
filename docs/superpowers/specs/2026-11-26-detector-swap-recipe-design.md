# Detector swap: a recipe that can be re-entered at any step

Status: draft for review, 2026-11-26

Builds on `2026-11-26-pluggable-data-steps-design.md` (records, stage-in,
stage-out, definitions) and what is on branch `reana`.

## Intent

Someone finds the final result of this REANA recipe (today the plots of the
`plots` step) and asks: *what if I had a better detector?* To answer it they
must re-run the Delphes reconstruction with a different detector, reuse the
generator-level samples, and re-run every step after reconstruction, for the
signal **and** the backgrounds, so the comparison is consistent.

That needs four kinds of provenance, together:

- **product-based**: every intermediate and final product is a record with an
  identifier, so it can be found, reused and cited
- **work-based**: every step is described, so one step can be swapped and the
  rest reused
- **retrospective**: what actually ran to make each product (existing
  `CreateAction`)
- **prospective**: the recipe itself, machine-readable: the steps, what each
  consumes and produces, and what defines each step

DRPHub will provide the actual restart of a workflow midway, based on what we
build. Our job is to make the recipe and its products describe themselves
well enough that DRPHub (or a person) can work out *where* to restart and
*what* to stage in.

The detector variants already in the repo (`Sim/ee/solutions/`:
`B05`, `nTrackHits25`, `Gas3_TimeSmear100ps`, `removedInnerVTXLayer`,
`allMuons`) are the test case: we act as users who bring one of these
detectors and evaluate how easy it is to plug in.

## Goals

1. **Detectors are records.** A detector is published as its own RO-Crate
   record with an identifier and a content-derived definition. It holds the
   Delphes card **and** its Delphes output-settings file as separate files;
   shared files (e.g. `edm4hep_IDEA.tcl`) are copied into each detector record
   so it is self-contained and its definition covers everything. The
   reconstruction step takes a detector record as an input, staged in like
   any sample. The repo publishes one detector record per existing card
   (IDEA baseline and the five variants).
1a. **Two ways to choose a detector, both supported:**
   - *Parameter (default path):* one run per detector; a run parameter
     `detector_record` (path or URL, default the IDEA record) selects the
     detector record. The step is not touched. Products of different runs
     never collide, because published products get per-run identifiers.
   - *Clone the step:* the user copies the reconstruction step (its recipe
     entry and its `reana.yaml` step) and names their detector in the copy.
     This is also the path when a user changes the step's code (other
     steering, other Delphes version). It must work without touching other
     steps, `samples.json` or analysis code.
2. **A recipe crate** (prospective description) in the repo describes the
   serial workflow: each step as a `HowToStep`, its inputs and outputs as
   `FormalParameter`s, the files and parameters that define it. Products'
   `CreateAction`s point at the step that made them.
3. **The step contract** is that recipe crate's inputs/outputs, at the level of
   **file layout and per-sample metadata** (as `inputs/<name>/` +
   `<name>.sample.json` today). A step that honours the contract of the step it
   replaces is a drop-in. Data steps check, when publishing or staging in, that
   what they handle matches the declared contract.
4. **Products at every step boundary are records**: generator output,
   reconstructed output, and the analysis products (stage 1, stage 2, plots),
   each with a `CreateAction` (retrospective) pointing at its step (work) and
   at the input products' identifiers (product lineage).
5. **Chained definitions.** A product's definition is derived from its step's
   definition (defining files + parameters, as today) **and** the definitions
   of its inputs. A new detector therefore changes the definitions of
   reconstruction and everything downstream, and nothing upstream: the
   generator products stay reusable and visibly so.
6. **Reconstruction per sample.** `sim-delphes` can run on the generator
   output of any sample (signal and backgrounds), not only the signal, with one generic steering file that takes the detector and the
   sample as inputs (the per-variant steering files differ only in card path
   and output name today).
7. **A plan check that stands in for DRPHub**: a small tool that, given the
   recipe crate, the available product records and a change (e.g. "detector
   record X instead of Y"), prints which steps must re-run and which products
   are staged in instead. It proves the description is sufficient; it does not
   run anything.
8. **The evaluation.** For each detector variant in the repo, play the user,
   once through each path of 1a: publish (or use) its detector record, choose
   it by parameter or by cloning the step, get the plan from the plan check,
   and prepare the serial run from reconstruction onward. Everything that can
   be checked without the Key4hep stack is checked by the builder (plan check,
   `run_local.py --dry-run`, `reana-client validate`, records, validators);
   the physics runs happen on reana.cern.ch, run by the user, and the results
   are written up together. Record every place that needed more than the
   contract promises. `allMuons` only adds a collection and is expected to
   pass without analysis changes. The write-up is a deliverable.
9. Products and the recipe use standard vocabulary: the recipe crate conforms
   to Workflow RO-Crate; run records conform to Process and Workflow Run Crate.
   `rocrate-validator` must pass all MUST checks of those profiles; SHOULD
   failures are reported, not required to be fixed.

## Non-goals

- Collection-level contract (which EDM4hep collections a step requires or
  provides). Deferred; noted as a known gap, because a detector that drops or
  renames a collection the analysis reads passes the file-level contract.
- Restarting workflows midway: DRPHub's job. We provide the description and
  the plan check, not the restart.
- Snakemake, CWL and yadage. Serial first; the others follow once the contract
  holds.
- Producing background generator-level samples. Assume they come from
  somewhere later (see Constraints).
- A limit step. The final product stays `plots`; a limit step is a later,
  separate addition that plugs in the same way.

## Anti-goals

- A contract only our scripts understand. The recipe must be readable as
  standard RO-Crate by tools that know nothing about this repo.
- Plugging in a detector that requires editing analysis code, other steps, or
  `samples.json`.
- A detector change that silently reuses stale downstream products. If a
  product depends on the detector, its definition must change with it.
- Hand-maintained duplication that drifts unnoticed: if the recipe crate and
  `reana.yaml` can disagree, a test must catch it.

## Constraints

- Everything from the previous design still holds: stdlib-only Python 3.9 for
  scripts in `Analysis/ee/reana/`, REANA 0.9 serial, student files untouched,
  identifiers `fcc-tutorial:...`, root `@id` = identifier, token rules
  (`S4P_TOKEN_HOSTS`, rulings R12–R14).
- **Generator-level samples (found after the design review).** The tutorial
  area publishes generator-level files at
  `https://fccsw.web.cern.ch/tutorials/gen-to-ana/bnl-cern-2026/gen/`:
  - `wzp8_ee_mumuH_Hbb_ecm240` and `p8_ee_WW_mumu_ecm240`: the same samples
    as the analysis uses. They get real generator records, and the swap is
    consistent for them.
  - ZZ: only `p8_ee_ZZ_mumu_ecm240` exists, while the analysis uses
    `p8_ee_ZZ_mumubb_ecm240` (probably `ZZ_mumu` with a Z->bb requirement;
    not confirmed). Decided with the user: use `p8_ee_ZZ_mumu_ecm240` as the
    ZZ generator record and **mark the ZZ generator->reco link as unverified,
    to be verified later**. The evaluation notes that the ZZ comparison may
    not be like-for-like.
  The placeholder rule below now applies only to samples without any
  generator-level file.
- Background generator-level samples without a published file:
  - **The default (IDEA) run keeps staging in today's reconstructed IDEA
    background records** as finished reconstruction products. They stay
    leaves with their existing description (no `CreateAction`); the default
    run must keep producing the same physics as today.
  - **Only a detector swap needs background generator samples.** Their
    records exist as placeholders: name, cross section, and a placeholder
    definition that is stable but says the generator recipe is unknown, and
    **no reachable location**. A swap run fails at their stage-in with a clear
    message. When real generator samples arrive, their records replace the
    placeholders; their definitions change, and so does everything downstream,
    which is correct.
  - Until then the evaluation runs reconstruction for the signal only and
    states that the comparison is therefore not yet consistent.
- Existing records and definition ids may be regenerated (the branch is not
  merged). A rerun with different seeds keeps its definition and gets a new
  identifier, as published records already do.

## Approaches considered

1. **Hand-maintained recipe crate in standard vocabulary** (chosen). One
   RO-Crate describes the steps (`HowToStep`), ports (`FormalParameter`) and
   defining files; stage-in/stage-out generalised to every boundary check
   products against it; engine specs stay as they are and call the data
   steps. Engine-neutral, readable by DRPHub and RO-Crate tools, extends what
   exists. Cost: can drift from `reana.yaml`; a cross-check test limits that.
2. **CWL as the contract.** `workflows/cwl/steps/*.cwl` already declare typed
   ports and Workflow RO-Crate supports CWL. Rejected: makes CWL the reference
   engine while DRPHub restarts the serial REANA workflow the users actually
   run.
3. **Generated from `reana.yaml` plus sidecar annotations.** Less drift, but
   serial commands are opaque shell, so the annotations become the contract in
   a homemade format.

The user picked 1, serial first, and B for detectors (a detector is a record,
not a parameter or a spec edit).

## Decided with the user

- Backgrounds are re-reconstructed with the new detector too; their
  generator-level samples are assumed obtainable later.
- DRPHub provides the midway restart.
- Detectors are records (option B).
- The contract stops at file layout and per-sample metadata; collections
  deferred.
- Recipe crate in standard vocabulary (approach 1), serial engine first.
- The repo's detector variants are the evaluation, played as users.
- Default run keeps staging in the reconstructed IDEA backgrounds; only a
  detector swap needs background generator samples.
- Detector chosen by run parameter **and** by cloning the step: both paths,
  user's preference.
- The builder checks everything possible without the Key4hep stack; the user
  runs the physics on reana.cern.ch.

## Calls made by the designer (check these)

- Placeholder background generator records: name, cross section, stable
  placeholder definition, no location.
- Regenerating existing records/definition ids is allowed; seeds do not enter
  definitions (as before), identifiers are per run.
- A detector record = card + output settings as files, shared files copied
  in.
- `allMuons` is expected to pass the file-level contract unchanged; a detector
  that removes a collection the analysis reads is the known gap.
- `rocrate-validator`: MUST checks pass, SHOULD failures reported.

## Left to the builder

- The exact JSON-LD of the recipe crate (Workflow RO-Crate +
  `HowToStep`/`FormalParameter`, as in the Provenance Run Crate's prospective
  part), and where it lives (e.g. `recipe/ro-crate-metadata.json`).
- Directory layout and naming at the new boundaries (generator output,
  detector, analysis products), keeping `inputs/<name>/` +
  `<name>.sample.json` for reconstructed samples so `stage1` is unchanged.
- How a step entry names its engine command, so cloning a step means copying
  one recipe entry and one `reana.yaml` step.
- Which analysis outputs are products (stage 1 per-sample outputs, stage 2
  histograms, plots) and how coarse they are; at least whatever a restart
  after reconstruction would need to stage in.
- How the generic Delphes steering file takes its inputs (k4run options or
  environment), and which detector record files feed it.
- The plan check's CLI and output format.
- How the cross-check between recipe crate and `reana.yaml` works.
- Format of the evaluation write-up (e.g.
  `docs/superpowers/evaluations/2026-11-26-detector-swap.md`).

## Open questions

- Where the background generator-level samples will come from (central
  production does not publish them for winter2023, as far as the FCC dicts
  show).
- Whether DRPHub expects a standalone Workflow Run Crate per run in addition
  to per-product records. to be decided.
