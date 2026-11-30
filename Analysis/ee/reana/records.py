"""Read and write the RO-Crate records that describe the tutorial samples.

A record is a detached RO-Crate (JSON-LD) with one root Dataset per sample.
Standard library only, Python 3.9 (runs in the alma9 and wlcg-wn images).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

CONTEXT = "https://w3id.org/ro/crate/1.2/context"
PREFIX = "fcc-tutorial:"
GIGA_EV = "http://qudt.org/vocab/unit/GigaEV"
UNITS = {
    "ecm": {"unitText": "GeV", "unitCode": GIGA_EV},
    "crossSection": {"unitText": "pb"},
}
WFRUN_CONTEXT = "https://w3id.org/ro/terms/workflow-run/context"
PROFILES = ("https://w3id.org/ro/wfrun/process/0.6", "https://w3id.org/ro/wfrun/workflow/0.6")
LICENSE = "https://spdx.org/licenses/CC-BY-SA-4.0"
RELATION = "relationType"
# the repository the code, specs and recipe are published in; records link to files at a commit
REPOSITORY = "https://github.com/dhohn/fcc-usecase"
SPEC_BLOB = REPOSITORY + "/blob/"


class FileEntry(NamedTuple):
    name: str
    size: int
    sha256: str


class Location(NamedTuple):
    base_url: str
    needs_token: bool


def http_url(url: str) -> str:
    """davs:// is WebDAV over TLS: fetch it as https://."""
    return "https://" + url[len("davs://"):] if url.startswith("davs://") else url


# Schemes the token may travel over. http:// is never in this tuple; only the tests,
# which run local plain-http servers, extend it.
TOKEN_SCHEMES = ("https", "root")


def token_refusal(url: str) -> Optional[str]:
    """Why the S4P_TOKEN must not be sent to `url`, or None when it may be.

    The token goes only to https:// (and root://) hosts listed in the environment
    variable S4P_TOKEN_HOSTS (comma-separated host or host:port, compared
    case-insensitively with the URL's netloc). Records come from third parties, so
    a record alone never decides where the token goes.
    """
    parts = urllib.parse.urlsplit(http_url(url))
    if parts.scheme not in TOKEN_SCHEMES:
        return "%s: the token is never sent over %s://" % (url, parts.scheme)
    allowed = [h.strip().lower() for h in os.environ.get("S4P_TOKEN_HOSTS", "").split(",")
               if h.strip()]
    if not allowed:
        return ("%s: S4P_TOKEN_HOSTS is not set, so the token is not sent to host %s"
                % (url, parts.netloc))
    if parts.netloc.lower() not in allowed:
        return "%s: host %s is not listed in S4P_TOKEN_HOSTS" % (url, parts.netloc)
    return None


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Drop the Authorization header when a redirect changes scheme or host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        a, b = urllib.parse.urlsplit(newurl), urllib.parse.urlsplit(req.full_url)
        if new is not None and (a.scheme, a.netloc) != (b.scheme, b.netloc):
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(SameHostRedirect)


def _get(url: str, token: Optional[str] = None) -> bytes:
    req = urllib.request.Request(url)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with build_opener().open(req, timeout=60) as r:
        return r.read()


def load_record(ref: str, base_dir: Path) -> dict:
    """Load a record from a path relative to base_dir or from an https:// (davs://) URL.

    The URL is fetched anonymously first. Only after a 401/403 is S4P_TOKEN sent, and
    only to a host allowed by S4P_TOKEN_HOSTS (see token_refusal). Client errors are
    not retried.
    """
    plain_http = ref.startswith("http://")
    if plain_http and "http" not in TOKEN_SCHEMES:  # only the tests extend TOKEN_SCHEMES
        raise ValueError("record %s: http:// is not supported, use https://" % ref)
    url = http_url(ref)
    if not (url.startswith("https://") or plain_http):
        with open(Path(base_dir) / ref, encoding="utf-8") as f:
            return json.load(f)
    last = None
    for attempt in range(3):
        try:
            return json.loads(_get(url).decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return _load_with_token(url, e.code)
            if e.code < 500:
                raise
            last = e
        except OSError as e:
            last = e
        time.sleep(attempt + 1)
    raise last


def _load_with_token(url: str, code: int) -> dict:
    token = os.environ.get("S4P_TOKEN")
    if not token:
        raise ValueError("record %s needs a token (HTTP %d) and S4P_TOKEN is not set"
                         % (url, code))
    refusal = token_refusal(url)
    if refusal:
        raise ValueError("record %s needs a token (HTTP %d): %s" % (url, code, refusal))
    return json.loads(_get(url, token).decode("utf-8"))


def _entities(doc: dict) -> dict:
    return {e["@id"]: e for e in doc["@graph"]}


def _ref(entity) -> str:
    return entity["@id"] if isinstance(entity, dict) else entity


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def dataset(doc: dict) -> dict:
    ents = _entities(doc)
    return ents[_ref(ents["ro-crate-metadata.json"]["about"])]


def _resolve(doc: dict, items) -> List[dict]:
    ents = _entities(doc)
    return [ents[i["@id"]] if set(i) == {"@id"} else i for i in _as_list(items)]


def physics(doc: dict) -> dict:
    return {p["name"]: p["value"] for p in _resolve(doc, dataset(doc).get("additionalProperty"))
            if p["name"] != RELATION}


def files(doc: dict) -> List[FileEntry]:
    ents = _entities(doc)
    out = []
    for part in _as_list(dataset(doc).get("hasPart")):
        e = ents[_ref(part)]
        if "ComputationalWorkflow" in _as_list(e.get("@type")):  # the spec of the run
            continue
        out.append(FileEntry(e["name"], int(e["contentSize"]), e["sha256"]))
    return out


def locations(doc: dict) -> List[Location]:
    ents = _entities(doc)
    out = []
    for d in _as_list(dataset(doc).get("distribution")):
        e = ents[_ref(d)] if _ref(d) in ents else d
        out.append(Location(e["contentUrl"], e.get("conditionsOfAccess") == "bearer token"))
    return out


def is_url(loc: str) -> bool:
    return "://" in loc


def absolute_locations(doc: dict, ref: str, base_dir: Path) -> List[Location]:
    """The record's locations with relative ones resolved next to the record itself.

    A relative base_url (e.g. "./") is joined to the directory of the record: a
    directory path when `ref` is a path (relative to base_dir), urljoin when `ref` is
    an https:// (davs://) URL. Records are untrusted, so a relative location that is an
    absolute path or leaves the record's directory raises ValueError. Absolute
    locations (those with a scheme) are returned unchanged.
    """
    out = []
    ref_url = http_url(ref)
    ref_is_url = ref_url.startswith("https://") or ref_url.startswith("http://")
    for loc in locations(doc):
        if is_url(loc.base_url):
            out.append(loc)
            continue
        rel = loc.base_url
        if (not rel or rel.startswith("/") or "\\" in rel or "\0" in rel
                or Path(rel).is_absolute()):
            raise ValueError("relative location %r in record %s is not a relative path"
                             % (rel, ref))
        if ref_is_url:
            top = ref_url.rsplit("/", 1)[0] + "/"
            joined = urllib.parse.urljoin(top, rel)
            if not joined.endswith("/"):
                joined += "/"
            if not joined.startswith(top):
                raise ValueError("relative location %r leaves the directory of record %s "
                                 "(outside %s)" % (rel, ref, top))
            out.append(Location(joined, loc.needs_token))
        else:
            top = os.path.normpath(str((Path(base_dir) / ref).parent))
            joined = os.path.normpath(os.path.join(top, rel))
            if joined != top and not joined.startswith(top.rstrip(os.sep) + os.sep):
                raise ValueError("relative location %r leaves the directory of record %s "
                                 "(outside %s)" % (rel, ref, top))
            out.append(Location(joined.rstrip(os.sep) + os.sep, loc.needs_token))
    return out


def definition(doc: dict) -> Optional[dict]:
    ref = dataset(doc).get("exampleOfWork")
    return _entities(doc).get(_ref(ref)) if ref else None


def producer(doc: dict) -> Optional[dict]:
    for e in doc["@graph"]:
        if e.get("@type") != "CreateAction":
            continue
        instrument = _entities(doc)[_ref(e["instrument"])]
        spec_url = instrument["@id"]
        spec = spec_url.split("/blob/", 1)[-1].split("/", 1)[-1]
        params = {p["name"]: p["value"] for p in _resolve(doc, e.get("object"))
                  if p.get("@type") == "PropertyValue"}
        step = e.get("name", "").split("Run of step ", 1)[-1]
        return {"repository": instrument["codeRepository"], "commit": instrument["version"],
                "spec": spec, "step": step, "parameters": params}
    return None


def relation(doc: dict) -> Optional[Tuple[str, str]]:
    """(relation type, identifier of the original), or None."""
    for p in _resolve(doc, dataset(doc).get("additionalProperty")):
        if p["name"] == RELATION:
            return p["value"], _ref(p["valueReference"])
    return None


def based_on(doc: dict) -> List[str]:
    return [_ref(i) for i in _as_list(dataset(doc).get("isBasedOn"))]


def canonical(content: dict) -> str:
    return json.dumps(content, sort_keys=True, separators=(",", ":"))


def definition_id(name: str, content: dict) -> str:
    digest = hashlib.sha256(canonical(content).encode("utf-8")).hexdigest()
    return "%sdef/%s-%s" % (PREFIX, name, digest[:12])


def is_safe_relpath(name: str) -> bool:
    """A bundle-relative POSIX path: segments are plain names (no empty, '.', '..', backslash,
    NUL; not absolute)."""
    if not isinstance(name, str) or not name or "\\" in name or "\0" in name:
        return False
    return all(seg not in ("", ".", "..") for seg in name.split("/"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_parts(image: str) -> dict:
    """Split a container image string into registry, name and tag (or digest).

    The first path component is the registry when it has a '.' or ':' or is localhost;
    otherwise the image is on Docker Hub (docker.io, single names under library/).
    """
    rest, _, digest = image.partition("@")
    first, slash, tail = rest.partition("/")
    if slash and ("." in first or ":" in first or first == "localhost"):
        registry, path = first, tail
    else:
        registry, path = "docker.io", rest
        if "/" not in path.split(":")[0]:
            path = "library/" + path
    name, colon, tag = path.rpartition(":")
    if not colon or "/" in tag:
        name, tag = path, ""
    parts = {"registry": registry, "name": name}
    if tag:
        parts["tag"] = tag
    if digest.startswith("sha256:"):
        parts["sha256"] = digest[len("sha256:"):]
    return parts


def _prop(id_: str, name: str, value, **extra) -> dict:
    p = {"@id": id_, "@type": "PropertyValue", "name": name, "value": value}
    p.update(extra)
    return p


def build_record(name: str, description: str, files: List[FileEntry],
                 locations: List[Location], physics: dict, definition_content: dict,
                 create_action: Optional[dict] = None, based_on: List[str] = (),
                 relation: Optional[Tuple[str, str]] = None,
                 keywords: List[str] = (), identifier: Optional[str] = None) -> dict:
    """Build a record. The root dataset's @id is its identifier (default fcc-tutorial:<name>).

    Contextual entities (properties, distributions, the run) keep local #... ids derived
    from `name`. A file's @id is its absolute URL under the first location, or #<name>
    when there is no location (a detached crate needs absolute URLs, so only tests omit it).
    """
    identifier = identifier or PREFIX + name
    # `identifier` is authoritative: ro-crate-py rewrites the root @id to "<identifier>/",
    # so consumers must join records on `identifier`, not on the root @id.
    root_id = identifier
    local = "#" + name
    def_id = definition_id(name, definition_content)
    props = [_prop("%s-%s" % (local, k), k, v, **UNITS.get(k, {})) for k, v in physics.items()]
    if relation:
        props.append(_prop("%s-%s" % (local, RELATION), RELATION, relation[0],
                           valueReference={"@id": relation[1]}))

    graph = []
    base = locations[0].base_url.rstrip("/") + "/" if locations else None
    file_ents = [{"@id": base + urllib.parse.quote(f.name) if base else "#" + f.name,
                  "@type": "File", "name": f.name,
                  "contentSize": str(f.size), "sha256": f.sha256} for f in files]
    dist_ents = []
    for i, loc in enumerate(locations):
        d = {"@id": "#distribution-%d" % i, "@type": "DataDownload", "contentUrl": loc.base_url}
        if loc.needs_token:
            d["conditionsOfAccess"] = "bearer token"
        dist_ents.append(d)

    root = {"@id": root_id, "@type": "Dataset", "identifier": identifier,
            "name": name, "description": description,
            "additionalProperty": [{"@id": p["@id"]} for p in props],
            "hasPart": [{"@id": e["@id"]} for e in file_ents],
            "distribution": [{"@id": e["@id"]} for e in dist_ents],
            "exampleOfWork": {"@id": def_id}}
    if keywords:
        root["keywords"] = list(keywords)
    if based_on:
        root["isBasedOn"] = [{"@id": i} for i in based_on]

    graph.append({"@id": "ro-crate-metadata.json", "@type": "CreativeWork",
                  "conformsTo": {"@id": "https://w3id.org/ro/crate/1.2"},
                  "about": {"@id": root_id}})
    graph.append(root)
    graph.extend(file_ents)
    graph.extend(dist_ents)
    graph.extend(props)
    graph.append({"@id": def_id, "@type": "CreativeWork", "identifier": def_id,
                  "name": "Definition of " + name, "text": canonical(definition_content)})
    for i in list(based_on) + ([relation[1]] if relation and relation[1] not in based_on else []):
        # not a Dataset: ro-crate-py 1.2 rejects a Dataset that the root does not list in hasPart
        graph.append({"@id": i, "@type": "CreativeWork", "identifier": i})

    if create_action:
        a = create_action
        spec_url = "%s%s/%s" % (SPEC_BLOB, a["commit"], a["spec"])
        lang = {"@id": "#reana-serial", "@type": "ComputerLanguage", "name": "REANA serial", "version": "0.9.0",
                "url": "https://docs.reana.io/running-workflows/supported-systems/serial/"}
        graph.append({"@id": spec_url,
                      "@type": ["File", "SoftwareSourceCode", "ComputationalWorkflow"],
                      "name": a["spec"], "codeRepository": a["repository"],
                      "version": a["commit"], "programmingLanguage": {"@id": lang["@id"]}})
        # Process Run Crate + Workflow Run Crate: the root claims both profiles
        root["conformsTo"] = [{"@id": u} for u in PROFILES]
        root["mainEntity"] = {"@id": spec_url}
        root["hasPart"].append({"@id": spec_url})
        root["datePublished"] = a["end_time"][:10]
        root["license"] = {"@id": LICENSE}
        graph.append({"@id": LICENSE, "@type": "CreativeWork", "name": "CC-BY-SA-4.0",
                      "description": "Creative Commons Attribution-ShareAlike 4.0 International, the license of the tutorial repository"})
        for u in PROFILES:
            graph.append({"@id": u, "@type": ["CreativeWork", "Profile"],
                          "name": "Workflow Run Crate profile " + u.split("/")[-2],
                          "version": u.rsplit("/", 1)[1]})
        graph.append(lang)
        cid = "#create-" + name
        params = [_prop("%s-param-%s" % (cid, k), k, v) for k, v in a["parameters"].items()]
        image = {"@id": cid + "-containerImage", "@type": "ContainerImage",
                 "additionalType": {"@id": "https://w3id.org/ro/terms/workflow-run#DockerImage"}}
        image.update(image_parts(a["image"]))
        graph.extend(params)
        graph.append(image)
        action = {"@id": cid, "@type": "CreateAction",
                  "name": "Run of step %s" % a["step"],
                  "result": {"@id": root_id}, "instrument": {"@id": spec_url},
                  "object": [{"@id": p["@id"]} for p in params] + [{"@id": i} for i in based_on],
                  "location": a["output_path"],
                  "containerImage": {"@id": image["@id"]},
                  "endTime": a["end_time"]}
        if a.get("start_time"):
            action["startTime"] = a["start_time"]
        if a.get("agent"):
            action["agent"] = a["agent"]
        graph.append(action)
        root["mentions"] = [{"@id": cid}]
        if a.get("step_ref"):
            # Provenance Run Crate: a ControlAction whose instrument is the recipe's step
            graph.append({"@id": a["step_ref"], "@type": "HowToStep", "name": a["step"]})
            graph.append({"@id": "#control-" + name, "@type": "ControlAction",
                          "name": "Control of step %s" % a["step"],
                          "instrument": {"@id": a["step_ref"]}, "object": {"@id": cid}})
            root["mentions"].append({"@id": "#control-" + name})

    # the run terms (ContainerImage, containerImage, registry, tag) are not in the RO-Crate context
    return {"@context": [CONTEXT, WFRUN_CONTEXT] if create_action else CONTEXT, "@graph": graph}
