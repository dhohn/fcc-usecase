#!/usr/bin/env cwl-runner
# design-from-records: the design part of the chain from generator-level
# records, with no generation: all samples (signal and backgrounds) are staged
# in at generator level from their records and go through design.cwl. This is
# what a change of the detector means for gentoana.cwl: pick the detector with
# the `detector` input.
cwlVersion: v1.0
class: Workflow
label: design-from-records

requirements:
  ScatterFeatureRequirement: {}
  SubworkflowFeatureRequirement: {}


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
    default: ""
  git_commit:
    type: string
    default: ""

outputs:
  reco_samples:
    type: Directory[]
    outputSource: design/reco_samples
  stage1:
    type: Directory
    outputSource: design/stage1_bundle
  shapes:
    type: Directory
    outputSource: design/shapes_bundle
  stage2:
    type: Directory
    outputSource: design/stage2_bundle
  plots:
    type: Directory
    outputSource: design/plots_bundle
  tracking:
    type: Directory
    outputSource: design/tracking_bundle

steps:
  stage-in-gen:
    run: tools/stage-in-gen.cwl
    scatter: record
    in:
      tools: tools
      record: gen_records
      samples_json: samples_json
      records: records
    out: [gen_sample]

  design:
    run: design.cwl
    in:
      gen_samples: stage-in-gen/gen_sample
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
    out: [reco_samples, stage1_bundle, shapes_bundle, stage2_bundle, plots_bundle, tracking_bundle]
