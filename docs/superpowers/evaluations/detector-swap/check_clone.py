#!/usr/bin/env python3
"""Run the drift checks of tests/test_recipe.py (the logic, pointed at a clone pair) and plan.py's loader.
Usage: check_clone.py VARIANT (run from the repo root, with PYTHONPATH=Analysis/ee/reana)."""
import re, sys
from pathlib import Path
import yaml, recipe
v = sys.argv[1]
D = Path("docs/superpowers/evaluations/detector-swap")
r = recipe.load(D / ("recipe-clone-%s.json" % v))
spec = yaml.safe_load((D / ("reana-clone-%s.yaml" % v)).read_text())["workflow"]["specification"]["steps"]
rn = [s.name for s in r.steps()]
sn = [s["name"] for s in spec]
print("recipe steps not in spec:", [n for n in rn if n not in sn])
print("spec steps not in recipe:", [n for n in sn if n not in rn])
bad = []
spec_by = {s["name"]: s for s in spec}
for s in r.steps():
    sp = spec_by.get(s.name)
    if sp is None:
        continue
    used = set(re.findall(r"\$\{(\w+)\}", "\n".join(sp["commands"])))
    if set(s.parameters) != used:
        bad.append((s.name, sorted(set(s.parameters) ^ used)))
print("parameters check on steps present in both, mismatching:", bad)
