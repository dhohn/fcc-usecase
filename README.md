# fcc-usecase

An FCC-ee analysis chain (e+e- -> Z H, Z -> mu mu, H -> b b) on REANA, written in CWL, with
every input and output a record (RO-Crate) and every run assembled into a Provenance Run
Crate. On top of it, a detector-design loop compares the tracking performance of Delphes
detector variants.

## What it does

- **Chain:** generator-level samples (from records) -> Delphes reconstruction (`k4run`)
  -> `fccanalysis` stage 1, cut-variable shapes, stage 2 and plots, plus a tracking-performance
  step. `workflows/cwl/design-from-records.cwl`, submitted with `reana-design.yaml`.
- **Design loop:** a design file (`Analysis/ee/designs/*.json`) names a baseline detector and
  edits to its card. `tools/design_run.py` builds the detector, submits one REANA run per
  design, fetches the outputs into a run crate, and compares runs:

  ```
  python3 tools/design_run.py prepare Analysis/ee/designs/IDEA_B05.json
  python3 tools/design_run.py submit IDEA_B05
  python3 tools/design_run.py fetch IDEA_B05 results/IDEA_B05
  python3 tools/design_run.py compare results/IDEA_nominal results/IDEA_B05 --out results/compare
  ```

  `compare` writes efficiency and d0/z0 resolution curves against pT and a table of headline
  numbers, each labelled with its detector record.
- **Tracking performance:** efficiency for charged generator particles (headline number:
  pT > 1 GeV, |cos theta| < 0.7), d0/z0 resolution as the 68% half-width of the residuals in pT and
  |cos theta| bins. Tracks are matched to particles kinematically (same charge,
  dR < 0.01 against the truth direction at the perigee), because the reco-MC links written
  by k4SimDelphes in Key4hep 2026-04-08 are empty.

## Status

Run end to end on reana.cern.ch from generator records, for the designs `IDEA_nominal` and
`IDEA_B05`, with fetch and compare. Not run on REANA: the generation steps (WHIZARD, Pythia;
`workflows/cwl/gentoana.cwl`). Records are marked reproducible only for runs prepared from
a commit pushed to this repository. Details: [REANA.md](REANA.md).

Tests: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate --with matplotlib pytest tests`.

## Origin

This repository is adapted from the GenToAna tutorial by CERN and the GenToAna-Tutorial
authors, [HEP-FCC/LiveSoftwareTutorials](https://github.com/HEP-FCC/LiveSoftwareTutorials)
(commit [`f64ef1e`](https://github.com/HEP-FCC/LiveSoftwareTutorials/commit/f64ef1eb7133e2090c1b8f72187a8b1fac22eb8e)),
copyright (c) 2026 CERN, licensed CC BY-SA 4.0. The generation, simulation and analysis
material under `Gen/`, `Sim/` and `Analysis/` comes from it; the FCC-hh parts are kept
unchanged. Changes since: the CWL workflow and tools, the record and run-crate tooling, the
detector-design loop and the tracking-performance analysis. See [CITATION.cff](CITATION.cff).

## License

Like the material it is adapted from, this repository is licensed under the
[Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/)
license, see [LICENSE](LICENSE). Original material copyright (c) 2026 CERN; changes
copyright (c) 2026 David Hohn. The material is provided as is, without warranties (see
Section 5 of the license).

The Delphes detector cards (`*.tcl`; their authors are named in each card's header) come
from the [Delphes](https://github.com/delphes/delphes) project, which is distributed under
the GNU GPL v3; the IDEA variants under `Analysis/ee/detectors/` are modified copies.
