#!/usr/bin/env python3
"""Print sample names from samples.json, space-separated, for workflow commands.

Usage: samples.py <samples.json> signal|backgrounds|all|<sample name> [--records|--gen-records]

With --records, print the record files of those samples instead (the "record" paths of
samples.json, joined to its directory), e.g. for stage_out.py --input-record;
--gen-records does the same for the generator-level "gen" records.

Plain python3, no Key4hep needed (the fetch step runs outside it).
"""
import json
import os
import sys

path, which = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    samples = json.load(f)["samples"]

if which in samples:  # a single sample by name
    names = [which]
else:
    roles = {"signal": ["signal"], "backgrounds": ["background"], "all": ["signal", "background"]}[which]
    names = [name for name, s in samples.items() if s["role"] in roles]
if which == "signal" and len(names) != 1:
    sys.exit(f"samples.py: expected exactly one signal in {path}, found {len(names)}")
if "--records" in sys.argv[3:]:
    names = [os.path.join(os.path.dirname(path), samples[n]["record"]) for n in names]
elif "--gen-records" in sys.argv[3:]:
    names = [os.path.join(os.path.dirname(path), samples[n]["gen"]) for n in names]
print(" ".join(names))
