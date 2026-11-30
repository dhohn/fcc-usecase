#!/usr/bin/env cwl-runner
# reco: Delphes reconstruction of one generated sample, then its record.
#
# gen_sample is a per-sample bundle (<sample>/ with the *.edm4hep.root file,
# sample.json and record.json). The output is the bundle <sample>/ with the
# reconstructed file, sample.json and record.json, written by stage_out.py; its
# record is based on the generator bundle and on the detector record that was
# staged for the card and output settings.
#
# stage_out.py reads the sample's source record through samples.json and the
# records directory, which are linked side by side in meta/. The tools it
# reads files from by repository path (the steering file, the recipe crate, the
# spec) are linked there too, so the record names those paths and their hashes.
cwlVersion: v1.0
class: CommandLineTool
label: reco

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      RELEASE: $(inputs.key4hep_release)
      STEERING: $(inputs.steering.path)
      GEN_SAMPLE: $(inputs.gen_sample.path)
      CARD: $(inputs.card.path)
      OUTPUT_SETTINGS: $(inputs.output_settings.path)
      DETECTOR_RECORD: $(inputs.detector_record.path)
      SAMPLES_JSON: $(inputs.samples_json.path)
      RECORDS: $(inputs.records.path)
      RECIPE: $(inputs.recipe.path)
      SPEC: $(inputs.spec.path)
      SPEC_NAME: $(inputs.spec.basename)
      TOOL_CWL: $(inputs.tool_cwl.path)
      TOOL_CWL_NAME: $(inputs.tool_cwl.basename)
      WORKFLOW_CWL: $(inputs.workflow_cwl.path)
      WORKFLOW_CWL_NAME: $(inputs.workflow_cwl.basename)
      STAGE_OUT_URL: $(inputs.stage_out_url)
      GIT_COMMIT: $(inputs.git_commit)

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
    name=`basename "$GEN_SAMPLE"`
    set -- "$GEN_SAMPLE"/*.edm4hep.root
    if [ "$#" -ne 1 ] || [ ! -e "$1" ]; then
      echo "reco: bundle $GEN_SAMPLE must hold exactly one *.edm4hep.root file" >&2
      exit 1
    fi
    genfile=$1
    mkdir -p "$P/reco/$name" meta Sim/ee/reana workflows/cwl/tools recipe
    ln -s "$SAMPLES_JSON" meta/samples.json
    ln -s "$RECORDS" meta/records
    ln -s "$STEERING" Sim/ee/reana/delphes_reco.py
    ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"
    ln -s "$TOOL_CWL" "workflows/cwl/tools/$TOOL_CWL_NAME"
    ln -sf "$WORKFLOW_CWL" "workflows/cwl/$WORKFLOW_CWL_NAME"
    ln -s "$RECIPE" recipe/ro-crate-metadata.json
    bash "$TOOLS/k4env.sh" "$RELEASE" k4run "$STEERING" --EventDataSvc.input="$genfile" --OutputWriter.filename="$P/reco/$name/$name.edm4hep.root" --k4SimDelphesAlg.DelphesCard="$CARD" --k4SimDelphesAlg.DelphesOutputSettings="$OUTPUT_SETTINGS"
    python3 "$TOOLS/stage_out.py" --location "reco/$name/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step reco --port reco_sample --kind sample --name "$name" --samples meta/samples.json --bundle-out "$P/reco/$name" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --fixed-seed "Delphes RandomSeed is set in the card of the detector record" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Sim/ee/reana/delphes_reco.py --input-bundle "$GEN_SAMPLE" --input-record "$DETECTOR_RECORD"
    publish "reco/$name"
  - bash

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh, stage_out.py and the modules it imports)
  key4hep_release: string
  steering:
    type: File
    doc: Sim/ee/reana/delphes_reco.py
  gen_sample:
    type: Directory
    doc: Per-sample generator bundle, named after the sample
  card:
    type: File
    doc: Delphes configuration, from stage-in-detector
  output_settings:
    type: File
    doc: Delphes output settings (.tcl), from stage-in-detector
  detector_record:
    type: File
    doc: The staged detector record, from stage-in-detector
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records, the sample records samples.json names
  recipe:
    type: File
    doc: The recipe crate
  spec:
    type: File
    doc: The workflow file, recorded as the spec of the run
  tool_cwl:
    type: File
    doc: This tool's own CWL file, a definition file of the record
  workflow_cwl:
    type: File
    doc: The workflow that runs this tool (design.cwl), a definition file of the record
  stage_out_url:
    type: string
    default: ""
  git_commit:
    type: string
    default: ""

outputs:
  reco_sample:
    type: Directory
    doc: Bundle <sample>/ (reconstructed file, sample.json, record.json)
    outputBinding:
      glob: reco/$(inputs.gen_sample.basename)
