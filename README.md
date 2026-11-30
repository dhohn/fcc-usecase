# fcc-usecase

An FCC-ee use case for record-based, reproducible workflows on REANA: the chain from
event generation through Delphes fast simulation to analysis, described once in CWL,
with every input and output a record (RO-Crate) and every run a Provenance Run Crate.

On top of the chain sits a detector-design loop: describe a detector variant as edits to
a baseline, submit it as one run, and compare its tracking performance (efficiency,
impact-parameter resolution) with earlier designs, each number traceable to its records.

Work in progress.

- [REANA.md](REANA.md): running the chain and the design loop on REANA
- [docs/superpowers/specs](docs/superpowers/specs): the design
- `workflows/cwl/`: the workflow; `tools/design_run.py`: prepare, submit, fetch, compare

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
