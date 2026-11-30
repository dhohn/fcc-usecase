#!/usr/bin/env cwl-runner
# gentoana: the full FCC-ee GenToAna chain, e+e- -> Z(mu+mu-)H(bb), on REANA.
#
#   generate (WHIZARD, Pythia) ------------------------+
#   stage-in-gen (backgrounds, generator level) -------+-> design
#
# The signal is generated; the backgrounds are staged in at generator level
# from their records and go through the same reconstruction as the signal.
# The generator-level signal bundle is internal: the final outputs hold the reconstructed
# bundle of the same name (final Directory outputs are relocated by their basename, so
# two bundles of one sample name would collide).
# design (design.cwl) does the rest: reconstruction, stage 1, cut-variable
# shapes, stage 2, plots.
#
# CWL v1.0: REANA runs cwltool 3.1.20210628163208. Per-step REANA settings are
# `reana` hints on the steps of the sub-workflows; CVMFS comes from
# workflow.resources.cvmfs of reana-cwl.yaml.
cwlVersion: v1.0
class: Workflow
label: gentoana-zh

requirements:
  ScatterFeatureRequirement: {}
  SubworkflowFeatureRequirement: {}
  MultipleInputFeatureRequirement: {}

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
  cwl_generate:
    type: File
    doc: workflows/cwl/generate.cwl
  cwl_gen_pythia:
    type: File
    doc: workflows/cwl/tools/gen-pythia.cwl
  stage_out_url:
    type: string
    default: ""
  git_commit:
    type: string
    default: ""

outputs:
  whizard_log:
    type: File
    outputSource: generate/whizard_log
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
  generate:
    run: generate.cwl
    in:
      whizard_card: whizard_card
      pythia_steering: pythia_steering
      pythia_card: pythia_card
      whizard_seed: whizard_seed
      pythia_seed: pythia_seed
      samples_json: samples_json
      records: records
      tools: tools
      key4hep_release: key4hep_release
      stage_out_url: stage_out_url
      git_commit: git_commit
      recipe: recipe
      spec: spec
      cwl_generate: cwl_generate
      cwl_gen_pythia: cwl_gen_pythia
    out: [signal, whizard_log]

  stage-in-gen:
    run: tools/stage-in-gen.cwl
    scatter: record
    in:
      tools: tools
      record: background_gen_records
      samples_json: samples_json
      records: records
    out: [gen_sample]

  design:
    run: design.cwl
    in:
      gen_samples:
        source: [generate/signal, stage-in-gen/gen_sample]
        linkMerge: merge_flattened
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
