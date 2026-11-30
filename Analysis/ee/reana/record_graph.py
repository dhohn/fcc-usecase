#!/usr/bin/env python3
"""Draw how sample records relate: datasets, definitions, runs, variants.

Usage: record_graph.py [--format mermaid|dot] PATH...

Each PATH is a record file or a directory (its *-ro-crate-metadata.json files, not
recursive). Records are joined on identifiers; an identifier that a record refers to but
no given record describes is drawn as external. Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import records

Edge = Tuple[str, str, str]


class Graph:
    def __init__(self) -> None:
        self.nodes: Dict[str, dict] = {}
        self.edges: List[Edge] = []

    def node(self, id_: str, kind: str, label: str) -> None:
        """Add a node; a real kind replaces 'external', never the other way round."""
        old = self.nodes.get(id_)
        if old is None or old["kind"] == "external":
            self.nodes[id_] = {"kind": kind, "label": label}

    def edge(self, a: str, b: str, label: str) -> None:
        if (a, b, label) not in self.edges:
            self.edges.append((a, b, label))


def _short_def(def_id: str) -> str:
    return def_id[len(records.PREFIX):] if def_id.startswith(records.PREFIX) else def_id


def build_graph(docs: List[dict]) -> Graph:
    g = Graph()
    for doc in docs:
        ds = records.dataset(doc)
        ident = ds["identifier"]
        prod = records.producer(doc)
        g.node(ident, "produced" if prod else "dataset", "%s\n%s" % (ds["name"], ident))
        d = records.definition(doc)
        if d:
            g.node(d["identifier"], "definition", _short_def(d["identifier"]))
            g.edge(ident, d["identifier"], "exampleOfWork")
        inputs = records.based_on(doc)
        for i in inputs:
            g.node(i, "external", i)
        if not prod:
            for i in inputs:
                g.edge(ident, i, "isBasedOn")
        if prod:
            run = "run:" + ident
            g.node(run, "run", "%s @ %s\n%s" % (prod["spec"], prod["commit"][:7], prod["step"]))
            g.edge(run, ident, "result")
            for i in inputs:
                g.edge(i, run, "input")
        rel = records.relation(doc)
        if rel:
            g.node(rel[1], "external", rel[1])
            g.edge(ident, rel[1], rel[0])
    return g


def load_paths(paths: List[str]) -> List[dict]:
    docs = []
    for p in map(Path, paths):
        files = sorted(p.glob("*-ro-crate-metadata.json")) if p.is_dir() else [p]
        for f in files:
            docs.append(records.load_record(f.name, f.parent))
    return docs


def _mid(id_: str, ids: List[str]) -> str:
    return "n%d" % ids.index(id_)


def _q(text: str) -> str:
    """Mermaid: a double quote cannot be escaped inside a quoted label, use '."""
    return text.replace('"', "'")


def _dot(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def render_mermaid(g: Graph) -> str:
    ids = list(g.nodes)
    out = ["flowchart LR"]
    for i in ids:
        n = g.nodes[i]
        label = _q(n["label"]).replace("\n", "<br/>")
        shape = {"definition": '{{"%s"}}', "run": '[["%s"]]'}.get(n["kind"], '["%s"]')
        out.append("  %s%s:::%s" % (_mid(i, ids), shape % label, n["kind"]))
    for a, b, label in g.edges:
        out.append('  %s -->|"%s"| %s' % (_mid(a, ids), _q(label).replace("\n", " "), _mid(b, ids)))
    out += ["  classDef produced stroke-width:3px",
            "  classDef external stroke-dasharray:4 3,fill:none",
            "  classDef definition fill:#eef"]
    return "\n".join(out)


def render_dot(g: Graph) -> str:
    ids = list(g.nodes)
    out = ["digraph records {", "  rankdir=LR;", "  node [shape=box];"]
    for i in ids:
        n = g.nodes[i]
        attrs = {"definition": "shape=hexagon", "run": "shape=box, style=rounded",
                 "external": "style=dashed", "produced": "penwidth=3"}.get(n["kind"], "")
        label = "\\n".join(_dot(x) for x in n["label"].split("\n"))
        out.append('  %s [label="%s"%s];' % (_mid(i, ids), label, ", " + attrs if attrs else ""))
    for a, b, label in g.edges:
        out.append('  %s -> %s [label="%s"];' % (_mid(a, ids), _mid(b, ids), _dot(label)))
    out.append("}")
    return "\n".join(out)


def render(g: Graph, fmt: str) -> str:
    return render_dot(g) if fmt == "dot" else render_mermaid(g)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--format", choices=["mermaid", "dot"], default="mermaid")
    ap.add_argument("paths", nargs="+", metavar="PATH")
    args = ap.parse_args(argv)
    try:
        docs = load_paths(args.paths)
    except (OSError, ValueError, KeyError) as e:
        print("record_graph: %s" % e, file=sys.stderr)
        return 1
    print(render(build_graph(docs), args.format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
