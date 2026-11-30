#!/usr/bin/env python3
"""Generate the recipe crate (recipe/ro-crate-metadata.json) from the CWL.

The crate is never edited by hand. Regenerate it after every change of a step or a
port of the workflows (from the repository root):

    python3 tools/make_recipe.py --cwl workflows/cwl/gentoana.cwl \\
        --cwl workflows/cwl/design-from-records.cwl --out recipe/ro-crate-metadata.json

--cwl FILE packs FILE with cwltool (`uvx --python 3.12 --from cwltool==3.3.20261106131234 cwltool --pack`, pinned);
--packed FILE.json takes an already packed workflow. Both may be repeated: the first
workflow is the main entity of the crate, the others only add steps and connections it
does not have (a step id that two workflows share must be the same step, with the same
tool and the same ports, else the generator fails).

What the crate holds
  * one HowToStep per tool step of every (sub)workflow, id #step-<step id>, numbered in
    workflow order (topological, ties by step id; independent of how cwltool orders the
    packed steps). Steps that only run a sub-workflow are structure, not steps.
  * one FormalParameter per wired input and per output of a step, id
    #port-<step id>-<port id>, with additionalType from the CWL type and the
    additionalProperty bundleKind (a shared PropertyValue entity per kind, #bundleKind-<kind>):
      sample     Directory[] ports, scattered ports and Directory outputs that feed a
                 Directory[] or scattered input (the per-sample bundles)
      product    other Directory ports that are produced or connected
      directory  Directory inputs no step produces (tools, records, analysis, ...)
      record     File ports named record or *_record
      file       other File ports
      parameter  scalars
  * one ParameterConnection per source of a step input that is the output of another
    step, followed through the boundaries of sub-workflows.
  * hasPart: the workflow and tool files, and the scripts the tools name (in their
    commands and in the docs of their inputs).

Standard library only, Python 3.9. The output is byte-stable: sorted keys, steps in
workflow order, indent 2.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_MAIN = "workflows/cwl/gentoana.cwl"
# pinned: a different cwltool may pack differently, and the crate must change only with the repo
CWLTOOL = "cwltool==3.3.20261106131234"
PACK = ["uvx", "--python", "3.12", "--from", CWLTOOL, "cwltool", "--pack"]
DATE_PUBLISHED = "2026-11-27"
LICENSE = "https://spdx.org/licenses/CC-BY-SA-4.0"
CRATE = "https://w3id.org/ro/crate/1.1"
PROFILE = "https://w3id.org/workflowhub/workflow-ro-crate/1.1"
BIOSCHEMAS = "https://bioschemas.org/profiles/ComputationalWorkflow/1.0-RELEASE"
SCRIPT = re.compile(r"\b((?:Analysis|Gen|Sim)/[\w./-]*\.(?:py|sh|h|sin|cmd|json))\b")
SHELL_VAR = re.compile(r"\$\{?([A-Z_]+)\}?/([\w.-]+\.(?:py|sh|h))")
ADDITIONAL_TYPE = {"File": "File", "Directory": "Dataset", "string": "Text", "int": "Integer",
                   "long": "Integer", "float": "Float", "double": "Float", "boolean": "Boolean"}


class RecipeError(Exception):
    pass


def aslist(value) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


def local(ident: str) -> str:
    return ident.rsplit("/", 1)[1]


def base_type(t) -> Tuple[str, bool]:
    """(CWL type name, is an array) of a type, optional markers dropped."""
    if isinstance(t, list):
        t = [x for x in t if x != "null"]
        if len(t) != 1:
            raise RecipeError("unsupported type %r" % (t,))
        return base_type(t[0])
    if isinstance(t, dict):
        if t.get("type") != "array":
            raise RecipeError("unsupported type %r" % (t,))
        return base_type(t["items"])[0], True
    if isinstance(t, str):
        return t.rstrip("?"), False
    raise RecipeError("unsupported type %r" % (t,))


class Leaf:
    """A tool step: its tool, its wired inputs (port -> sources) and its outputs."""

    def __init__(self, name: str, tool: dict, scatter: List[str]):
        self.name = name
        self.tool = tool
        self.scatter = scatter
        self.ins: List[Tuple[str, List[Tuple[str, str]]]] = []
        self.outs: List[str] = []

    def type_of(self, port: str, outputs: bool) -> Tuple[str, bool]:
        for p in self.tool["outputs" if outputs else "inputs"]:
            if local(p["id"]) == port:
                return base_type(p["type"])
        raise RecipeError("tool of step %s has no %s port %s"
                          % (self.name, "output" if outputs else "input", port))

    def signature(self):
        """What makes two steps the same step: tool, scatter and port names (not wiring)."""
        return (json.dumps(self.tool, sort_keys=True), self.scatter,
                sorted(p for p, _ in self.ins), self.outs)


class Workflows:
    """The leaves and connections of one packed workflow."""

    def __init__(self, packed: dict):
        self.graph = {g["id"]: g for g in packed["$graph"]}
        self.leaves: Dict[str, Leaf] = {}
        self.sub: List[str] = []  # ids of the sub-workflows run
        if "#main" not in self.graph:
            raise RecipeError("packed workflow has no #main")
        self.workflow("#main", None)

    def workflow(self, wid: str, bound: Optional[Dict[str, list]]) -> Dict[str, list]:
        wf = self.graph[wid]
        for s in wf["steps"]:
            if "id" not in s:  # cwltool --pack replaces a step by $import when an output has its id
                raise RecipeError("%s: step %s has the id of a workflow output of the same "
                                  "workflow; rename the output so --pack keeps the step"
                                  % (wid, s.get("$import")))
        steps = {s["id"]: s for s in wf["steps"]}
        inputs = {i["id"] for i in wf["inputs"]}
        results: Dict[str, Dict[str, list]] = {}

        def resolve(src: str) -> list:
            if src in inputs:
                return list((bound or {}).get(local(src), []))
            sid = src.rsplit("/", 1)[0]
            if sid not in steps:
                raise RecipeError("%s: unknown source %s" % (wid, src))
            return step_result(sid)[local(src)]

        def step_result(sid: str) -> Dict[str, list]:
            if sid in results:
                return results[sid]
            s = steps[sid]
            ins = [(local(i["id"]), [x for src in aslist(i.get("source")) for x in resolve(src)])
                   for i in s["in"]]
            run = self.graph[s["run"]]
            name = local(sid)
            if run["class"] == "CommandLineTool":
                if name in self.leaves:
                    raise RecipeError("step id %r occurs twice (in %s and elsewhere)" % (name, wid))
                leaf = Leaf(name, run, [local(x) for x in aslist(s.get("scatter"))])
                leaf.ins = ins
                leaf.outs = [local(o if isinstance(o, str) else o["id"]) for o in s["out"]]
                self.leaves[name] = leaf
                results[sid] = {o: [(name, o)] for o in leaf.outs}
            elif run["class"] == "Workflow":
                if s.get("scatter"):
                    raise RecipeError("step %s scatters a sub-workflow, not supported" % name)
                self.sub.append(s["run"])
                results[sid] = self.workflow(s["run"], dict(ins))
            else:
                raise RecipeError("step %s runs a %s, not supported" % (name, run["class"]))
            return results[sid]

        for sid in steps:
            step_result(sid)
        return {local(o["id"]): [x for src in aslist(o.get("outputSource")) for x in resolve(src)]
                for o in wf["outputs"]}


def merge(docs: List[Workflows]) -> Tuple[Dict[str, Leaf], List[tuple]]:
    """The leaves of all workflows (a shared step id must be the same step) and the edges
    ((source step, source port), (target step, target port)), in first-seen order."""
    leaves: Dict[str, Leaf] = {}
    edges: List[tuple] = []
    for w in docs:
        for name, leaf in w.leaves.items():
            if name in leaves and leaves[name].signature() != leaf.signature():
                raise RecipeError("step id %r is two different steps (tool, scatter, input or "
                                  "output ports differ between the workflows)" % name)
            leaves.setdefault(name, leaf)
            for port, sources in leaf.ins:
                for src in sources:
                    edge = (src, (name, port))
                    if edge not in edges:
                        edges.append(edge)
    return leaves, edges


def order(leaves: Dict[str, Leaf], edges: List[tuple]) -> List[str]:
    """Workflow order: topological, the step id first among the steps that are ready."""
    deps = {n: {s[0] for s, t in edges if t[0] == n} for n in leaves}
    done: List[str] = []
    while len(done) < len(leaves):
        ready = sorted(n for n in leaves if n not in done and deps[n] <= set(done))
        if not ready:
            raise RecipeError("the steps form a cycle")
        done.append(ready[0])
    return done


def is_record(port: str) -> bool:
    return port == "record" or port.endswith("_record")


def kind_of(leaves: Dict[str, Leaf], edges: List[tuple], step: str, port: str, outputs: bool) -> str:
    leaf = leaves[step]
    core, array = leaf.type_of(port, outputs)
    if core == "Directory":
        if array or (leaf.scatter and (outputs or port in leaf.scatter)):
            return "sample"
        if not outputs:
            return "product" if any(t == (step, port) for _, t in edges) else "directory"
        for s, t in edges:  # an output that feeds an array or a scattered input
            if s == (step, port):
                _, t_array = leaves[t[0]].type_of(t[1], False)
                if t_array or t[1] in leaves[t[0]].scatter:
                    return "sample"
        return "product"
    if core == "File":
        return "record" if is_record(port) else "file"
    return "parameter"


def scripts_of(leaf: Leaf) -> List[str]:
    """Repository paths of the scripts a tool names: written out in its commands or
    docs, or $VAR/<script> with VAR an input directory whose doc starts with its path."""
    text = "\n".join(str(a) for a in aslist(leaf.tool.get("arguments"))
                     + aslist(leaf.tool.get("baseCommand")))
    docs = "\n".join(str(p.get("doc", "")) for p in leaf.tool["inputs"])
    found = set(SCRIPT.findall(text + "\n" + docs))
    dirs = {}
    for req in aslist(leaf.tool.get("requirements")):
        for env in aslist(req.get("envDef")):
            m = re.search(r"inputs\.(\w+)\.path", env.get("envValue", ""))
            if m:
                for p in leaf.tool["inputs"]:
                    first = str(p.get("doc", "")).split(" ")[0]
                    if local(p["id"]) == m.group(1) and "/" in first:
                        dirs[env["envName"]] = first.rstrip("/")
    for var, name in SHELL_VAR.findall(text):
        if var in dirs:
            found.add(dirs[var] + "/" + name)
    return sorted(found)


def ref(ident: str) -> dict:
    return {"@id": ident}


def build(docs: List[Workflows], main: str) -> dict:
    leaves, edges = merge(docs)
    names = order(leaves, edges)
    wf_dir = str(Path(main).parent)
    port_id = lambda step, port: "#port-%s-%s" % (step, port)  # noqa: E731
    graph: List[dict] = []
    file_ids: List[str] = []

    def add_file(path: str):
        if path not in file_ids:
            file_ids.append(path)

    steps_out, ports_out, conns_out = [], [], []
    for position, name in enumerate(names, 1):
        leaf = leaves[name]
        in_ports = [p for p, _ in leaf.ins]
        tool_file = "%s/tools/%s" % (wf_dir, leaf.tool["id"].lstrip("#"))
        parts = [tool_file] + scripts_of(leaf)
        for p in parts:
            add_file(p)
        steps_out.append({
            "@id": "#step-" + name, "@type": "HowToStep", "name": name, "position": position,
            "input": [ref(port_id(name, p)) for p in in_ports],
            "output": [ref(port_id(name, p)) for p in leaf.outs],
            "hasPart": [ref(p) for p in parts]})
        for outputs, ports in ((False, in_ports), (True, leaf.outs)):
            for p in ports:
                core, array = leaf.type_of(p, outputs)
                if core not in ADDITIONAL_TYPE:
                    raise RecipeError("step %s port %s: unsupported type %s" % (name, p, core))
                ports_out.append({
                    "@id": port_id(name, p), "@type": "FormalParameter", "name": p,
                    "additionalType": ADDITIONAL_TYPE[core],
                    "additionalProperty": [ref("#bundleKind-" + kind_of(leaves, edges, name, p, outputs))]})
    order_of = {n: i for i, n in enumerate(names)}
    for (s_step, s_port), (t_step, t_port) in sorted(
            edges, key=lambda e: (order_of[e[1][0]], order_of[e[0][0]], e[1][1], e[0][1])):
        conns_out.append({
            "@id": "#conn-%s-%s-%s-%s" % (s_step, s_port, t_step, t_port),
            "@type": "ParameterConnection",
            "sourceParameter": ref(port_id(s_step, s_port)),
            "targetParameter": ref(port_id(t_step, t_port)),
            "name": "%s-%s -> %s-%s" % (s_step, s_port, t_step, t_port)})

    for wid in sorted({x for w in docs for x in w.sub}):
        add_file("%s/%s" % (wf_dir, wid.lstrip("#")))
    ids = [c["@id"] for c in conns_out]
    if len(set(ids)) != len(ids):
        raise RecipeError("duplicate connection ids")

    graph.append({"@id": "ro-crate-metadata.json", "@type": "CreativeWork", "about": ref("./"),
                  "conformsTo": [ref(CRATE), ref(PROFILE)]})
    graph.append({
        "@id": "./", "@type": "Dataset", "name": "FCC-ee GenToAna recipe",
        "description": "The FCC-ee GenToAna workflow (%s), generated from the CWL, as steps "
                       "with typed input and output ports." % main,
        "datePublished": DATE_PUBLISHED, "license": ref(LICENSE), "conformsTo": [ref(PROFILE)],
        "mainEntity": ref(main), "hasPart": [ref(main)] + [ref(p) for p in file_ids]})
    graph.append({"@id": LICENSE, "@type": "CreativeWork", "name": "CC-BY-SA-4.0",
                  "description": "Creative Commons Attribution-ShareAlike 4.0 International, "
                                 "the license of the tutorial repository"})
    graph.append({
        "@id": main, "@type": ["File", "SoftwareSourceCode", "ComputationalWorkflow"],
        "name": Path(main).name, "programmingLanguage": ref("#cwl"),
        "step": [ref(s["@id"]) for s in steps_out],
        "connection": [ref(c["@id"]) for c in conns_out], "conformsTo": ref(BIOSCHEMAS)})
    graph.append({"@id": "#cwl", "@type": "ComputerLanguage", "name": "Common Workflow Language",
                  "url": "https://www.commonwl.org/", "version": "v1.0"})
    for step in steps_out:
        graph.append(step)
    graph += ports_out + conns_out
    for kind in sorted({p["additionalProperty"][0]["@id"] for p in ports_out}):
        graph.append({"@id": kind, "@type": "PropertyValue", "name": "bundleKind",
                      "value": kind[len("#bundleKind-"):]})
    for p in file_ids:
        graph.append({"@id": p, "@type": "File", "name": Path(p).name})
    graph.append({"@id": PROFILE, "@type": ["CreativeWork", "http://www.w3.org/ns/dx/prof/Profile"],
                  "name": "Workflow RO-Crate Profile", "version": "1.1"})
    graph.append({"@id": BIOSCHEMAS,
                  "@type": ["CreativeWork", "http://www.w3.org/ns/dx/prof/Profile"],
                  "name": "Bioschemas ComputationalWorkflow profile", "version": "1.0-RELEASE"})
    dup = {e["@id"] for e in graph if [x["@id"] for x in graph].count(e["@id"]) > 1}
    if dup:
        raise RecipeError("duplicate entity ids: %s" % ", ".join(sorted(dup)))
    return {"@context": CRATE + "/context", "@graph": graph}


def pack(cwl: str) -> dict:
    p = subprocess.run(PACK + [cwl], capture_output=True, text=True)
    if p.returncode != 0:
        raise RecipeError("cwltool --pack %s failed:\n%s" % (cwl, p.stderr[-2000:]))
    return json.loads(p.stdout)


def generate(packed: List[dict], main: str = DEFAULT_MAIN) -> str:
    return json.dumps(build([Workflows(p) for p in packed], main), indent=2, sort_keys=True) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cwl", action="append", default=[], help="workflow to pack and read")
    ap.add_argument("--packed", action="append", default=[], help="packed workflow (JSON)")
    ap.add_argument("--main", default=None,
                    help="repository path of the main workflow (default: the first --cwl, "
                         "else " + DEFAULT_MAIN + ")")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if not args.cwl and not args.packed:
        ap.error("give --cwl or --packed")
    try:
        packed = [pack(c) for c in args.cwl] + \
                 [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.packed]
        text = generate(packed, args.main or (args.cwl[0] if args.cwl else DEFAULT_MAIN))
    except (RecipeError, OSError, ValueError, KeyError) as e:
        print("make_recipe: %s" % e, file=sys.stderr)
        return 1
    Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
