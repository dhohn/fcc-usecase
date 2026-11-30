#!/usr/bin/env python3
"""Evaluation helper: do what a user does who clones the sim-delphes step for a
detector variant, in a copy of reana-from-reco.yaml and a copy of the recipe crate.
Usage: make_clone.py VARIANT   (e.g. IDEA_B05); writes next to this script.
The originals are only read."""
from __future__ import annotations
import copy, json, sys
from pathlib import Path
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
variant = sys.argv[1]
new = "sim-delphes-" + variant.lower().replace("idea_", "")
record = "Analysis/ee/detectors/%s/%s-ro-crate-metadata.json" % (variant, variant)

# --- spec (copy of reana-from-reco.yaml): copy stage-in-detector and sim-delphes, rename, pin the
# detector record, point the copy at its own work/detector-<x>/, rename --step
spec = yaml.safe_load((ROOT / "reana-from-reco.yaml").read_text())
steps = spec["workflow"]["specification"]["steps"]
tag = new[len("sim-delphes-"):]
i = [s["name"] for s in steps].index("stage-in-detector")
cin = copy.deepcopy(steps[i])
cin["name"] = "stage-in-detector-" + tag
cin["commands"] = [x.replace("${detector_record}", record).replace("work/detector", "work/detector-" + tag)
                   for x in cin["commands"]]
j = [s["name"] for s in steps].index("sim-delphes")
c = copy.deepcopy(steps[j])
c["name"] = new
c["commands"] = [x.replace("${detector_record}", record).replace("work/detector/", "work/detector-%s/" % tag)
                 .replace("--step sim-delphes ", "--step %s " % new) for x in c["commands"]]
steps.insert(j + 1, c)
steps.insert(i + 1, cin)
(HERE / ("reana-clone-%s.yaml" % variant)).write_text(yaml.safe_dump(spec, sort_keys=False, width=10**6))

# --- recipe: copy the step, its ports and parameters, wire the connections, shift positions
doc = json.loads((ROOT / "recipe/ro-crate-metadata.json").read_text())
g = doc["@graph"]
by = {e["@id"]: e for e in g}
old = by["#step-sim-delphes"]
ren = lambda s: s.replace("sim-delphes", new)
step = copy.deepcopy(old)
step["@id"], step["name"] = ren(step["@id"]), new
step["position"] = old["position"] + 1
added = [step]
for key in ("input", "output"):
    for ref in step[key]:
        e = copy.deepcopy(by[ref["@id"]])
        ref["@id"] = e["@id"] = ren(e["@id"])
        added.append(e)
for e in g:
    if e.get("@type") == "HowToStep" and e is not old and e["position"] > old["position"]:
        e["position"] += 1
main = by[by["./"]["mainEntity"]["@id"]]
main["step"].append({"@id": step["@id"]})
for e in list(g):
    if e.get("@type") == "ParameterConnection":
        s, t = e["sourceParameter"]["@id"], e["targetParameter"]["@id"]
        if t.startswith("#port-sim-delphes-") or s.startswith("#port-sim-delphes-"):
            n = copy.deepcopy(e)
            n["@id"] = ren(n["@id"])
            n["sourceParameter"]["@id"], n["targetParameter"]["@id"] = ren(s), ren(t)
            n["name"] = ren(n["name"])
            added.append(n)
g.extend(added)
(HERE / ("recipe-clone-%s.json" % variant)).write_text(json.dumps(doc, indent=2))
print(new, record)
