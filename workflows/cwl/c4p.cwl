#!/usr/bin/env cwl-runner
# c4p: gentoana.cwl on Compute4PUNCH (submitted with reana-c4p.yaml).
#
# The same workflow, run as one sub-workflow step. Two settings differ, both set here once:
#   - the image: C4P runs only images from its allowlist, so DockerRequirement names wlcg-wn
#     as a requirement, which takes precedence over the Key4hep image the tools give as a
#     hint. Key4hep itself comes from CVMFS (k4env.sh), mounted on the C4P worker nodes.
#     The records still name the Key4hep image (stage_out.py --image in each tool).
#   - the backend: the `reana` hint sends every job to compute4punch with the cores and
#     memory (MB) below. REANA's CWL engine (0.9.4 on) reads these per job, taking the first
#     hint that names a key; inherited hints come first.
# Inputs and outputs are those of gentoana.cwl (a test keeps them equal).
cwlVersion: v1.0
class: Workflow
label: c4p

requirements:
  SubworkflowFeatureRequirement: {}
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest

hints:
  reana:
    compute_backend: compute4punch
    c4p_cpu_cores: "4"
    c4p_memory_limit: "8000"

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
  background_gen_records:
    type: File[]
    doc: Generator-level records of the backgrounds of samples.json
  detector:
    type: Directory
    doc: Detector directory, e.g. Analysis/ee/detectors/IDEA
  model_record:
    type: File
    doc: Record of the flavour-tagging model
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records
  tools:
    type: Directory
    doc: Analysis/ee/reana
  analysis:
    type: Directory
    doc: Analysis/ee/analysis
  reco_steering:
    type: File
    doc: Sim/ee/reana/delphes_reco.py
  recipe:
    type: File
    doc: The recipe crate
  spec:
    type: File
    doc: The workflow file the run is submitted with, recorded as the spec
  key4hep_release: string
  ncpus: int
  cwl_analysis:
    type: File
    doc: workflows/cwl/analysis.cwl
  cwl_reco:
    type: File
    doc: workflows/cwl/tools/reco.cwl
  cwl_stage1:
    type: File
    doc: workflows/cwl/tools/stage1.cwl
  cwl_cut_variable_shapes:
    type: File
    doc: workflows/cwl/tools/cut-variable-shapes.cwl
  cwl_stage2:
    type: File
    doc: workflows/cwl/tools/stage2.cwl
  cwl_plots:
    type: File
    doc: workflows/cwl/tools/plots.cwl
  cwl_generate:
    type: File
    doc: workflows/cwl/generate.cwl
  cwl_gen_pythia:
    type: File
    doc: workflows/cwl/tools/gen-pythia.cwl
  stage_out_url:
    type: string
    default: ''
  git_commit:
    type: string
    default: ''

outputs:
  whizard_log:
    type: File
    outputSource: gentoana/whizard_log
  reco_samples:
    type: Directory[]
    outputSource: gentoana/reco_samples
  stage1:
    type: Directory
    outputSource: gentoana/stage1
  shapes:
    type: Directory
    outputSource: gentoana/shapes
  stage2:
    type: Directory
    outputSource: gentoana/stage2
  plots:
    type: Directory
    outputSource: gentoana/plots

steps:
  gentoana:
    run: gentoana.cwl
    in:
      whizard_card: whizard_card
      pythia_steering: pythia_steering
      pythia_card: pythia_card
      whizard_seed: whizard_seed
      pythia_seed: pythia_seed
      background_gen_records: background_gen_records
      detector: detector
      model_record: model_record
      samples_json: samples_json
      records: records
      tools: tools
      analysis: analysis
      reco_steering: reco_steering
      recipe: recipe
      spec: spec
      key4hep_release: key4hep_release
      ncpus: ncpus
      cwl_analysis: cwl_analysis
      cwl_reco: cwl_reco
      cwl_stage1: cwl_stage1
      cwl_cut_variable_shapes: cwl_cut_variable_shapes
      cwl_stage2: cwl_stage2
      cwl_plots: cwl_plots
      cwl_generate: cwl_generate
      cwl_gen_pythia: cwl_gen_pythia
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [whizard_log, reco_samples, stage1, shapes, stage2, plots]

$namespaces:
  reana: http://reana.io
