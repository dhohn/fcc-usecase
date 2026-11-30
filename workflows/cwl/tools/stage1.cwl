#!/usr/bin/env cwl-runner
# stage1: fccanalysis run Analysis/ee/analysis/stage1.py, then the record of the ntuples.
#
# The scripts take every location from ANA_* environment variables. FCCAnalyses
# expects ANA_INPUT_DIR/<sample>/*.root, so the per-sample reconstruction bundles
# (reco_samples, one directory per sample, named after it) are linked into
# inputs/<sample>. The flavour-tagging files are taken from the staged model bundle.
# The record is chained to the reconstruction bundles and the model bundle.
# The output bundle is the directory stage1/ (ANA_OUTPUT_DIR and --bundle-out): final
# output directories are relocated by their basename, so every product bundle has its
# own name.
cwlVersion: v1.0
class: CommandLineTool
label: stage1

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      ANALYSIS: $(inputs.analysis.path)
      RELEASE: $(inputs.key4hep_release)
      NCPUS: $(inputs.ncpus)
      MODEL: $(inputs.model.path)
      SAMPLES_JSON: $(inputs.samples_json.path)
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
    mkdir -p inputs "$P/stage1" Analysis/ee workflows/cwl/tools recipe
    for d in "$@"; do
      ln -s "$d" "inputs/`basename "$d"`"
      shift
      set -- "$@" --input-bundle "$d"
    done
    ln -s "$ANALYSIS" Analysis/ee/analysis
    ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"
    ln -s "$TOOL_CWL" "workflows/cwl/tools/$TOOL_CWL_NAME"
    ln -sf "$WORKFLOW_CWL" "workflows/cwl/$WORKFLOW_CWL_NAME"
    ln -s "$RECIPE" recipe/ro-crate-metadata.json
    export ANA_SAMPLES_JSON="$SAMPLES_JSON" ANA_INPUT_DIR="$PWD/inputs" ANA_OUTPUT_DIR="$P/stage1" ANA_INCLUDE="$ANALYSIS/functions.h" ANA_FLAVTAG_JSON="$MODEL/fccee_flavtagging_edm4hep_wc_v1.json" ANA_FLAVTAG_ONNX="$MODEL/fccee_flavtagging_edm4hep_wc_v1.onnx"
    bash "$TOOLS/k4env.sh" "$RELEASE" fccanalysis run "$ANALYSIS/stage1.py" --ncpus "$NCPUS"
    python3 "$TOOLS/stage_out.py" --location "stage1/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step stage1 --port stage1 --kind product --name stage1-ntuples --bundle-out "$P/stage1" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --param ncpus="$NCPUS" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Analysis/ee/analysis/stage1.py --definition-file Analysis/ee/analysis/functions.h --input-bundle "$MODEL" "$@"
    publish "stage1"
  - bash

inputs:
  reco_samples:
    type: Directory[]
    doc: Per-sample reconstruction bundles
    inputBinding:
      position: 1
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh, stage_out.py and the modules it imports)
  analysis:
    type: Directory
    doc: Analysis/ee/analysis
  key4hep_release: string
  ncpus: int
  model:
    type: Directory
    doc: Staged flavour-tagging model bundle
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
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
  stage1:
    type: Directory
    doc: Bundle of the stage-1 ntuples (record.json inside)
    outputBinding:
      glob: stage1
