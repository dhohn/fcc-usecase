#!/usr/bin/env cwl-runner
# stage-in-detector: stage the files of the detector record in. The record is the
# only source of the Delphes configuration the reconstruction uses.
#
# The detector comes in as a Directory (e.g. Analysis/ee/detectors/IDEA) holding
# its single *-ro-crate-metadata.json and the files it lists: the record has a
# relative location, so its files must be mounted next to it, which a File input
# does not guarantee. Records with absolute https locations (stage-in-bundle) can
# come in as Files. The files are staged next to a copy of the record
# (record.json); the configuration files are separate outputs so that reco takes
# exactly these.
#
# Detector directory contract: the directory holds exactly one *-ro-crate-metadata.json
# (the detector record; zero or several fail the step), and the record lists the files
# delphes_card.tcl (the Delphes card) and output_settings.tcl (the Delphes output
# settings), which are the outputs `card` and `output_settings`. A record without them
# fails at the output collection, never silently falls back to another card.
cwlVersion: v1.0
class: CommandLineTool
label: stage-in-detector

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      DETECTOR: $(inputs.detector.path)

baseCommand: [bash, -c]
arguments:
  - |
    set -e
    # REANA runs every job of a run in one shared directory and copies all of it into each job's
    # output directory while other jobs are still writing there. So build everything in a private
    # (hidden) scratch directory and publish each output with one atomic mv at the end; on failure
    # nothing is published, the output glob matches nothing and the workflow fails (REANA reports
    # a job as finished whatever its exit code).
    O=$PWD
    cd "`mktemp -d "$O/.job-XXXXXX"`"
    P=$PWD/publish
    publish() { mkdir -p "$O/`dirname "$1"`"; mv "$P/$1" "$O/$1"; }
    set -- "$DETECTOR"/*-ro-crate-metadata.json
    if [ "$#" -ne 1 ] || [ ! -e "$1" ]; then
      echo "stage-in-detector: directory $DETECTOR must hold exactly one *-ro-crate-metadata.json" >&2
      exit 1
    fi
    python3 "$TOOLS/stage_in.py" --bundle "$1" "$P/detector"
    publish "detector"

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (stage_in.py and records.py)
  detector:
    type: Directory
    doc: >-
      Detector directory, e.g. Analysis/ee/detectors/IDEA: exactly one *-ro-crate-metadata.json
      (the detector record) and the files it lists, which must include delphes_card.tcl and
      output_settings.tcl

outputs:
  card:
    type: File
    outputBinding:
      glob: detector/delphes_card.tcl
  output_settings:
    type: File
    outputBinding:
      glob: detector/output_settings.tcl
  record:
    type: File
    doc: Copy of the detector record, an input record of the reconstruction
    outputBinding:
      glob: detector/record.json
