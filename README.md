# fcc-usecase

The FCC-ee GenToAna chain (e+e- -> Z H, Z -> mu mu, H -> b b) on REANA, written in CWL, with
every input and output a record (RO-Crate).

## What it does

```
gen-whizard -> gen-pythia ---------+
stage-in-gen (backgrounds) --------+-> reco (Delphes, per sample) -> stage1 -> stage2 -> plots
stage-in-detector, stage-in-model -+                                       -> cut-variable-shapes
```

The signal is generated with WHIZARD and Pythia; the backgrounds are staged in at generator
level from their records. All samples are reconstructed with the IDEA Delphes card and analysed
with `fccanalysis` (stage 1, cut-variable shapes, stage 2, plots). Every producing step writes
the record of its product, chained to the records of its inputs.

```
reana-client run -w gentoana-zh -f reana.yaml
```

## Layout

```
reana.yaml      the REANA specification (CWL, reana.cern.ch)
samples.json    the samples of the analysis and their records
workflow/       gentoana.cwl -> generate.cwl, analysis.cwl; gentoana-job.yml; tools/*.cwl
gen/            WHIZARD card, Pythia card and steering
sim/            Delphes steering (delphes_reco.py)
detectors/IDEA/ Delphes card and output settings, with their record
analysis/       fccanalysis stage 1, cut-variable shapes, stage 2, plots
records/        records of the samples (generator level in gen/) and the tagging model
lib/            k4env.sh (Key4hep from CVMFS) and the record helpers (stage_in, stage_out, ...)
tests/
```

## Status

The whole chain, from WHIZARD to the plots, has run on reana.cern.ch. Details:
[REANA.md](REANA.md).

Tests: `uv run --no-project --python 3.9 --with pytest --with pyyaml --with rocrate pytest tests`.

## Origin

This repository is adapted from the GenToAna tutorial by CERN and the GenToAna-Tutorial
authors, [HEP-FCC/LiveSoftwareTutorials](https://github.com/HEP-FCC/LiveSoftwareTutorials)
(commit [`f64ef1e`](https://github.com/HEP-FCC/LiveSoftwareTutorials/commit/f64ef1eb7133e2090c1b8f72187a8b1fac22eb8e)),
copyright (c) 2026 CERN, licensed CC BY-SA 4.0. The generation cards and steering, the Delphes
card and the analysis under `gen/`, `sim/`, `detectors/` and `analysis/` come from it; the tutorial's
exercises, solutions and FCC-hh parts are not included here. Changes since: the CWL workflow
and tools, the records of samples, detectors and products. See [CITATION.cff](CITATION.cff).

## License

Like the material it is adapted from, this repository is licensed under the
[Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/)
license, see [LICENSE](LICENSE). Original material copyright (c) 2026 CERN; changes
copyright (c) 2026 David Hohn. The material is provided as is, without warranties (see
Section 5 of the license).

The Delphes detector cards (`*.tcl`; their authors are named in each card's header) come
from the [Delphes](https://github.com/delphes/delphes) project, which is distributed under
the GNU GPL v3; `detectors/IDEA/delphes_card.tcl` is a copy of its IDEA card.
