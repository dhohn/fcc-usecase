#!/usr/bin/env cwl-runner
# design: the design part of the FCC-ee ZH chain, from generated samples to plots.
#
#   stage-in-detector -> reco (per sample) --+
#   stage-in-model --------------------------+-> stage1 -> cut-variable-shapes
#                                                      -> stage2 -> plots
#   reco -> tracking-perf (tracking efficiency and resolution of the reco bundles)
#
# Samples travel as bundles: a directory named after the sample with its data
# files, sample.json and record.json. Every producing step (reco, stage1,
# cut-variable-shapes, stage2, plots, tracking-perf) writes record.json into its output
# bundle with stage_out.py, chained to the records of its inputs.
#
# The detector configuration used by reco can only come from the detector
# record: stage-in-detector stages the record and reco takes its outputs.
#
# The step ids are the step ids of the recipe crate; the recipe crate is
# generated from this file. The `recipe` input is that crate.
#
# ncpus is an int: `reana-client run -p ncpus=...` overrides arrive as strings
# and are not supported for this input (set it in the job file).
#
# Per-step REANA settings go in a `reana` hint on the step; CVMFS comes from
# workflow.resources.cvmfs of the REANA specification.
cwlVersion: v1.0
class: Workflow
label: design

requirements:
  DockerRequirement:
    dockerPull: gitlab-p4n.aip.de:5005/compute4punch/container-stacks/wlcg-wn:latest
  ScatterFeatureRequirement: {}

inputs:
  gen_samples:
    type: Directory[]
    doc: Per-sample generator bundles
  detector:
    type: Directory
    doc: >-
      Detector directory (e.g. Analysis/ee/detectors/IDEA) with its record and the files it
      lists; the reconstruction is configured from it. Contract: the directory holds exactly
      one *-ro-crate-metadata.json (the detector record), and the record lists the files
      delphes_card.tcl (the Delphes card) and output_settings.tcl (the Delphes output
      settings); stage-in-detector fails otherwise. A record with relative locations must
      come in as a Directory
  model_record:
    type: File
    doc: Record of the flavour-tagging model
  samples_json:
    type: File
    doc: Analysis/ee/samples.json
  records:
    type: Directory
    doc: Analysis/ee/records, the sample records samples_json names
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
    doc: The recipe crate, generated from this workflow
  spec:
    type: File
    doc: The workflow file the run is submitted with, recorded as the spec
  key4hep_release:
    type: string
    doc: Key4hep release date such as 2026-04-08, or "latest"
  ncpus:
    type: int
    doc: Cores for fccanalysis run
  cwl_design:
    type: File
    doc: This workflow file (workflows/cwl/design.cwl), a definition file of every product record
  cwl_reco:
    type: File
    doc: workflows/cwl/tools/reco.cwl, a definition file of the reco records
  cwl_stage1:
    type: File
    doc: workflows/cwl/tools/stage1.cwl, a definition file of the stage-1 record
  cwl_cut_variable_shapes:
    type: File
    doc: workflows/cwl/tools/cut-variable-shapes.cwl, a definition file of the shapes record
  cwl_stage2:
    type: File
    doc: workflows/cwl/tools/stage2.cwl, a definition file of the stage-2 record
  cwl_plots:
    type: File
    doc: workflows/cwl/tools/plots.cwl, a definition file of the plots record
  cwl_tracking_perf:
    type: File
    doc: workflows/cwl/tools/tracking-perf.cwl, a definition file of the tracking record
  stage_out_url:
    type: string
    default: ""
    doc: Where the producing steps publish their products, empty to only record them
  git_commit:
    type: string
    default: ""
    doc: Commit of the repository, recorded with each product

outputs:
  reco_samples:
    type: Directory[]
    outputSource: reco/reco_sample
  stage1_bundle:
    type: Directory
    outputSource: stage1/stage1
  shapes_bundle:
    type: Directory
    outputSource: cut-variable-shapes/shapes
  stage2_bundle:
    type: Directory
    outputSource: stage2/stage2
  plots_bundle:
    type: Directory
    outputSource: plots/plots
  tracking_bundle:
    type: Directory
    outputSource: tracking-perf/tracking

steps:
  stage-in-detector:
    run: tools/stage-in-detector.cwl
    in:
      tools: tools
      detector: detector
    out: [card, output_settings, record]

  stage-in-model:
    run: tools/stage-in-bundle.cwl
    in:
      tools: tools
      record: model_record
    out: [model]

  reco:
    run: tools/reco.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    scatter: gen_sample
    in:
      tools: tools
      tool_cwl: cwl_reco
      workflow_cwl: cwl_design
      key4hep_release: key4hep_release
      steering: reco_steering
      gen_sample: gen_samples
      card: stage-in-detector/card
      output_settings: stage-in-detector/output_settings
      detector_record: stage-in-detector/record
      samples_json: samples_json
      records: records
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [reco_sample]

  stage1:
    run: tools/stage1.cwl
    hints:
      reana:
        kubernetes_memory_limit: 8Gi
    in:
      tools: tools
      tool_cwl: cwl_stage1
      workflow_cwl: cwl_design
      analysis: analysis
      key4hep_release: key4hep_release
      ncpus: ncpus
      reco_samples: reco/reco_sample
      model: stage-in-model/model
      samples_json: samples_json
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [stage1]

  cut-variable-shapes:
    run: tools/cut-variable-shapes.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      tool_cwl: cwl_cut_variable_shapes
      workflow_cwl: cwl_design
      analysis: analysis
      key4hep_release: key4hep_release
      stage1: stage1/stage1
      samples_json: samples_json
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [shapes]

  stage2:
    run: tools/stage2.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      tool_cwl: cwl_stage2
      workflow_cwl: cwl_design
      analysis: analysis
      key4hep_release: key4hep_release
      stage1: stage1/stage1
      reco_samples: reco/reco_sample
      samples_json: samples_json
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [stage2]

  plots:
    run: tools/plots.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      tool_cwl: cwl_plots
      workflow_cwl: cwl_design
      analysis: analysis
      key4hep_release: key4hep_release
      stage2: stage2/stage2
      samples_json: samples_json
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [plots]

  tracking-perf:
    run: tools/tracking-perf.cwl
    hints:
      reana:
        kubernetes_memory_limit: 4Gi
    in:
      tools: tools
      tool_cwl: cwl_tracking_perf
      workflow_cwl: cwl_design
      analysis: analysis
      key4hep_release: key4hep_release
      reco_samples: reco/reco_sample
      samples_json: samples_json
      recipe: recipe
      spec: spec
      stage_out_url: stage_out_url
      git_commit: git_commit
    out: [tracking]

$namespaces:
  reana: http://reana.io
