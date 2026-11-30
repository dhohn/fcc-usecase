#!/usr/bin/env cwl-runner
# stage2: fccanalysis final Analysis/ee/analysis/stage2.py, then the record of the histograms.
#
# Reads the stage-1 bundle (ANA_INPUT_DIR) and each sample's cross section from
# ANA_SAMPLE_META_DIR/<sample>.sample.json: the sample.json of every
# reconstruction bundle (reco_samples, named after the sample) is linked there. The
# record is chained to the stage-1 bundle and to every reconstruction bundle (the cross
# sections come from them). The output bundle is the directory stage2/.
cwlVersion: v1.0
class: CommandLineTool
label: stage2

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      ANALYSIS: $(inputs.analysis.path)
      RELEASE: $(inputs.key4hep_release)
      STAGE1: $(inputs.stage1.path)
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
    mkdir -p meta "$P/stage2" Analysis/ee workflows/cwl/tools recipe
    for d in "$@"; do
      ln -s "$d/sample.json" "meta/`basename "$d"`.sample.json"
      shift
      set -- "$@" --input-bundle "$d"
    done
    ln -s "$ANALYSIS" Analysis/ee/analysis
    ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"
    ln -s "$TOOL_CWL" "workflows/cwl/tools/$TOOL_CWL_NAME"
    ln -sf "$WORKFLOW_CWL" "workflows/cwl/$WORKFLOW_CWL_NAME"
    ln -s "$RECIPE" recipe/ro-crate-metadata.json
    export ANA_SAMPLES_JSON="$SAMPLES_JSON" ANA_INPUT_DIR="$STAGE1" ANA_OUTPUT_DIR="$P/stage2" ANA_SAMPLE_META_DIR="$PWD/meta"
    bash "$TOOLS/k4env.sh" "$RELEASE" fccanalysis final "$ANALYSIS/stage2.py"
    python3 "$TOOLS/stage_out.py" --location "stage2/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step stage2 --port stage2 --kind product --name stage2-histograms --bundle-out "$P/stage2" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Analysis/ee/analysis/stage2.py --definition-file Analysis/ee/analysis/functions.h --input-bundle "$STAGE1" "$@"
    publish "stage2"
  - bash

inputs:
  reco_samples:
    type: Directory[]
    doc: Per-sample reconstruction bundles (their sample.json is read)
    inputBinding:
      position: 1
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh, stage_out.py and the modules it imports)
  analysis:
    type: Directory
    doc: Analysis/ee/analysis
  key4hep_release: string
  stage1:
    type: Directory
    doc: Stage-1 ntuples bundle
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
  stage2:
    type: Directory
    doc: Bundle of the scaled histograms (record.json inside)
    outputBinding:
      glob: stage2
