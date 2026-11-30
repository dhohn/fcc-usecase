import hashlib
import json
import shutil
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import records
import stage_out
from conftest import host_of

SIN = b"process mumuH\n"
SPEC = b"version: 0.9.0\n"
DEF_FILES = ["Gen/ee/mumuH.sin"]
ORIG_CONTENT = {"reaction": "R", "ecm": 240, "detector": "IDEA"}


class Dav:
    def __init__(self):
        self.existing = set()   # paths PROPFIND reports as existing
        self.requests = []      # (method, path, Authorization)
        self.bodies = {}        # PUT path -> bytes
        self.raw = {}           # GET path -> bytes
        self.mkcol_status = {}  # path -> status (default 201)
        self.put_redirect = {}  # PUT path -> (status, Location)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _log(self):
                outer.requests.append((self.command, self.path, self.headers.get("Authorization")))

            def _reply(self, code, body=b""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PROPFIND(self):
                self._log()
                self._reply(207 if self.path.rstrip("/") in outer.existing else 404)

            def do_MKCOL(self):
                self._log()
                self._reply(outer.mkcol_status.get(self.path.rstrip("/"), 201))

            def do_PUT(self):
                self._log()
                if self.path in outer.put_redirect:
                    code, loc = outer.put_redirect[self.path]
                    self.send_response(code)
                    self.send_header("Location", loc)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                n = int(self.headers.get("Content-Length", 0))
                outer.bodies[self.path] = self.rfile.read(n)
                self._reply(201)

            def do_GET(self):
                self._log()
                body = outer.raw.get(self.path)
                self._reply(404 if body is None else 200, body or b"")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def methods(self):
        return [m for m, _, _ in self.requests]


@pytest.fixture
def dav(monkeypatch, http_tokens):
    d = Dav()
    monkeypatch.setenv("S4P_TOKEN_HOSTS", host_of(d.url))
    yield d
    d.httpd.shutdown()
    d.httpd.server_close()


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.delenv("S4P_TOKEN_HOSTS", raising=False)
    monkeypatch.delenv("REANA_USER", raising=False)
    monkeypatch.delenv("REANA_WORKFLOW_UUID", raising=False)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace: samples.json + original record, signal files, a definition file."""
    monkeypatch.chdir(tmp_path)
    ee = tmp_path / "Analysis" / "ee"
    (ee / "inputs" / "sig").mkdir(parents=True)
    (ee / "inputs" / "sig" / "sig.edm4hep.root").write_bytes(b"signal bytes")
    (tmp_path / "reana.yaml").write_bytes(SPEC)
    (tmp_path / "Gen" / "ee").mkdir(parents=True)
    (tmp_path / "Gen" / "ee" / "mumuH.sin").write_bytes(SIN)
    orig = records.build_record(
        "sig", "orig", [records.FileEntry("sig.edm4hep.root", 5, "00")],
        [records.Location("https://example.org/x/", False)],
        {"crossSection": 0.5, "kfactor": 1.1, "matchingEfficiency": 0.9, "ecm": 240,
         "detector": "IDEA", "reaction": "R", "finalStatePdgIds": [13, -13],
         "numberOfEvents": 10000},
        ORIG_CONTENT)
    (ee / "records").mkdir()
    (ee / "records" / "sig-ro-crate-metadata.json").write_text(json.dumps(orig))
    (ee / "samples.json").write_text(json.dumps({"samples": {"sig": {
        "role": "signal", "group": "ZH", "record": "records/sig-ro-crate-metadata.json"}}}))
    return tmp_path


def run(dav, extra=(), commit="abcdef1", defs=DEF_FILES, params=("key4hep_release=2026-04-08",
                                                            "whizard_seed=1", "ncpus=4")):
    argv = ["--url", dav.url + "/store", "--name", "sig", "--samples", "Analysis/ee/samples.json",
            "--record-out", "records-out/sig-ro-crate-metadata.json", "--spec", "reana.yaml",
            "--step", "sim-delphes", "--image", "img:1", "--run-id", "run1"]
    if commit:
        argv += ["--git-commit", commit]
    for p in params:
        argv += ["--param", p]
    for d in defs:
        argv += ["--definition-file", d]
    argv += ["--raw-base", dav.url + "/raw"] + list(extra) + ["Analysis/ee/inputs/sig/sig.edm4hep.root"]
    return stage_out.main(argv)


def record(ws):
    return json.loads((ws / "records-out" / "sig-ro-crate-metadata.json").read_text())


def test_publish_writes_record_with_provenance(ws, dav):
    dav.raw["/raw/abcdef1/Gen/ee/mumuH.sin"] = SIN
    dav.raw["/raw/abcdef1/reana.yaml"] = SPEC
    assert run(dav) == 0
    assert dav.bodies["/store/sig/run1/sig.edm4hep.root"] == b"signal bytes"
    assert "/store/sig/run1/sig-ro-crate-metadata.json" in dav.bodies
    assert json.loads(dav.bodies["/store/sig/run1/sig-ro-crate-metadata.json"]) == record(ws)
    assert all(a == "Bearer sekret" for m, p, a in dav.requests if p.startswith("/store"))
    doc = record(ws)
    assert records.locations(doc) == [records.Location(dav.url + "/store/sig/run1/", True)]
    prod = records.producer(doc)
    assert prod["commit"] == "abcdef1" and prod["spec"] == "reana.yaml"
    assert prod["repository"] == "https://github.com/dhohn/fcc-usecase"
    assert prod["parameters"]["key4hep_release"] == "2026-04-08"
    assert [f.name for f in records.files(doc)] == ["sig.edm4hep.root"]
    assert "isBasedOn" not in records.dataset(doc)
    action = [e for e in doc["@graph"] if e.get("@type") == "CreateAction"][0]
    assert action["location"] == "Analysis/ee/inputs/sig/" and "startTime" not in action
    assert records.physics(doc)["reproducible"] is True
    # the token goes to the store only, never to the raw base
    raw = [a for m, p, a in dav.requests if p.startswith("/raw")]
    assert raw and all(a is None for a in raw)


def test_based_on_lists_staged_in_samples_without_own(ws, dav):
    inp = ws / "Analysis" / "ee" / "inputs"
    (inp / "bkg.sample.json").write_text(json.dumps({"name": "bkg", "record": "fcc-tutorial:bkg"}))
    (inp / "sig.sample.json").write_text(json.dumps({"name": "sig", "record": "fcc-tutorial:sig"}))
    assert run(dav) == 0
    assert [r["@id"] for r in records.dataset(record(ws))["isBasedOn"]] == ["fcc-tutorial:bkg"]


def test_published_identifier_is_unique_per_run(ws, dav):
    assert run(dav) == 0
    ds = records.dataset(record(ws))
    assert ds["@id"] == ds["identifier"] == "fcc-tutorial:sig/run1"
    ids = [e["@id"] for e in record(ws)["@graph"]]
    assert len(ids) == len(set(ids))
    f = [e for e in record(ws)["@graph"] if e.get("@type") == "File"][0]
    assert f["@id"].endswith("/store/sig/run1/" + f["name"])


def test_existing_run_dir_refused(ws, dav):
    dav.existing.add("/store/sig/run1")
    assert run(dav) == 1
    assert not {"PUT", "MKCOL"} & set(dav.methods())
    assert not (ws / "records-out").exists()


def test_missing_token_refused(ws, dav, monkeypatch):
    monkeypatch.delenv("S4P_TOKEN")
    assert run(dav) == 1
    assert dav.requests == []


def test_davs_rewritten_to_https():
    assert records.http_url("davs://h/x/") == "https://h/x/"


def test_reproducible_false_without_commit(ws, dav):
    assert run(dav, commit=None) == 0
    phys = records.physics(record(ws))
    assert phys["reproducible"] is False
    assert "commit" in phys["reproducibleReason"]
    assert records.producer(record(ws))["commit"] == ""


def test_reproducible_false_on_mismatch_and_fetch_failure(ws, dav):
    dav.raw["/raw/abcdef1/Gen/ee/mumuH.sin"] = b"different"
    assert run(dav) == 0
    phys = records.physics(record(ws))
    assert phys["reproducible"] is False and "mumuH.sin" in phys["reproducibleReason"]
    dav.raw.clear()
    dav.existing.clear()
    dav.requests.clear()
    assert run(dav, extra=["--run-id", "run2"]) == 0
    assert records.physics(record(ws))["reproducible"] is False


def test_physics_copied_from_original_record(ws, dav):
    assert run(dav) == 0
    phys = records.physics(record(ws))
    for k in ("crossSection", "kfactor", "matchingEfficiency", "ecm", "detector", "reaction",
              "finalStatePdgIds"):
        assert phys[k] == records.physics(
            records.load_record("records/sig-ro-crate-metadata.json", ws / "Analysis/ee"))[k]
    assert "numberOfEvents" not in phys


def _content(ws, dav):
    return stage_out.definition_content(
        {"reaction": "R", "ecm": 240, "detector": "IDEA"}, ["Gen/ee/mumuH.sin"],
        {"key4hep_release": "2026-04-08", "whizard_seed": "1", "ncpus": "4"})


def test_definition_excludes_seeds_and_ncpus(ws, dav):
    assert run(dav) == 0
    doc = record(ws)
    content = json.loads(records.definition(doc)["text"])
    assert content["reaction"] == "R" and content["ecm"] == 240 and content["detector"] == "IDEA"
    assert content["files"] == {"Gen/ee/mumuH.sin": records.sha256_file(ws / "Gen/ee/mumuH.sin")}
    assert content["parameters"] == {"key4hep_release": "2026-04-08"}
    assert records.definition(doc)["identifier"] == records.definition_id("sig", content)
    assert not any(p.get("name") == "relationType" for p in doc["@graph"])


def _make_original_with(ws, content, files):
    doc = records.build_record("sig", "orig", files,
                               [records.Location("https://example.org/x/", False)],
                               {"crossSection": 0.5, "ecm": 240, "detector": "IDEA",
                                "reaction": "R"}, content)
    (ws / "Analysis/ee/records/sig-ro-crate-metadata.json").write_text(json.dumps(doc))


def test_variant_and_identical_relation(ws, dav):
    content = _content(ws, dav)
    content["files"] = {"Gen/ee/mumuH.sin": records.sha256_file(ws / "Gen/ee/mumuH.sin")}
    content["parameters"] = {"key4hep_release": "2026-04-08"}
    # same definition, different file bytes -> variant
    _make_original_with(ws, content, [records.FileEntry("sig.edm4hep.root", 5, "00")])
    assert run(dav) == 0
    ds = records.dataset(record(ws))
    rel = [p for p in record(ws)["@graph"] if p.get("name") == "relationType"]
    assert rel[0]["value"] == "IsVariantFormOf" and rel[0]["valueReference"] == {"@id": "fcc-tutorial:sig"}
    # same definition, same bytes -> identical
    sha = records.sha256_file(ws / "Analysis/ee/inputs/sig/sig.edm4hep.root")
    _make_original_with(ws, content, [records.FileEntry("sig.edm4hep.root", 12, sha)])
    dav.existing.clear()
    assert run(dav, extra=["--run-id", "run2"]) == 0
    rel = [p for p in record(ws)["@graph"] if p.get("name") == "relationType"]
    assert rel[0]["value"] == "IsIdenticalTo"


def test_reproducible_false_when_spec_differs(ws, dav):
    dav.raw["/raw/abcdef1/Gen/ee/mumuH.sin"] = SIN
    dav.raw["/raw/abcdef1/reana.yaml"] = b"version: other\n"
    assert run(dav) == 0
    phys = records.physics(record(ws))
    assert phys["reproducible"] is False and "reana.yaml" in phys["reproducibleReason"]


def test_non_hex_commit_not_used_in_url(ws, dav):
    assert run(dav, commit="../../x?y") == 0
    phys = records.physics(record(ws))
    assert phys["reproducible"] is False and "hex" in phys["reproducibleReason"]
    assert not [p for m, p, a in dav.requests if p.startswith("/raw")]


def test_run_dir_405_is_fatal_parent_405_is_fine(ws, dav):
    dav.mkcol_status["/store/sig/run1"] = 405
    assert run(dav) == 1
    assert "PUT" not in dav.methods()
    dav.mkcol_status.clear()
    dav.mkcol_status["/store/sig"] = 405
    assert run(dav, extra=["--run-id", "run2"]) == 0


def test_original_without_definition_fails_cleanly(ws, dav, capsys):
    p = ws / "Analysis/ee/records/sig-ro-crate-metadata.json"
    doc = json.loads(p.read_text())
    for e in doc["@graph"]:
        e.pop("exampleOfWork", None)
    p.write_text(json.dumps(doc))
    assert run(dav) == 1
    assert "definition" in capsys.readouterr().err
    assert "PUT" not in dav.methods()


def test_fixed_seed_recorded(ws, dav):
    assert run(dav, extra=["--fixed-seed", "Delphes RandomSeed 123 (Sim/ee/solutions/delphes_card_IDEA.tcl)"]) == 0
    props = [p for p in record(ws)["@graph"] if p.get("name") == "fixedSeed"]
    assert [p["value"] for p in props] == ["Delphes RandomSeed 123 (Sim/ee/solutions/delphes_card_IDEA.tcl)"]
    assert "unitText" not in props[0]
    assert {"@id": props[0]["@id"]} in records.dataset(record(ws))["additionalProperty"]


def test_unlisted_url_host_refused_before_any_request(ws, dav, monkeypatch, capsys):
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "other.example")
    assert run(dav) == 1
    assert dav.requests == []
    err = capsys.readouterr().err
    assert host_of(dav.url) in err and "S4P_TOKEN_HOSTS" in err


def test_hosts_unset_refused_before_any_request(ws, dav, monkeypatch):
    monkeypatch.delenv("S4P_TOKEN_HOSTS")
    assert run(dav) == 1
    assert dav.requests == []


def test_http_url_refused_in_production(ws, dav, monkeypatch):
    monkeypatch.setattr(records, "TOKEN_SCHEMES", ("https", "root"))
    assert run(dav) == 1
    assert dav.requests == []


def test_put_redirect_is_reported_not_followed(ws, dav, capsys):
    dav.put_redirect["/store/sig/run1/sig.edm4hep.root"] = (307, "https://elsewhere.example/x")
    assert run(dav) == 1
    err = capsys.readouterr().err
    assert "redirect" in err and "https://elsewhere.example/x" in err
    assert not any("elsewhere" in p for _, p, _ in dav.requests)


# --- per-step records: chained definitions, port checks, control action ---------------

RECIPE = Path(__file__).resolve().parent.parent / "recipe" / "ro-crate-metadata.json"


def make_input(ws, name, content=None, physics=None, identifier=None):
    """An input product record written under ws/in/<name>-ro-crate-metadata.json."""
    doc = records.build_record(name, "input " + name, [records.FileEntry(name + ".root", 1, "00")],
                               [records.Location("https://example.org/%s/" % name, False)],
                               physics or {"ecm": 240}, content or {"what": name},
                               identifier=identifier)
    (ws / "in").mkdir(exist_ok=True)
    path = ws / "in" / (name + "-ro-crate-metadata.json")
    path.write_text(json.dumps(doc))
    return "in/" + path.name


@pytest.fixture
def chain(ws):
    """Recipe copy, a sample.json for sig and a gen record + gen file."""
    (ws / "recipe").mkdir()
    shutil.copy(RECIPE, ws / "recipe" / "ro-crate-metadata.json")
    (ws / "Analysis/ee/inputs/sig.sample.json").write_text(json.dumps({"name": "sig"}))
    gen = records.build_record(
        "sig", "gen", [records.FileEntry("sig.gen.edm4hep.root", 5, "00")],
        [records.Location("https://example.org/gen/", False)], {"ecm": 240},
        {"level": "generator", "reaction": "R", "ecm": 240}, identifier="fcc-tutorial:gen/sig")
    (ws / "Analysis/ee/records/gen").mkdir()
    (ws / "Analysis/ee/records/gen/sig-ro-crate-metadata.json").write_text(json.dumps(gen))
    sj = ws / "Analysis/ee/samples.json"
    data = json.loads(sj.read_text())
    data["samples"]["sig"]["gen"] = "records/gen/sig-ro-crate-metadata.json"
    sj.write_text(json.dumps(data))
    (ws / "work/gen").mkdir(parents=True)
    (ws / "work/gen/sig.gen.edm4hep.root").write_bytes(b"gen bytes")
    return ws


def step_run(dav, step="reco", port="reco_sample", kind="sample", inputs=(), bundles=(),
             run_id="run1", url=True, extra=(), bundle=None, data="sig.edm4hep.root"):
    """Record a bundle out/<step>/ (one data file) as the output `port` of `step`."""
    d = Path(bundle or "out/" + step)
    d.mkdir(parents=True, exist_ok=True)
    (d / data).write_bytes(b"signal bytes")
    argv = ["--url", dav.url + "/store" if url else "", "--name", "sig", "--kind", kind,
            "--samples", "Analysis/ee/samples.json", "--bundle-out", str(d), "--spec", "reana.yaml",
            "--step", step, "--port", port, "--recipe", "recipe/ro-crate-metadata.json",
            "--image", "img:1", "--run-id", run_id, "--definition-file", "Gen/ee/mumuH.sin",
            "--param", "key4hep_release=2026-04-08"]
    for i in inputs:
        argv += ["--input-record", i]
    for i in bundles:
        argv += ["--input-bundle", str(i)]
    return stage_out.main(argv + list(extra))


def rec(path="out/reco"):
    """The record of a bundle written by step_run (relative to the workspace)."""
    return json.loads((Path(path) / "record.json").read_text())


def def_id(doc):
    return records.definition(doc)["identifier"]


def test_definition_chains_through_inputs(chain, dav):
    a, b = make_input(chain, "A"), make_input(chain, "B")
    d1, d2 = make_input(chain, "D1", {"detector": 1}), make_input(chain, "D2", {"detector": 2})
    assert step_run(dav, inputs=[a, b], run_id="r1") == 0
    first = rec()
    assert step_run(dav, inputs=[b, a], run_id="r2") == 0
    assert def_id(rec()) == def_id(first)
    content = json.loads(records.definition(first)["text"])
    assert content["step"] == "reco"
    assert content["inputs"] == sorted([def_id(json.loads((chain / x).read_text()))
                                        for x in (a, b)])
    assert sorted(i["@id"] for i in records.dataset(first)["isBasedOn"]) == \
        ["fcc-tutorial:A", "fcc-tutorial:B"]
    assert step_run(dav, inputs=[d1], run_id="r3") == 0
    id1 = def_id(rec())
    assert step_run(dav, inputs=[d2], run_id="r4") == 0
    assert def_id(rec()) != id1


def test_gen_definition_unaffected_by_detector(chain, dav):
    d1, d2 = make_input(chain, "D1", {"detector": 1}), make_input(chain, "D2", {"detector": 2})
    gen = dict(step="gen-pythia", port="gen_sample", data="sig.gen.edm4hep.root",
               extra=["--source-key", "gen"])
    ids = []
    for n, det in enumerate((d1, d2)):
        assert step_run(dav, run_id="g%d" % n, **gen) == 0
        gdoc = rec("out/gen-pythia")
        ids.append(def_id(gdoc))
        assert records.dataset(gdoc)["identifier"] == "fcc-tutorial:gen/sig/g%d" % n
        assert "isBasedOn" not in records.dataset(gdoc)
        assert step_run(dav, bundles=["out/gen-pythia"], inputs=[det], run_id="s%d" % n) == 0
        ids.append(def_id(rec()))
    assert ids[0] == ids[2] and ids[1] != ids[3]
    assert "/store/gen/sig/g0/sig.gen.edm4hep.root" in dav.bodies


def test_unknown_step_or_port_fails(chain, dav, capsys):
    assert step_run(dav, step="nope") == 1
    assert "nope" in capsys.readouterr().err
    assert step_run(dav, port="nope") == 1
    err = capsys.readouterr().err
    assert "reco" in err and "nope" in err and "reco_sample" in err
    assert not (chain / "out/reco/record.json").exists()
    assert dav.requests == []


def test_directory_kind_output_port_refused(chain, dav, capsys):
    # the generator never gives an output port the kind directory; a crate that did is refused
    path = chain / "recipe" / "ro-crate-metadata.json"
    doc = json.loads(path.read_text())
    for e in doc["@graph"]:
        if e["@id"] == "#port-stage1-stage1":
            e["additionalProperty"] = [{"@id": "#bundleKind-directory"}]
    path.write_text(json.dumps(doc))
    assert step_run(dav, step="stage1", port="stage1", kind="product", url=False) == 1
    err = capsys.readouterr().err
    assert "stage1" in err and "directory" in err


def test_record_without_upload(chain, dav, monkeypatch):
    monkeypatch.delenv("S4P_TOKEN")
    assert step_run(dav, url=False) == 0
    assert dav.requests == []
    doc = rec()
    assert records.locations(doc) == []
    assert records.dataset(doc)["identifier"] == "fcc-tutorial:sig/run1"
    assert [e["@id"] for e in doc["@graph"] if e.get("@type") == "File"] == ["#sig.edm4hep.root"]


def test_control_action_links_step(chain, dav):
    assert step_run(dav, extra=["--git-commit", "abcdef1"]) == 0
    doc = rec()
    ents = {e["@id"]: e for e in doc["@graph"]}
    ctl = [e for e in doc["@graph"] if e.get("@type") == "ControlAction"][0]
    assert ctl["instrument"]["@id"].endswith("/abcdef1/recipe/ro-crate-metadata.json#step-reco")
    create = [e for e in doc["@graph"] if e.get("@type") == "CreateAction"][0]
    assert ctl["object"] == {"@id": create["@id"]}
    assert ents[ctl["instrument"]["@id"]]["@type"] == "HowToStep"


def test_sample_json_and_product_kind(chain, dav):
    assert step_run(dav) == 0
    meta = json.loads((chain / "out/reco/sample.json").read_text())
    doc = rec()
    assert meta == {"name": "sig", "role": "signal", "group": "ZH", "crossSection": 0.5,
                    "record": "fcc-tutorial:sig/run1", "definition": def_id(doc)}
    inp = make_input(chain, "R")
    assert step_run(dav, step="stage1", port="stage1", kind="product", inputs=[inp],
                    run_id="r", url=False, data="n.root", bundle="out/stage1") == 0
    pdoc = rec("out/stage1")
    assert records.dataset(pdoc)["identifier"] == "fcc-tutorial:sig/r"
    assert set(records.physics(pdoc)) <= {"reproducible", "reproducibleReason"}
    assert json.loads(records.definition(pdoc)["text"])["step"] == "stage1"


def test_detector_input_names_the_detector(chain, dav):
    idea = make_input(chain, "IDEA", {"detector": "IDEA"}, identifier="fcc-tutorial:detector/IDEA")
    xyz = make_input(chain, "XYZ", {"detector": "XYZ"}, identifier="fcc-tutorial:detector/XYZ")
    assert step_run(dav, inputs=[idea], run_id="r1") == 0
    first = rec()
    assert records.physics(first)["detector"] == "IDEA"
    assert step_run(dav, inputs=[xyz], run_id="r2") == 0
    doc = rec()
    assert records.physics(doc)["detector"] == "XYZ"
    assert json.loads(records.definition(doc)["text"])["detector"] == "XYZ"
    assert def_id(doc) != def_id(first)


def _sample_source(chain, physics):
    """Rewrite the committed source record of sample sig with extra physics."""
    sj = json.loads((chain / "Analysis/ee/samples.json").read_text())
    path = chain / "Analysis/ee" / sj["samples"]["sig"]["record"]
    doc = json.loads(path.read_text())
    ent = records.dataset(doc)
    props = ent.setdefault("additionalProperty", [])
    for k, v in physics.items():
        props.append({"@type": "PropertyValue", "name": k, "value": v})
    path.write_text(json.dumps(doc))


def test_unverified_marker_carried_to_run_record(chain, dav):
    _sample_source(chain, {"basedOnVerified": False, "basedOnNote": "assumed, not verified"})
    assert step_run(dav) == 0
    phys = records.physics(rec())
    assert phys["basedOnVerified"] is False
    assert phys["basedOnNote"] == "assumed, not verified"


def test_no_unverified_marker_without_one_on_source(chain, dav):
    assert step_run(dav) == 0
    phys = records.physics(rec())
    assert "basedOnVerified" not in phys and "basedOnNote" not in phys


# --- bundles ---------------------------------------------------------------------------

def make_bundle(ws, name, files=None, content=None):
    """A bundle directory ws/b/<name>/ with data files and a matching record.json."""
    d = ws / "b" / name
    d.mkdir(parents=True)
    files = files or {name + ".root": b"data " + name.encode()}
    for f, data in files.items():
        (d / f).write_bytes(data)
    doc = records.build_record(
        name, "bundle " + name,
        [records.FileEntry(f, len(b), hashlib.sha256(b).hexdigest()) for f, b in files.items()],
        [], {"ecm": 240}, content or {"what": name})
    (d / "record.json").write_text(json.dumps(doc))
    return d


def test_input_bundle_missing_record_fails(chain, dav, capsys):
    d = chain / "b" / "nobundle"
    d.mkdir(parents=True)
    (d / "x.root").write_bytes(b"x")
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    assert str(d) in capsys.readouterr().err
    assert not (chain / "records-out" / "sig-ro-crate-metadata.json").exists()
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


@pytest.mark.parametrize("damage", ["modify", "delete"])
def test_input_bundle_file_mismatch_fails(chain, dav, capsys, damage):
    d = make_bundle(chain, "A")
    if damage == "modify":
        (d / "A.root").write_bytes(b"tampered")
    else:
        (d / "A.root").unlink()
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and "A.root" in err
    assert not (chain / "records-out" / "sig-ro-crate-metadata.json").exists()
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


def test_bundle_out_writes_record_inside(chain, dav):
    d = chain / "outb"
    d.mkdir()
    (d / "a.root").write_bytes(b"a")
    (d / "b.root").write_bytes(b"b")
    (d / "sample.json").write_text("{}")
    (d / "record.json").write_text("stale")
    argv = ["--url", "", "--kind", "product", "--name", "prod", "--bundle-out", str(d),
            "--spec", "reana.yaml", "--step", "stage1", "--image", "img:1", "--run-id", "r"]
    assert stage_out.main(argv) == 0
    doc = json.loads((d / "record.json").read_text())
    assert sorted(f.name for f in records.files(doc)) == ["a.root", "b.root"]
    assert (d / "sample.json").read_text() == "{}"


def test_bundle_out_sample_writes_sample_json(chain, dav):
    d = chain / "outs"
    d.mkdir()
    (d / "sig.edm4hep.root").write_bytes(b"s")
    argv = ["--url", "", "--name", "sig", "--samples", "Analysis/ee/samples.json",
            "--bundle-out", str(d), "--spec", "reana.yaml", "--step", "sim-delphes",
            "--image", "img:1", "--run-id", "r"]
    assert stage_out.main(argv) == 0
    doc = json.loads((d / "record.json").read_text())
    meta = json.loads((d / "sample.json").read_text())
    assert meta["record"] == records.dataset(doc)["identifier"]
    assert [f.name for f in records.files(doc)] == ["sig.edm4hep.root"]


def test_input_bundle_chains_definition(chain, dav):
    a1 = make_bundle(chain, "A", content={"x": 1})
    assert step_run(dav, extra=["--input-bundle", str(a1)], run_id="r1") == 0
    first = rec()
    assert [i["@id"] for i in records.dataset(first)["isBasedOn"]] == ["fcc-tutorial:A"]
    a2 = make_bundle(chain, "A2", content={"x": 2})
    assert step_run(dav, extra=["--input-bundle", str(a2)], run_id="r2") == 0
    assert def_id(rec()) != def_id(first)
    assert step_run(dav, extra=["--input-bundle", str(a1)], run_id="r3") == 0
    assert def_id(rec()) == def_id(first)


# --- bundle outputs checked against the port kinds of a tagged recipe crate -----------

DESIGN = Path(__file__).resolve().parent / "fixtures" / "recipe-design.json"


def bundle_run(ws, step, port, bundle, kind, name="sig"):
    (ws / "recipe").mkdir(exist_ok=True)
    shutil.copy(DESIGN, ws / "recipe" / "ro-crate-metadata.json")
    argv = ["--url", "", "--name", name, "--kind", kind, "--bundle-out", str(bundle),
            "--spec", "reana.yaml", "--step", step, "--port", port,
            "--recipe", "recipe/ro-crate-metadata.json", "--image", "img:1", "--run-id", "r"]
    if kind == "sample":
        argv += ["--samples", "Analysis/ee/samples.json"]
    return stage_out.main(argv)


def test_bundle_port_mismatch_fails(chain, capsys):
    d = chain / "empty"
    d.mkdir()
    assert bundle_run(chain, "stage1", "stage1", d, "product") == 1
    err = capsys.readouterr().err
    assert "stage1" in err and "data file" in err
    assert not (d / "record.json").exists()


def test_sample_bundle_requires_sample_json(chain, capsys):
    d = chain / "outs"
    d.mkdir()
    (d / "sig.edm4hep.root").write_bytes(b"s")
    # a sample bundle gets its sample.json from stage_out (--kind sample); recorded as
    # another kind it would have none, and the port check refuses
    assert bundle_run(chain, "reco", "reco_sample", d, "product") == 1
    err = capsys.readouterr().err
    assert "reco" in err and "reco_sample" in err and "sample.json" in err
    assert not (d / "record.json").exists()
    assert bundle_run(chain, "reco", "reco_sample", d, "sample") == 0
    assert (d / "sample.json").is_file()


def test_product_bundle_ok(chain):
    d = chain / "outp"
    d.mkdir()
    (d / "a.root").write_bytes(b"a")
    assert bundle_run(chain, "stage1", "stage1", d, "product") == 0
    assert (d / "record.json").is_file()


def test_unrecorded_kinds_refused(chain, capsys):
    d = chain / "outr"
    d.mkdir()
    (d / "a.root").write_bytes(b"a")
    assert bundle_run(chain, "stage-in-detector", "record", d, "product") == 1
    err = capsys.readouterr().err
    assert "stage-in-detector" in err and "record" in err
    assert bundle_run(chain, "stage-in-detector", "card", d, "product") == 1


def test_sample_port_with_sample_json_ok(chain):
    d = chain / "outs2"
    d.mkdir()
    (d / "sig.edm4hep.root").write_bytes(b"s")
    # sample.json is written by stage_out itself, so the check needs it only if kind
    # is not sample; here the pre-existing file is not required to be valid
    (d / "sample.json").write_text("{}")
    assert bundle_run(chain, "reco", "reco_sample", d, "sample") == 0


# --- review fixes: strict bundles, marker propagation, sample.json first ---------------

def test_input_bundle_with_unlisted_file_fails(chain, dav, capsys):
    d = make_bundle(chain, "A")
    (d / "extra.root").write_bytes(b"not in the record")
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and "extra.root" in err
    assert not (chain / "out/reco/record.json").exists()
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


def test_input_bundle_with_empty_subdirectory_fails(chain, dav, capsys):
    d = make_bundle(chain, "A")
    (d / "sub").mkdir()
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and "sub" in err


def test_input_bundle_ignores_its_own_record_and_sample_json(chain, dav):
    d = make_bundle(chain, "A")
    (d / "sample.json").write_text("{}")
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 0


@pytest.mark.parametrize("reserved", ["record.json", "sample.json"])
def test_input_bundle_record_listing_reserved_name_fails(chain, dav, capsys, reserved):
    d = make_bundle(chain, "A", files={reserved: b"x", "a.root": b"a"})
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and reserved in err


def test_output_bundle_with_empty_subdirectory_refused(chain, dav, capsys):
    d = chain / "out" / "reco"
    (d / "sub").mkdir(parents=True)
    assert step_run(dav) == 1
    err = capsys.readouterr().err
    assert "out/reco" in err and "sub" in err
    assert not (d / "record.json").exists()


def test_product_file_named_record_json_refused(chain, dav, capsys):
    (chain / "f").mkdir()
    (chain / "f" / "record.json").write_bytes(b"x")
    argv = ["--url", "", "--kind", "product", "--name", "p", "--spec", "reana.yaml",
            "--step", "stage1", "--image", "img:1", "--run-id", "r",
            "--record-out", "ro.json", "f/record.json"]
    assert stage_out.main(argv) == 1
    assert "record.json" in capsys.readouterr().err


def test_unverified_marker_reaches_stage1_like_product_via_bundle(chain, dav):
    # a ZZ-like reco bundle carries the marker; a product built from it (and a product
    # built from that product) carry it too
    _sample_source(chain, {"basedOnVerified": False, "basedOnNote": "assumed, not verified"})
    assert step_run(dav, run_id="r0", url=False) == 0
    reco = chain / "out/reco"
    assert step_run(dav, step="stage1", port="stage1", kind="product", bundles=[reco],
                    run_id="r1", url=False, data="n.root", bundle="out/stage1") == 0
    phys = records.physics(rec("out/stage1"))
    assert phys["basedOnVerified"] is False and phys["basedOnNote"] == "assumed, not verified"
    assert step_run(dav, step="stage2", port="stage2", kind="product",
                    bundles=[chain / "out/stage1"], run_id="r2", url=False, data="h.root",
                    bundle="out/stage2") == 0
    assert records.physics(rec("out/stage2"))["basedOnVerified"] is False


def test_no_marker_on_product_without_marked_inputs(chain, dav):
    assert step_run(dav, run_id="r0", url=False) == 0
    assert step_run(dav, step="stage1", port="stage1", kind="product",
                    bundles=[chain / "out/reco"], run_id="r1", url=False, data="n.root",
                    bundle="out/stage1") == 0
    assert "basedOnVerified" not in records.physics(rec("out/stage1"))


def test_malformed_sample_entry_writes_nothing(chain, dav, capsys):
    sj = chain / "Analysis/ee/samples.json"
    data = json.loads(sj.read_text())
    del data["samples"]["sig"]["group"]
    sj.write_text(json.dumps(data))
    assert step_run(dav) == 1
    err = capsys.readouterr().err
    assert "sig" in err and "group" in err
    assert not (chain / "out/reco/record.json").exists()
    assert not (chain / "out/reco/sample.json").exists()
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


def test_sample_json_written_before_record_json(chain, dav, monkeypatch):
    order = []
    real = Path.write_bytes

    def spy(self, data):
        order.append(self.name)
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", spy)
    real_replace = stage_out.os.replace

    def spy_replace(a, b):
        order.append(Path(b).name)
        return real_replace(a, b)

    monkeypatch.setattr(stage_out.os, "replace", spy_replace)
    assert step_run(dav, url=False) == 0
    assert order.index("sample.json") < order.index("record.json")


# --- nested files in bundles ------------------------------------------------------------

def test_bundle_out_records_nested_files(chain, dav):
    d = chain / "plots"
    (d / "sel0").mkdir(parents=True)
    (d / "a.pdf").write_bytes(b"a")
    (d / "sel0" / "b.pdf").write_bytes(b"b")
    (d / "sel0" / "record.json").write_bytes(b"nested name is fine")
    argv = ["--url", dav.url + "/store", "--kind", "product", "--name", "plots",
            "--bundle-out", str(d), "--spec", "reana.yaml", "--step", "plots",
            "--image", "img:1", "--run-id", "r"]
    assert stage_out.main(argv) == 0
    doc = json.loads((d / "record.json").read_text())
    assert [f.name for f in records.files(doc)] == ["a.pdf", "sel0/b.pdf", "sel0/record.json"]
    assert any(m == "PUT" and p.endswith("/r/sel0/b.pdf") for m, p, _ in dav.requests)
    assert any(m == "MKCOL" and p.endswith("/r/sel0") for m, p, _ in dav.requests)


def test_input_bundle_nested_files_checked(chain, dav):
    d = chain / "b" / "N"
    (d / "sub").mkdir(parents=True)
    (d / "a.root").write_bytes(b"a")
    (d / "sub" / "b.root").write_bytes(b"b")
    doc = records.build_record(
        "N", "n", [records.FileEntry("a.root", 1, hashlib.sha256(b"a").hexdigest()),
                   records.FileEntry("sub/b.root", 1, hashlib.sha256(b"b").hexdigest())],
        [], {"ecm": 240}, {"what": "N"})
    (d / "record.json").write_text(json.dumps(doc))
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 0


def test_input_bundle_nested_extra_file_fails(chain, dav, capsys):
    d = chain / "b" / "N"
    (d / "sub").mkdir(parents=True)
    (d / "a.root").write_bytes(b"a")
    doc = records.build_record(
        "N", "n", [records.FileEntry("a.root", 1, hashlib.sha256(b"a").hexdigest())],
        [], {"ecm": 240}, {"what": "N"})
    (d / "record.json").write_text(json.dumps(doc))
    (d / "sub" / "extra.pdf").write_bytes(b"x")
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and "sub/extra.pdf" in err
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


@pytest.mark.parametrize("bad", ["../x", "a/../../x", "/abs", "a//b", "a\\b"])
def test_nested_name_escape_refused(chain, dav, capsys, bad):
    d = chain / "b" / "N"
    d.mkdir(parents=True)
    (d / "a.root").write_bytes(b"a")
    doc = records.build_record(
        "N", "n", [records.FileEntry(bad, 1, hashlib.sha256(b"a").hexdigest())],
        [], {"ecm": 240}, {"what": "N"})
    (d / "record.json").write_text(json.dumps(doc))
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    assert "unsafe" in capsys.readouterr().err
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


def test_input_bundle_symlinked_directory_refused(chain, dav, capsys):
    d = make_bundle(chain, "A")
    (chain / "elsewhere").mkdir()
    (chain / "elsewhere" / "x.pdf").write_bytes(b"x")
    (d / "link").symlink_to(chain / "elsewhere", target_is_directory=True)
    assert step_run(dav, extra=["--input-bundle", str(d)]) == 1
    err = capsys.readouterr().err
    assert str(d) in err and "link" in err and "symlink" in err
    assert not any(m in ("PUT", "MKCOL") for m in dav.methods())


def test_output_bundle_symlinked_directory_refused(chain, dav, capsys):
    d = chain / "out" / "reco"
    d.mkdir(parents=True)
    (chain / "elsewhere").mkdir()
    (chain / "elsewhere" / "x.pdf").write_bytes(b"x")
    (d / "link").symlink_to(chain / "elsewhere", target_is_directory=True)
    assert step_run(dav) == 1
    err = capsys.readouterr().err
    assert "out/reco" in err and "link" in err and "symlink" in err
    assert not (d / "record.json").exists()


def _detector(chain, name):
    return make_input(chain, name, {"level": "detector", "files": {name: "x"}}, {"detector": name},
                      identifier="fcc-tutorial:detector/" + name)


def _det_def(chain, ref):
    return def_id(json.loads((chain / ref).read_text()))


def test_detector_identity_reaches_every_product_downstream(chain, dav):
    det = _detector(chain, "XYZ")
    assert step_run(dav, inputs=[det], run_id="r0", url=False) == 0
    phys = records.physics(rec("out/reco"))
    assert phys["detector"] == "XYZ" and phys["detectorDefinition"] == _det_def(chain, det)
    # a tracking-like product (reco bundle only) and a stage2-like one (via stage1) carry both
    assert step_run(dav, step="tracking-perf", port="tracking", kind="product",
                    bundles=[chain / "out/reco"], run_id="r1", url=False, data="t.root",
                    bundle="out/tracking") == 0
    assert step_run(dav, step="stage1", port="stage1", kind="product",
                    bundles=[chain / "out/reco"], run_id="r2", url=False, data="n.root",
                    bundle="out/stage1") == 0
    assert step_run(dav, step="stage2", port="stage2", kind="product",
                    bundles=[chain / "out/stage1"], run_id="r3", url=False, data="h.root",
                    bundle="out/stage2") == 0
    for out in ("out/tracking", "out/stage1", "out/stage2"):
        p = records.physics(rec(out))
        assert p["detector"] == "XYZ" and p["detectorDefinition"] == phys["detectorDefinition"], out


def test_no_detector_fields_without_a_detector_input(chain, dav):
    assert step_run(dav, run_id="r0", url=False) == 0
    assert "detectorDefinition" not in records.physics(rec("out/reco"))


def test_two_detectors_in_one_record_fail(chain, dav, capsys):
    a, b = _detector(chain, "A"), _detector(chain, "B")
    assert step_run(dav, inputs=[a], run_id="r0", url=False, bundle="out/recoA") == 0
    assert step_run(dav, inputs=[b], run_id="r1", url=False, bundle="out/recoB") == 0
    capsys.readouterr()
    assert step_run(dav, step="stage2", port="stage2", kind="product",
                    bundles=[chain / "out/recoA", chain / "out/recoB"], run_id="r2", url=False,
                    data="h.root", bundle="out/stage2") == 1
    assert "mix detectors" in capsys.readouterr().err
    assert not (chain / "out/stage2/record.json").exists()
    # the same two directly as input records at reco
    assert step_run(dav, inputs=[a, b], run_id="r3", url=False, bundle="out/recoAB") == 1


def test_mixed_detectors_only_for_a_product(chain, dav, capsys):
    a, b = _detector(chain, "A"), _detector(chain, "B")
    capsys.readouterr()
    # a sample record would copy one misleading detector name: refused
    assert step_run(dav, inputs=[a, b], run_id="r0", url=False, bundle="out/recoAB",
                    extra=["--mixed-detectors"]) == 1
    err = capsys.readouterr().err
    assert "--mixed-detectors" in err and "--kind product" in err
    assert not (chain / "out/recoAB/record.json").exists()
    # a product may mix them; it then records no detector identity, and --physics adds a value
    assert step_run(dav, inputs=[a], run_id="r1", url=False, bundle="out/recoA") == 0
    assert step_run(dav, inputs=[b], run_id="r2", url=False, bundle="out/recoB") == 0
    assert step_run(dav, step="stage2", port="stage2", kind="product",
                    bundles=[chain / "out/recoA", chain / "out/recoB"], run_id="r3", url=False,
                    data="h.root", bundle="out/stage2",
                    extra=["--mixed-detectors", "--physics", 'detectors=[{"name": "A"}]']) == 0
    p = records.physics(rec("out/stage2"))
    assert "detectorDefinition" not in p and "detector" not in p
    assert p["detectors"] == [{"name": "A"}]
    # the default refusal of mixed detectors is unchanged
    assert step_run(dav, step="stage2", port="stage2", kind="product",
                    bundles=[chain / "out/recoA", chain / "out/recoB"], run_id="r4", url=False,
                    data="h.root", bundle="out/stage2b") == 1
    assert "mix detectors" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ['detector="X"', "basedOnVerified=true", "reproducibleReason=\"x\""])
def test_physics_flag_is_whitelisted(chain, dav, capsys, flag):
    a = _detector(chain, "A")
    assert step_run(dav, inputs=[a], run_id="r1", url=False, bundle="out/recoA") == 0
    capsys.readouterr()
    code = step_run(dav, step="stage2", port="stage2", kind="product", bundles=[chain / "out/recoA"],
                    run_id="r2", url=False, data="h.root", bundle="out/stage2", extra=["--physics", flag])
    err = capsys.readouterr().err
    assert code == 1 and "--physics" in err and "detectors" in err
    assert not (chain / "out/stage2/record.json").exists()
