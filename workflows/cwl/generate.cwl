#!/usr/bin/env cwl-runner
# generate: the signal sample at generator level, WHIZARD then Pythia.
#
#   gen-whizard -> gen-pythia
#
# The product is the signal bundle <signal>/ (the .gen.edm4hep.root file,
# sample.json and record.json) that the design workflow takes as one of its
# gen_samples. whizard_log is the WHIZARD log.
cwlVersion: v1.0
class: Workflow
label: generate

requirements:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

inputs:
  whizard_card:
    type: File
    doc: Gen/ee/mumuH.sin
  pythia_steering:
    type: File
    doc: Gen/ee/pythia_gen.py
  pythia_card:
    type: File
    doc: Gen/ee/mumuH_Hbb.cmd
  whizard_seed: int
  pythia_seed: int
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records, the generator-level record samples.json names
  tools:
    type: Directory
    doc: Analysis/ee/reana
  key4hep_release: string
  stage_out_url:
    type: string
    default: ""
  git_commit:
    type: string
    default: ""
  cwl_generate:
    type: File
    doc: This workflow file (workflows/cwl/generate.cwl), a definition file of the signal record
  cwl_gen_pythia:
    type: File
    doc: workflows/cwl/tools/gen-pythia.cwl, a definition file of the signal record
  recipe:
    type: File
    doc: The recipe crate
  spec:
    type: File
    doc: The workflow file the run is submitted with, recorded as the spec

outputs:
  signal:
    type: Directory
    outputSource: gen-pythia/gen_sample
  whizard_log:
    type: File
    outputSource: gen-whizard/log

steps:
  gen-whizard:
    run: tools/gen-whizard.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      key4hep_release: key4hep_release
      seed: whizard_seed
      card: whizard_card
    out: [lhe, log]

  gen-pythia:
    run: tools/gen-pythia.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      key4hep_release: key4hep_release
      lhe: gen-whizard/lhe
      steering: pythia_steering
      card: pythia_card
      whizard_card: whizard_card
      whizard_seed: whizard_seed
      seed: pythia_seed
      tool_cwl: cwl_gen_pythia
      workflow_cwl: cwl_generate
      samples_json: samples_json
      records: records
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [gen_sample]

$namespaces:
  reana: http://reana.io
