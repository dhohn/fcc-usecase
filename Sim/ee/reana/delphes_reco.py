# Generic Delphes reconstruction steering file: any detector, any generator-level sample.
#
# Deprecated k4DataSvc + PodioInput/PodioOutput path, but nothing is
# hard-coded: the input, output, card and output settings are set with
# k4run's standard property overrides, which parse unknown "--<Name>.<Prop>=value"
# options and set them on the configurable of that name (the same mechanism
# the workflow already uses for --IOSvc.Output= and --EventDataSvc.input=).
# No argparse is used, so nothing can clash with k4run's own option parser.
#
#   k4run Sim/ee/reana/delphes_reco.py \
#       --EventDataSvc.input=GEN_FILE \
#       --OutputWriter.filename=RECO_FILE \
#       --k4SimDelphesAlg.DelphesCard=CARD \
#       --k4SimDelphesAlg.DelphesOutputSettings=SETTINGS
#
# CARD and SETTINGS come from a detector record staged with
#   stage_in.py --bundle <record> <dir>   (-> <dir>/delphes_card.tcl, <dir>/output_settings.tcl)
# (the stage-in-detector step of workflows/cwl/design.cwl). The card and the output
# settings have no default here: a missing override leaves them unset (to k4SimDelphesAlg's
# own empty default, which Delphes cannot read), instead of silently using some other card.
from Gaudi.Configuration import *
from Configurables import k4DataSvc, PodioInput, PodioOutput
from k4FWCore import ApplicationMgr

podioevent = k4DataSvc("EventDataSvc")
podioevent.input = "gen.edm4hep.root"  # override: --EventDataSvc.input=

inp = PodioInput("InputReader")
inp.collections = ["MCParticles", "EventHeader"]

from Configurables import k4SimDelphesAlg
delphesalg = k4SimDelphesAlg()
# DelphesCard and DelphesOutputSettings: required, set with
# --k4SimDelphesAlg.DelphesCard= and --k4SimDelphesAlg.DelphesOutputSettings=
delphesalg.GenParticles.Path = "MCParticles"

out = PodioOutput("OutputWriter")
out.filename = "reco.edm4hep.root"  # override: --OutputWriter.filename=
out.outputCommands = ["keep *"]

ApplicationMgr(TopAlg=[inp, delphesalg, out],
               EvtSel="NONE",
               EvtMax=-1,
               ExtSvc=[podioevent],
               OutputLevel=INFO)
