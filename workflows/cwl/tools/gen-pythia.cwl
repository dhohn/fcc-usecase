#!/usr/bin/env cwl-runner
# gen-pythia: shower and hadronise the LHE events, force H -> bb, write EDM4hep
# MCParticles, then the record of the generator-level product.
#
# The Pythia card reads "Beams:LHEF = mumuH.lhe" from the working directory, so
# the LHE file, the steering file and a seeded copy of the card (the seed lines
# appended) are placed there under their own names. The unseeded definition
# files are linked under their repository paths (Gen/ee/...), which is where
# the record names them.
#
# The product is the bundle <signal>/ (the .gen.edm4hep.root file, sample.json
# and record.json); the record is based on the generator-level record of the
# sample (samples.json "gen", found through the records directory linked next
# to samples.json in meta/).
cwlVersion: v1.0
class: CommandLineTool
label: gen-pythia

hints:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      RELEASE: $(inputs.key4hep_release)
      LHE: $(inputs.lhe.path)
      STEERING: $(inputs.steering.path)
      CARD: $(inputs.card.path)
      WHIZARD_CARD: $(inputs.whizard_card.path)
      WHIZARD_SEED: $(inputs.whizard_seed)
      PYTHIA_SEED: $(inputs.seed)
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
    mkdir -p meta Gen/ee workflows/cwl/tools recipe
    ln -s "$SAMPLES_JSON" meta/samples.json
    ln -s "$RECORDS" meta/records
    ln -s "$WHIZARD_CARD" Gen/ee/mumuH.sin
    ln -s "$CARD" Gen/ee/mumuH_Hbb.cmd
    ln -s "$STEERING" Gen/ee/pythia_gen.py
    ln -s "$SPEC" "workflows/cwl/$SPEC_NAME"
    ln -s "$TOOL_CWL" "workflows/cwl/tools/$TOOL_CWL_NAME"
    ln -sf "$WORKFLOW_CWL" "workflows/cwl/$WORKFLOW_CWL_NAME"
    ln -s "$RECIPE" recipe/ro-crate-metadata.json
    signal=`python3 "$TOOLS/samples.py" meta/samples.json signal`
    mkdir -p "$P/gen-pythia/$signal"
    ln -s "$LHE" mumuH.lhe
    ln -s "$STEERING" pythia_gen.py
    printf 'Random:setSeed = on\nRandom:seed = %s\n' "$PYTHIA_SEED" | cat "$CARD" - > mumuH_Hbb.cmd
    bash "$TOOLS/k4env.sh" "$RELEASE" k4run pythia_gen.py --IOSvc.Output="$P/gen-pythia/$signal/$signal.gen.edm4hep.root"
    python3 "$TOOLS/stage_out.py" --location "gen-pythia/$signal/" --url "$STAGE_OUT_URL" --recipe recipe/ro-crate-metadata.json --step gen-pythia --port gen_sample --kind sample --name "$signal" --samples meta/samples.json --source-key gen --bundle-out "$P/gen-pythia/$signal" --spec "workflows/cwl/$SPEC_NAME" --image gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest --git-commit "$GIT_COMMIT" --param key4hep_release="$RELEASE" --param whizard_seed="$WHIZARD_SEED" --param pythia_seed="$PYTHIA_SEED" --definition-file "workflows/cwl/tools/$TOOL_CWL_NAME" --definition-file "workflows/cwl/$WORKFLOW_CWL_NAME" --definition-file Gen/ee/mumuH.sin --definition-file Gen/ee/mumuH_Hbb.cmd --definition-file Gen/ee/pythia_gen.py
    publish "gen-pythia/$signal"
  - bash

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh, samples.py, stage_out.py and the modules it imports)
  key4hep_release: string
  lhe:
    type: File
    doc: mumuH.lhe from gen-whizard
  steering:
    type: File
    doc: Gen/ee/pythia_gen.py
  card:
    type: File
    doc: Gen/ee/mumuH_Hbb.cmd, the card pythia_gen.py loads by default
  whizard_card:
    type: File
    doc: Gen/ee/mumuH.sin, a definition file of the record
  whizard_seed:
    type: int
    doc: Seed of the WHIZARD run, recorded as a parameter
  seed:
    type: int
    doc: Pythia random seed, appended to the card
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records, the generator-level record samples.json names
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
    doc: The workflow that runs this tool (generate.cwl), a definition file of the record
  stage_out_url:
    type: string
    default: ""
  git_commit:
    type: string
    default: ""

outputs:
  gen_sample:
    type: Directory
    doc: Bundle <signal>/ (generator-level file, sample.json, record.json)
    outputBinding:
      glob: gen-pythia/*
