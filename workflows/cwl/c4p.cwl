#!/usr/bin/env cwl-runner
# c4p: design-from-records.cwl on Compute4PUNCH (submitted with reana-c4p.yaml).
#
# The same workflow, run as one sub-workflow step, with a `reana` hint that sends every job
# to the compute4punch backend with the cores and memory (MB) below. REANA's CWL engine
# (0.9.4 on) reads these per job, taking the first hint that names a key; inherited hints
# come first. The image (wlcg-wn, on C4P's allowlist) is the tools' own; Key4hep comes from
# CVMFS (k4env.sh), mounted on the C4P worker nodes.
# Inputs and outputs are those of design-from-records.cwl (a test keeps them equal).
cwlVersion: v1.0
class: Workflow
label: c4p

requirements:
  SubworkflowFeatureRequirement: {}

hints:
  reana:
    compute_backend: compute4punch
    c4p_cpu_cores: "4"
    c4p_memory_limit: "8000"

inputs:
  gen_records:
    type: File[]
    doc: Generator-level records of all samples of samples.json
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
  cwl_design:
    type: File
    doc: workflows/cwl/design.cwl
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
  cwl_tracking_perf:
    type: File
    doc: workflows/cwl/tools/tracking-perf.cwl
  stage_out_url:
    type: string
    default: ''
  git_commit:
    type: string
    default: ''

outputs:
  reco_samples:
    type: Directory[]
    outputSource: design/reco_samples
  stage1:
    type: Directory
    outputSource: design/stage1
  shapes:
    type: Directory
    outputSource: design/shapes
  stage2:
    type: Directory
    outputSource: design/stage2
  plots:
    type: Directory
    outputSource: design/plots
  tracking:
    type: Directory
    outputSource: design/tracking

steps:
  design:
    run: design-from-records.cwl
    in:
      gen_records: gen_records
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
      cwl_design: cwl_design
      cwl_reco: cwl_reco
      cwl_stage1: cwl_stage1
      cwl_cut_variable_shapes: cwl_cut_variable_shapes
      cwl_stage2: cwl_stage2
      cwl_plots: cwl_plots
      cwl_tracking_perf: cwl_tracking_perf
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [reco_samples, stage1, shapes, stage2, plots, tracking]

$namespaces:
  reana: http://reana.io
