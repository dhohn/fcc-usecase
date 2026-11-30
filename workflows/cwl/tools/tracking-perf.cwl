#!/usr/bin/env cwl-runner
# tracking-perf: tracking efficiency and d0/z0 resolution of the reconstruction bundles
# (Analysis/ee/analysis/tracking_perf.py), then the record of the result. The scripts take
# every location from ANA_* environment variables; the per-sample reconstruction bundles
# (reco_samples) are linked into inputs/<sample>, and the record is chained to each of them.
# The output bundle is the directory tracking/.
cwlVersion: v1.0
class: CommandLineTool
label: tracking-perf

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      ANALYSIS: $(inputs.analysis.path)
      RELEASE: $(inputs.key4hep_release)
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
    mkdir -p inputs "$P/tracking" Analysis/ee workflows/cwl/tools recipe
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
    export ANA_SAMPLES_JSON="$SAMPLES_JSON" ANA_INPUT_DIR="$PWD/inputs" ANA_OUTPUT_DIR="$P/tracking"
    bash "$TOOLS/k4env.sh" "$RELEASE" python3 "$ANALYSIS/tracking_perf.py"
    python3 "$TOOLS/stage_out.py" --location "tracking/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step tracking-perf --port tracking --kind product --name tracking-performance --bundle-out "$P/tracking" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Analysis/ee/analysis/tracking_perf.py --definition-file Analysis/ee/analysis/tracking_summary.py "$@"
    publish "tracking"
  - bash

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh, stage_out.py and the modules it imports)
  analysis:
    type: Directory
    doc: Analysis/ee/analysis
  key4hep_release: string
  reco_samples:
    type: Directory[]
    doc: Per-sample reconstruction bundles
    inputBinding:
      position: 1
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
  tracking:
    type: Directory
    doc: Bundle of the tracking-performance result (tracking_perf.root, summary.json, record.json)
    outputBinding:
      glob: tracking
