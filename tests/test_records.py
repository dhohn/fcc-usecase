import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import records
from conftest import host_of


def test_roundtrip(tmp_path):
    doc = records.build_record(
        "s", "desc", [records.FileEntry("s.edm4hep.root", 3, "ab" * 32)],
        [records.Location("https://h/s/", False), records.Location("davs://p/s/", True)],
        {"crossSection": 0.25792, "ecm": 240}, {"reaction": "E+ E- --> W+ W-"})
    (tmp_path / "r.json").write_text(json.dumps(doc))
    loaded = records.load_record("r.json", tmp_path)
    assert records.dataset(loaded)["identifier"] == "fcc-tutorial:s"
    assert records.physics(loaded) == {"crossSection": 0.25792, "ecm": 240}
    assert records.files(loaded) == [records.FileEntry("s.edm4hep.root", 3, "ab" * 32)]
    assert records.locations(loaded) == [records.Location("https://h/s/", False),
                                         records.Location("davs://p/s/", True)]
    assert records.producer(loaded) is None


def test_units():
    doc = records.build_record(
        "s", "d", [], [], {"crossSection": 1.0, "ecm": 240, "numberOfEvents": 10}, {})
    props = {p["name"]: p for p in records._resolve(doc, records.dataset(doc)["additionalProperty"])}
    assert props["crossSection"]["unitText"] == "pb" and "unitCode" not in props["crossSection"]
    assert props["ecm"]["unitCode"] == "http://qudt.org/vocab/unit/GigaEV"
    assert "unitText" not in props["numberOfEvents"]


def test_definition_id_is_content_derived():
    a = records.definition_id("s", {"ecm": 240, "reaction": "x"})
    assert a == records.definition_id("s", {"reaction": "x", "ecm": 240})
    assert a != records.definition_id("s", {"ecm": 250, "reaction": "x"})
    assert re.fullmatch(r"fcc-tutorial:def/s-[0-9a-f]{12}", a)


def test_example_of_work_and_relation():
    doc = records.build_record("s", "d", [], [], {}, {"ecm": 240},
                               relation=("IsVariantFormOf", "fcc-tutorial:old"))
    assert records.definition(doc)["identifier"] == records.definition_id("s", {"ecm": 240})
    rel = [{k: v for k, v in p.items() if k != "@id"}
           for p in records._resolve(doc, records.dataset(doc)["additionalProperty"])
           if p["name"] == "relationType"]
    assert rel == [{"@type": "PropertyValue", "name": "relationType",
                    "value": "IsVariantFormOf", "valueReference": {"@id": "fcc-tutorial:old"}}]
    assert records.relation(doc) == ("IsVariantFormOf", "fcc-tutorial:old")
    assert records.physics(doc) == {}


def test_root_id_is_the_identifier():
    doc = records.build_record("s", "d", [], [], {}, {"ecm": 240})
    assert records.dataset(doc)["@id"] == "fcc-tutorial:s"
    assert doc["@graph"][0]["about"] == {"@id": "fcc-tutorial:s"}
    doc = records.build_record("s", "d", [], [], {}, {"ecm": 240}, identifier="fcc-tutorial:s/run1")
    ds = records.dataset(doc)
    assert ds["@id"] == ds["identifier"] == "fcc-tutorial:s/run1"
    ids = [e["@id"] for e in doc["@graph"]]
    assert len(ids) == len(set(ids))


def test_file_id_is_absolute_url_from_first_location():
    f = records.FileEntry("a b.root", 3, "ab" * 32)
    doc = records.build_record("s", "d", [f], [records.Location("https://h/s", False),
                                               records.Location("davs://p/s/", True)], {}, {})
    ids = [e["@id"] for e in doc["@graph"] if e.get("@type") == "File"]
    assert ids == ["https://h/s/a%20b.root"]
    assert records.files(doc) == [f]
    doc = records.build_record("s", "d", [f], [], {}, {})
    assert [e["@id"] for e in doc["@graph"] if e.get("@type") == "File"] == ["#a b.root"]


def test_based_on_accessor():
    doc = records.build_record("s", "d", [], [], {}, {}, based_on=["fcc-tutorial:in"])
    assert records.based_on(doc) == ["fcc-tutorial:in"]
    assert records.relation(doc) is None


def test_producer_and_extra_physics():
    action = {"repository": "https://github.com/x/y", "commit": "c" * 40,
              "spec": "reana.yaml", "step": "sim-delphes", "output_path": "Analysis/ee/inputs/s/",
              "image": "img:1", "parameters": {"whizard_seed": 4711, "name": "s"},
              "start_time": "2026-01-01T00:00:00Z", "end_time": "2026-01-01T01:00:00Z"}
    doc = records.build_record(
        "s", "d", [], [], {"reproducible": False, "reproducibleReason": "no commit"}, {},
        create_action=action, based_on=["fcc-tutorial:in"], keywords=["k"])
    assert records.producer(doc) == {
        "repository": "https://github.com/x/y", "commit": "c" * 40, "spec": "reana.yaml", "step": "sim-delphes",
        "parameters": {"whizard_seed": 4711, "name": "s"}}
    assert records.physics(doc) == {"reproducible": False, "reproducibleReason": "no commit"}
    assert records.dataset(doc)["isBasedOn"][0]["@id"] == "fcc-tutorial:in"


def test_sha256_file(tmp_path):
    p = tmp_path / "f"
    p.write_bytes(b"abc")
    assert records.sha256_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_rocrate_reads_record_with_based_on(tmp_path):
    from rocrate.rocrate import ROCrate
    doc = records.build_record("s", "d", [], [], {}, {"a": 1}, based_on=["fcc-tutorial:gen/s"])
    (tmp_path / "ro-crate-metadata.json").write_text(json.dumps(doc))
    crate = ROCrate(tmp_path)
    assert crate.root_dataset["isBasedOn"][0].id == "fcc-tutorial:gen/s"


def test_rocrate_reads_it(tmp_path):
    from rocrate.rocrate import ROCrate
    doc = records.build_record(
        "s", "d", [records.FileEntry("s.root", 3, "ab" * 32)],
        [records.Location("https://h/s/", False)], {"ecm": 240}, {"ecm": 240},
        create_action={"repository": "r", "commit": "c", "spec": "reana.yaml", "step": "x",
                       "output_path": "o/", "image": "i", "parameters": {"a": 1},
                       "start_time": "t", "end_time": "t"})
    (tmp_path / "ro-crate-metadata.json").write_text(json.dumps(doc))
    crate = ROCrate(tmp_path)
    assert crate.root_dataset["identifier"] == "fcc-tutorial:s"


class RecServer:
    """Serves a record at /rec.json; 401 unless the bearer token is right."""

    def __init__(self, doc, status=401):
        self.gets = []
        self.status = status
        body = json.dumps(doc).encode()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                auth = self.headers.get("Authorization")
                outer.gets.append((self.path, auth))
                if self.path != "/rec.json":
                    code, data = 404, b""
                elif auth != "Bearer sekret":
                    code, data = outer.status, b""
                else:
                    code, data = 200, body
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def recserver(monkeypatch, http_tokens):
    monkeypatch.delenv("S4P_TOKEN", raising=False)
    monkeypatch.delenv("S4P_TOKEN_HOSTS", raising=False)
    monkeypatch.setattr(records.time, "sleep", lambda s: pytest.fail("4xx must not be retried"))
    doc = records.build_record("s", "d", [], [], {"crossSection": 1.0}, {"r": 1})
    srv = RecServer(doc)
    srv.doc = doc
    yield srv
    srv.httpd.shutdown()
    srv.httpd.server_close()


def test_load_record_anonymous_first_then_token_after_401(recserver, monkeypatch, tmp_path):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", host_of(recserver.url))
    assert records.load_record(recserver.url + "/rec.json", tmp_path) == recserver.doc
    assert recserver.gets == [("/rec.json", None), ("/rec.json", "Bearer sekret")]


def test_load_record_403_also_triggers_token(recserver, monkeypatch, tmp_path):
    recserver.status = 403
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", host_of(recserver.url))
    assert records.load_record(recserver.url + "/rec.json", tmp_path) == recserver.doc


def test_load_record_token_not_sent_to_unlisted_host(recserver, monkeypatch, tmp_path):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "other.example")
    with pytest.raises(ValueError, match="S4P_TOKEN_HOSTS"):
        records.load_record(recserver.url + "/rec.json", tmp_path)
    assert recserver.gets == [("/rec.json", None)]


def test_load_record_401_without_token_says_so(recserver, tmp_path):
    with pytest.raises(ValueError, match="S4P_TOKEN"):
        records.load_record(recserver.url + "/rec.json", tmp_path)
    assert len(recserver.gets) == 1


def test_load_record_404_not_retried(recserver, tmp_path):
    import urllib.error
    with pytest.raises(urllib.error.HTTPError):
        records.load_record(recserver.url + "/nope.json", tmp_path)
    assert len(recserver.gets) == 1


def test_load_record_davs_is_fetched_as_https(monkeypatch, tmp_path):
    seen = []

    def fake_get(url, token=None):
        seen.append(url)
        return b'{"@graph": []}'

    monkeypatch.setattr(records, "_get", fake_get)
    assert records.load_record("davs://h.example/p/rec.json", tmp_path) == {"@graph": []}
    assert seen == ["https://h.example/p/rec.json"]


def test_load_record_http_ref_rejected(tmp_path):
    with pytest.raises(ValueError, match="https"):
        records.load_record("http://h.example/rec.json", tmp_path)


def test_http_url():
    assert records.http_url("davs://h/x") == "https://h/x"
    assert records.http_url("https://h/x") == "https://h/x"


def _doc_with(loc):
    return records.build_record("d", "d", [], [records.Location(loc, True)], {}, {})


def test_absolute_locations_unchanged(tmp_path):
    doc = _doc_with("https://h/x/")
    assert records.absolute_locations(doc, "d.json", tmp_path) == [
        records.Location("https://h/x/", True)]


def test_absolute_locations_relative_to_path(tmp_path):
    doc = _doc_with("./")
    (loc,) = records.absolute_locations(doc, "det/d.json", tmp_path)
    assert loc == records.Location(str(tmp_path / "det") + "/", True)


def test_absolute_locations_relative_to_url():
    doc = _doc_with("files/")
    (loc,) = records.absolute_locations(doc, "https://h/det/d.json", "unused")
    assert loc == records.Location("https://h/det/files/", True)


def test_absolute_locations_escape_refused(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        records.absolute_locations(_doc_with("../"), "https://h/det/d.json", tmp_path)
    with pytest.raises(ValueError, match="outside"):
        records.absolute_locations(_doc_with("../"), "det/d.json", tmp_path)
