#!/usr/bin/env cwl-runner
# stage-in-bundle: stage the files of one RO-Crate record into a bundle directory
# (the files, plus record.json, a copy of the record).
#
# The download runs as a job rather than as CWL File inputs with an https
# location: cwltool would fetch those inside the REANA workflow-engine pod,
# outside the shared workspace, where the job pods cannot see them.
# Only for records with absolute (https) locations; a record with relative
# locations must come in as a Directory (see stage-in-detector).
#
# Used for the flavour-tagging model record; its output is called `model`.
cwlVersion: v1.0
class: CommandLineTool
label: stage-in-bundle

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      RECORD: $(inputs.record.path)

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
    python3 "$TOOLS/stage_in.py" --bundle "$RECORD" "$P/model"
    publish "model"

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (stage_in.py and records.py)
  record:
    type: File
    doc: The record to stage in

outputs:
  model:
    type: Directory
    doc: The record's files and record.json
    outputBinding:
      glob: model
