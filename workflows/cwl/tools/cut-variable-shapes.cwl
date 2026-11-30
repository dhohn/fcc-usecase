#!/usr/bin/env cwl-runner
# cut-variable-shapes: shapes of the cut variables (Analysis/ee/analysis/cut_vars.py)
# from the stage-1 ntuples, then the record of the shape plots. The output bundle is the
# directory shapes/.
cwlVersion: v1.0
class: CommandLineTool
label: cut-variable-shapes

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
    mkdir -p "$P/shapes" Analysis/ee workflows/cwl/tools recipe
    ln -s "$ANALYSIS" Analysis/ee/analysis
    ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"
    ln -s "$TOOL_CWL" "workflows/cwl/tools/$TOOL_CWL_NAME"
    ln -sf "$WORKFLOW_CWL" "workflows/cwl/$WORKFLOW_CWL_NAME"
    ln -s "$RECIPE" recipe/ro-crate-metadata.json
    export ANA_SAMPLES_JSON="$SAMPLES_JSON" ANA_INPUT_DIR="$STAGE1" ANA_OUTPUT_DIR="$P/shapes"
    bash "$TOOLS/k4env.sh" "$RELEASE" python3 "$ANALYSIS/cut_vars.py"
    python3 "$TOOLS/stage_out.py" --location "shapes/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step cut-variable-shapes --port shapes --kind product --name cut-variable-shapes --bundle-out "$P/shapes" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Analysis/ee/analysis/cut_vars.py --input-bundle "$STAGE1"
    publish "shapes"
  - bash

inputs:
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
  shapes:
    type: Directory
    doc: Bundle of the cut-variable shape plots (record.json inside)
    outputBinding:
      glob: shapes
