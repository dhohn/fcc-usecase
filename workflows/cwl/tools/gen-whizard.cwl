#!/usr/bin/env cwl-runner
# gen-whizard: WHIZARD hard process, <card>.sin -> mumuH.lhe.
#
# The output names come from the card (process and $sample are both "mumuH"),
# so they are fixed here as well. WHIZARD leaves many helper files in its
# working directory (the job's own, empty one); only the LHE file and the log
# are collected. The seed goes on the first line of a copy of the card, so the
# run is reproducible.
cwlVersion: v1.0
class: CommandLineTool
label: gen-whizard

hints:
  DockerRequirement:
    dockerPull: ghcr.io/key4hep/key4hep-images/alma9:latest

requirements:
  EnvVarRequirement:
    envDef:
      TOOLS: $(inputs.tools.path)
      RELEASE: $(inputs.key4hep_release)
      SEED: $(inputs.seed)
      CARD: $(inputs.card.path)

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
    # WHIZARD compiles its process library where it runs; on REANA's shared workspace that
    # compile failed intermittently, so run it in a container-local directory
    J=$PWD
    cd "`mktemp -d /tmp/whizard-XXXXXX`"
    echo "seed = $SEED" | cat - "$CARD" > mumuH.sin
    if ! bash "$TOOLS/k4env.sh" "$RELEASE" whizard mumuH.sin; then
      # WHIZARD keeps the compiler's messages out of its output: show its log and the
      # process-library build, verbose, so that a failure says why
      echo "gen-whizard: WHIZARD failed in $PWD; whizard.log:" >&2
      tail -n 40 whizard.log >&2 || true
      if [ -f default_lib.makefile ]; then
        bash "$TOOLS/k4env.sh" "$RELEASE" make -f default_lib.makefile compile V=1 >&2 || true
      fi
      exit 1
    fi
    mkdir -p "$P/gen-whizard"
    mv mumuH.lhe mumuH.log "$P/gen-whizard/"
    cd "$J"
    publish "gen-whizard"
  - bash

inputs:
  tools:
    type: Directory
    doc: Analysis/ee/reana (k4env.sh)
  key4hep_release: string
  seed:
    type: int
    doc: WHIZARD random seed
  card:
    type: File
    doc: WHIZARD steering card (Gen/ee/mumuH.sin)

outputs:
  lhe:
    type: File
    outputBinding:
      glob: gen-whizard/mumuH.lhe
  log:
    type: File
    outputBinding:
      glob: gen-whizard/mumuH.log
