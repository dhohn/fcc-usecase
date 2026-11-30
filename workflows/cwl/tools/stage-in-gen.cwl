#!/usr/bin/env cwl-runner
# stage-in-gen: stage the files of one generator-level record into a sample
# bundle <sample>/ (the .gen.edm4hep.root file, sample.json, record.json).
#
# The sample is the one of samples.json whose "gen" record is this file (the
# ZZ sample and its generator record have different names, so the sample cannot
# be taken from the record's name). samples.json and the records directory are
# linked side by side in meta/ so that stage_in.py finds the records it names.
# The download is a job, not a CWL File input with an https location, for the
# reason given in stage-in-bundle.cwl.
cwlVersion: v1.0
class: CommandLineTool
label: stage-in-gen

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      RECORD: $(inputs.record.path)
      SAMPLES_JSON: $(inputs.samples_json.path)
      RECORDS: $(inputs.records.path)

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
    mkdir -p meta
    ln -s "$SAMPLES_JSON" meta/samples.json
    ln -s "$RECORDS" meta/records
    name=
    for n in `python3 "$TOOLS/samples.py" meta/samples.json all`; do
      gen=`python3 "$TOOLS/samples.py" meta/samples.json "$n" --gen-records`
      if [ "`basename "$gen"`" = "`basename "$RECORD"`" ]; then name=$n; fi
    done
    if [ -z "$name" ]; then
      echo "stage-in-gen: no sample of samples.json has the generator record `basename "$RECORD"`" >&2
      exit 1
    fi
    python3 "$TOOLS/stage_in.py" --bundle "$RECORD" "$P/stage-in-gen/`basename "$RECORD" .json`/$name" --key gen --samples meta/samples.json --sample "$name"
    publish "stage-in-gen/`basename "$RECORD" .json`/$name"
  - bash

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (stage_in.py, records.py, samples.py)
  record:
    type: File
    doc: A generator-level record, one of the "gen" records of samples.json
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records

outputs:
  gen_sample:
    type: Directory
    doc: Bundle <sample>/ (generator-level file, sample.json, record.json)
    outputBinding:
      glob: stage-in-gen/$(inputs.record.nameroot)/*
