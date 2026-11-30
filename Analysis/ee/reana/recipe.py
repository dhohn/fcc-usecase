#!/usr/bin/env python3
"""Read the recipe crate (recipe/ro-crate-metadata.json, generated from the CWL by
tools/make_recipe.py): the steps with their input and output ports and the connections
between them.

Standard library only, Python 3.9.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Union

DEFAULT = "recipe/ro-crate-metadata.json"
KINDS = ("sample", "product", "record", "file", "parameter", "directory")


@dataclass
class Port:
    id: str
    name: str
    kind: str    # bundleKind: sample | product | record | file | parameter | directory


@dataclass
class Step:
    name: str
    inputs: List[Port] = field(default_factory=list)
    outputs: List[Port] = field(default_factory=list)
    files: List[str] = field(default_factory=list)       # repo-relative defining files
    parameters: List[str] = field(default_factory=list)  # scalar inputs (parameters)


def _ids(value) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        value = [value]
    return [v["@id"] if isinstance(v, dict) else v for v in value]


def aslist(value) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


class Recipe:
    def __init__(self, doc: dict):
        graph = doc.get("@graph") if isinstance(doc, dict) else None
        if not isinstance(graph, list):
            raise ValueError("recipe crate has no @graph")
        self._e: Dict[str, dict] = {e["@id"]: e for e in graph if "@id" in e}
        root = self._get("./", "the root dataset")
        main = self._get(self._one(root, "mainEntity"), "the main entity")
        raw = []
        for sid in _ids(main.get("step")):
            s = self._get(sid, "a step of %s" % main["@id"])
            if "name" not in s or "position" not in s:
                raise ValueError("step %s needs name and position" % sid)
            raw.append(s)
        if not raw:
            raise ValueError("main entity %s has no step" % main["@id"])
        raw.sort(key=lambda s: s["position"])
        names = [s["name"] for s in raw]
        for n in names:
            if names.count(n) > 1:
                raise ValueError("duplicate step name %r" % n)
        self._steps = [self._step(s) for s in raw]
        self._owner: Dict[str, str] = {}
        for s in self._steps:
            for p in s.inputs + s.outputs:
                if p.id in self._owner:
                    raise ValueError("port %s belongs to more than one step" % p.id)
                self._owner[p.id] = s.name
        inputs = {p.id for s in self._steps for p in s.inputs}
        outputs = {p.id for s in self._steps for p in s.outputs}
        self._edges = []  # (source port id, target port id)
        for c in self._e.values():
            if "ParameterConnection" in _ids(c.get("@type")):
                src = self._one(c, "sourceParameter")
                dst = self._one(c, "targetParameter")
                if src not in outputs:
                    raise ValueError("connection %s: source %s is not an output port of a step" % (c["@id"], src))
                if dst not in inputs:
                    raise ValueError("connection %s: target %s is not an input port of a step" % (c["@id"], dst))
                self._edges.append((src, dst))

    def _get(self, eid: str, what: str) -> dict:
        if eid not in self._e:
            raise ValueError("missing entity %s (%s)" % (eid, what))
        return self._e[eid]

    @staticmethod
    def _one(entity: dict, prop: str) -> str:
        ids = _ids(entity.get(prop))
        if len(ids) != 1:
            raise ValueError("%s needs exactly one %s" % (entity["@id"], prop))
        return ids[0]

    def _properties(self, entity: dict) -> List[dict]:
        """The additionalProperty values of an entity, inline or referenced by @id."""
        props = aslist(entity.get("additionalProperty"))
        return [self._e.get(p["@id"], {}) if set(p) == {"@id"} else p
                for p in props if isinstance(p, dict)]

    def _port(self, pid: str) -> Port:
        e = self._get(pid, "a port")
        for key in ("name", "additionalType"):
            if key not in e:
                raise ValueError("port %s has no %s" % (pid, key))
        kind = None
        for prop in self._properties(e):
            if prop.get("name") == "bundleKind":
                kind = prop.get("value")
                if kind not in KINDS:
                    raise ValueError("port %s: bundleKind %r is not one of %s"
                                     % (pid, kind, ", ".join(KINDS)))
        if kind is None:
            raise ValueError("port %s has no bundleKind" % pid)
        return Port(pid, e["name"], kind)

    def _step(self, s: dict) -> Step:
        inputs, params = [], []
        for pid in _ids(s.get("input")):
            e = self._get(pid, "input of %s" % s["@id"])
            if e.get("additionalType") == "PropertyValue":
                params.append(e["name"])
                continue
            port = self._port(pid)
            (params if port.kind == "parameter" else inputs).append(
                port.name if port.kind == "parameter" else port)
        return Step(s["name"], inputs, [self._port(p) for p in _ids(s.get("output"))],
                    _ids(s.get("hasPart")), params)

    def steps(self) -> List[Step]:
        return list(self._steps)

    def connections(self) -> List[tuple]:
        """(source output port id, target input port id) of every connection."""
        return list(self._edges)

    def step_of(self, port_id: str) -> str:
        """Name of the step a port belongs to."""
        return self._owner[port_id]

    def consumers(self, port_id: str) -> List[str]:
        """Steps whose input ports are connected to this output port, in recipe order."""
        targets = {self._owner[t] for s, t in self._edges if s == port_id}
        return [s.name for s in self._steps if s.name in targets]

    def downstream(self, step_names: List[str]) -> List[str]:
        """The steps and every step reachable from them through connections, in recipe order."""
        known = {s.name for s in self._steps}
        for n in step_names:
            if n not in known:
                raise KeyError("unknown step %r" % n)
        reached = set(step_names)
        todo = list(step_names)
        while todo:
            name = todo.pop()
            step = next(s for s in self._steps if s.name == name)
            for out in step.outputs:
                for c in self.consumers(out.id):
                    if c not in reached:
                        reached.add(c)
                        todo.append(c)
        return [s.name for s in self._steps if s.name in reached]


def load(path: Union[str, Path] = DEFAULT) -> Recipe:
    return Recipe(json.loads(Path(path).read_text(encoding="utf-8")))
