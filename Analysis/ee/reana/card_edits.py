"""Apply a design's edit list to a Delphes card and its output settings.

Every edit must match; a miss raises EditError naming the edit's index and kind, so a
design can never silently produce an unchanged card. Line-based, standard library only,
Python 3.9.
"""
from __future__ import annotations

import re
from typing import List, Tuple

COLUMNS = ["type", "label", "zmin", "zmax", "r", "thickness", "x0", "n_meas",
           "stereo_up", "stereo_down", "reso_up", "reso_down", "flag"]
TRACKER_CLASS = "TrackCovariance"
GEOMETRY_SET = "DetectorGeometry"
MODULE_RE = re.compile(r"^module\s+(\S+)\s+(\S+)\s*\{")


class EditError(ValueError):
    pass


def _fail(i: int, kind: str, msg: str):
    raise EditError("edit %d (%s): %s" % (i, kind, msg))


def _braces(line: str) -> int:
    if line.lstrip().startswith("#"):
        return 0
    return line.count("{") - line.count("}")


def _block_end(lines: List[str], start: int) -> int:
    """Index of the line closing the block opened on line `start`."""
    depth = 0
    for j in range(start, len(lines)):
        depth += _braces(lines[j])
        if depth <= 0:
            return j
    raise EditError("unterminated block opened at line %d" % (start + 1))


def _modules(lines: List[str]) -> list:
    """(class, name, first line, last line) of every top-level module block."""
    out, i = [], 0
    while i < len(lines):
        m = MODULE_RE.match(lines[i])
        if m:
            end = _block_end(lines, i)
            out.append((m.group(1), m.group(2), i, end))
            i = end + 1
        else:
            i += 1
    return out


def _set_value(lines: List[str], lo: int, hi: int, name: str, value: str, i: int, where: str,
               top_level: bool) -> None:
    pat = re.compile(r"^(\s*set\s+%s\s+)(.*?)(\r?\n?)$" % re.escape(name))
    skip = set()
    if top_level:
        for _, _, a, b in _modules(lines):
            skip.update(range(a, b + 1))
    hits = [j for j in range(lo, hi + 1) if j not in skip and pat.match(lines[j])]
    if len(hits) != 1:
        _fail(i, "set", "found %d lines 'set %s' %s, expected 1" % (len(hits), name, where))
    m = pat.match(lines[hits[0]])
    if _braces(lines[hits[0]]) != 0:
        _fail(i, "set", "'set %s' opens a multi-line block; use 'replace' for multi-line values"
              % name)
    lines[hits[0]] = m.group(1) + value + m.group(3)


def _edit_set(lines: List[str], i: int, spec: dict) -> None:
    name, value, module = spec.get("name"), spec.get("value"), spec.get("module")
    if not isinstance(name, str) or not isinstance(value, str):
        _fail(i, "set", "needs string 'name' and 'value'")
    if module is None:
        _set_value(lines, 0, len(lines) - 1, name, value, i, "at the top level", True)
        return
    found = [m for m in _modules(lines) if m[1] == module]
    if len(found) != 1:
        _fail(i, "set", "found %d modules named %r, expected 1" % (len(found), module))
    _, _, a, b = found[0]
    _set_value(lines, a + 1, b - 1, name, value, i, "in module %s" % module, False)


def _geometry_rows(lines: List[str], i: int, kind: str) -> list:
    """(line index, label) of each geometry row of the TrackCovariance module."""
    mods = [m for m in _modules(lines) if m[0] == TRACKER_CLASS]
    if len(mods) != 1:
        _fail(i, kind, "found %d %s modules, expected 1" % (len(mods), TRACKER_CLASS))
    _, _, a, b = mods[0]
    start = next((j for j in range(a, b + 1)
                  if re.match(r"^\s*set\s+%s\s*\{" % GEOMETRY_SET, lines[j])), None)
    if start is None:
        _fail(i, kind, "no %s block in %s" % (GEOMETRY_SET, TRACKER_CLASS))
    end = _block_end(lines, start)
    rows = []
    for j in range(start + 1, end):
        f = lines[j].split()
        if f and f[0] in ("1", "2") and not lines[j].lstrip().startswith("#"):
            if len(f) != len(COLUMNS):
                _fail(i, kind, "geometry row at line %d has %d fields, expected %d"
                      % (j + 1, len(f), len(COLUMNS)))
            rows.append((j, f[1]))
    return rows


def _row_line(rows: list, sel: dict, i: int, kind: str) -> int:
    label, index = sel.get("label"), sel.get("index")
    if not isinstance(index, int) or isinstance(index, bool):
        _fail(i, kind, "row selector needs an integer 'index'")
    same = [j for j, lab in rows if lab == label]
    if not same:
        _fail(i, kind, "no geometry row labelled %r" % (label,))
    if not 0 <= index < len(same):
        _fail(i, kind, "index %d out of range for label %r (%d rows)" % (index, label, len(same)))
    return same[index]


def _edit_geometry(lines: List[str], i: int, edit: dict) -> None:
    spec = edit["geometry"]
    rows = _geometry_rows(lines, i, "geometry")
    if "insert" in edit:
        sel = spec.get("after")
        if not isinstance(sel, dict):
            _fail(i, "geometry", "insert needs geometry.after {label, index}")
        vals = edit["insert"]
        if not (isinstance(vals, list) and len(vals) == len(COLUMNS)
                and all(isinstance(v, str) and len(v.split()) == 1 for v in vals)):
            _fail(i, "geometry", "insert needs %d single-token strings" % len(COLUMNS))
        at = _row_line(rows, sel, i, "geometry")
        indent = re.match(r"\s*", lines[at]).group(0)
        eol = "\n" if lines[at].endswith("\n") else ""
        if not eol:
            lines[at] += "\n"
            eol = ""
        lines.insert(at + 1, indent + " ".join(vals) + "\n")
        return
    at = _row_line(rows, spec, i, "geometry")
    if edit.get("remove") is True:
        del lines[at]
        return
    changes = edit.get("set")
    if not isinstance(changes, dict) or not changes:
        _fail(i, "geometry", "needs 'set', 'remove' or 'insert'")
    line = lines[at]
    spans = [m.span() for m in re.finditer(r"\S+", line)]
    for col, val in sorted(changes.items(), key=lambda kv: -COLUMNS.index(kv[0])
                           if kv[0] in COLUMNS else 0):
        if col not in COLUMNS:
            _fail(i, "geometry", "unknown column %r (known: %s)" % (col, ", ".join(COLUMNS)))
        if not isinstance(val, str) or not val.split() or len(val.split()) != 1:
            _fail(i, "geometry", "value for %r must be one string without spaces" % col)
        s, e = spans[COLUMNS.index(col)]
        line = line[:s] + val + line[e:]
    lines[at] = line


def _replace(texts: dict, i: int, spec: dict) -> None:
    f, old, new, count = spec.get("file"), spec.get("old"), spec.get("new"), spec.get("count")
    if f not in texts:
        _fail(i, "replace", "file must be 'card' or 'output_settings', not %r" % (f,))
    if not (isinstance(old, str) and old and isinstance(new, str)
            and isinstance(count, int) and count >= 1):
        _fail(i, "replace", "needs non-empty 'old', string 'new' and integer 'count' >= 1")
    n = texts[f].count(old)
    if n != count:
        _fail(i, "replace", "%r occurs %d times in %s, expected %d" % (old, n, f, count))
    texts[f] = texts[f].replace(old, new)


def apply(card_text: str, settings_text: str, edits: list) -> Tuple[str, str]:
    texts = {"card": card_text, "output_settings": settings_text}
    for i, edit in enumerate(edits):
        if not isinstance(edit, dict):
            _fail(i, "?", "an edit must be an object")
        before = dict(texts)
        if "replace" in edit:
            _replace(texts, i, edit["replace"])
        elif "geometry" in edit:
            lines = texts["card"].splitlines(keepends=True)
            _edit_geometry(lines, i, edit)
            texts["card"] = "".join(lines)
        elif "set" in edit:
            lines = texts["card"].splitlines(keepends=True)
            _edit_set(lines, i, edit["set"])
            texts["card"] = "".join(lines)
        else:
            _fail(i, "?", "unknown edit kind (keys: %s)" % ", ".join(sorted(edit)))
        if texts == before:
            _fail(i, next(k for k in ("replace", "geometry", "set") if k in edit),
                  "changes nothing (the new value equals the current one)")
    return texts["card"], texts["output_settings"]
