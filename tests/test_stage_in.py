import hashlib
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import records
import stage_in
from conftest import host_of

CONTENT = b"edm4hep bytes"
SHA = hashlib.sha256(CONTENT).hexdigest()
DEF = {"reaction": "E+ E- --> W+ W-", "ecm": 240}


class Server:
    def __init__(self):
        self.gets = []      # (path, Authorization header)
        self.files = {}     # path -> bytes
        self.redirects = {}  # path -> Location
        self.token_paths = {}  # path prefix -> required token
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                auth = self.headers.get("Authorization")
                outer.gets.append((self.path, auth))
                for prefix, tok in outer.token_paths.items():
                    if self.path.startswith(prefix) and auth != "Bearer " + tok:
                        self.send_response(401)
                        self.end_headers()
                        return
                if self.path in outer.redirects:
                    self.send_response(302)
                    self.send_header("Location", outer.redirects[self.path])
                    self.end_headers()
                    return
                body = outer.files.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


@pytest.fixture(autouse=True)
def no_token(monkeypatch, http_tokens):
    monkeypatch.delenv("S4P_TOKEN", raising=False)
    monkeypatch.delenv("S4P_TOKEN_HOSTS", raising=False)
    monkeypatch.delenv("KEY4HEP_RELEASE", raising=False)


def setup_sample(tmp_path, locs, files=None, create_action=None):
    files = files or [records.FileEntry("s.edm4hep.root", len(CONTENT), SHA)]
    doc = records.build_record("s", "d", files, locs,
                               {"crossSection": 0.25792, "ecm": 240}, DEF,
                               create_action=create_action)
    (tmp_path / "s-ro-crate-metadata.json").write_text(json.dumps(doc))
    (tmp_path / "samples.json").write_text(json.dumps({"samples": {"s": {
        "role": "background", "group": "WW", "record": "s-ro-crate-metadata.json"}}}))
    return tmp_path / "samples.json", tmp_path / "inputs"


def test_public_location_staged(tmp_path, server):
    server.files["/pub/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "s.edm4hep.root").read_bytes() == CONTENT
    assert json.loads((dest / "s.sample.json").read_text()) == {
        "name": "s", "role": "background", "group": "WW", "crossSection": 0.25792,
        "record": "fcc-tutorial:s", "definition": records.definition_id("s", DEF)}


def allow(monkeypatch, *urls):
    monkeypatch.setenv("S4P_TOKEN_HOSTS", ",".join(host_of(u) for u in urls))


def test_token_not_sent_to_public_location(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    allow(monkeypatch, server.url)
    server.files["/pub/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    stage_in.stage_sample(sj, dest, "s")
    assert server.gets and all(auth is None for _, auth in server.gets)


def test_token_location_used_when_public_fails(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    allow(monkeypatch, server.url)
    server.files["/priv/s.edm4hep.root"] = CONTENT
    server.token_paths["/priv/"] = "sekret"
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False),
                                       records.Location(server.url + "/priv/", True)])
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "s.edm4hep.root").read_bytes() == CONTENT
    assert ("/pub/s.edm4hep.root", None) in server.gets
    assert ("/priv/s.edm4hep.root", "Bearer sekret") in server.gets


def test_token_location_skipped_without_token(tmp_path, server):
    server.files["/priv/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
    with pytest.raises(stage_in.StageInError, match="fcc-tutorial:s"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_checksum_mismatch_leaves_no_file(tmp_path, server):
    server.files["/pub/s.edm4hep.root"] = b"wrong bytes!!"
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    with pytest.raises(stage_in.StageInError):
        stage_in.stage_sample(sj, dest, "s")
    assert list((dest / "s").glob("*")) == []


def test_existing_matching_file_not_downloaded(tmp_path, server):
    server.files["/pub/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    (dest / "s").mkdir(parents=True)
    (dest / "s" / "s.edm4hep.root").write_bytes(CONTENT)
    stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_existing_corrupt_file_replaced(tmp_path, server):
    server.files["/pub/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    (dest / "s").mkdir(parents=True)
    (dest / "s" / "s.edm4hep.root").write_bytes(b"x")
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "s.edm4hep.root").read_bytes() == CONTENT


def test_multiple_files_and_odd_names(tmp_path, server):
    a, b = b"aaa", b"bbbbb"
    server.files["/pub/a.root"] = a
    server.files["/pub/b.root"] = b
    fl = [records.FileEntry("a.root", 3, hashlib.sha256(a).hexdigest()),
          records.FileEntry("b.root", 5, hashlib.sha256(b).hexdigest())]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "a.root").read_bytes() == a
    assert (dest / "s" / "b.root").read_bytes() == b


def test_metadata_only_fetches_nothing(tmp_path, server):
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    stage_in.stage_sample(sj, dest, "s", metadata_only=True)
    assert (dest / "s.sample.json").exists()
    assert server.gets == []
    assert not (dest / "s").exists()


def test_failure_message_names_producer(tmp_path, server):
    action = {"repository": "https://github.com/x/y", "commit": "c" * 40,
              "spec": "Analysis/ee/reana.yaml", "step": "sim", "output_path": "inputs/s/",
              "image": "img:1", "parameters": {}, "start_time": "2026-01-01T00:00:00Z",
              "end_time": "2026-01-01T01:00:00Z"}
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)],
                            create_action=action)
    with pytest.raises(stage_in.StageInError) as e:
        stage_in.stage_sample(sj, dest, "s")
    msg = str(e.value)
    assert "https://github.com/x/y" in msg and "c" * 40 in msg and "Analysis/ee/reana.yaml" in msg


def test_root_url_uses_xrdcp(tmp_path, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "host")
    monkeypatch.setenv("KEY4HEP_RELEASE", "2026-04-08")
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        Path(cmd[-1]).write_bytes(CONTENT)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    sj, dest = setup_sample(tmp_path, [records.Location("root://host//p/s/", True)])
    stage_in.stage_sample(sj, dest, "s")
    cmd, kw = calls[0]
    k4env = str(Path(stage_in.__file__).resolve().parent / "k4env.sh")
    assert cmd[:6] == ["bash", k4env, "2026-04-08", "xrdcp", "-f", "root://host//p/s/s.edm4hep.root"]
    assert kw["env"]["BEARER_TOKEN"] == "sekret"
    assert (dest / "s" / "s.edm4hep.root").read_bytes() == CONTENT


def test_root_without_release_fails_clearly(tmp_path):
    sj, dest = setup_sample(tmp_path, [records.Location("root://host//p/s/", False)])
    with pytest.raises(stage_in.StageInError, match="KEY4HEP_RELEASE"):
        stage_in.stage_sample(sj, dest, "s")


@pytest.mark.parametrize("bad", ["../x", "/abs", "a/../../x", "a//b", "..", ".", "", "a\\b", "a/./b", "a/"])
def test_unsafe_names_rejected(tmp_path, server, bad):
    server.files["/pub/x"] = CONTENT
    fl = [records.FileEntry(bad, len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    with pytest.raises(stage_in.StageInError, match="unsafe"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []
    assert not (tmp_path / "x").exists() and not (dest / "x").exists()


def test_unsafe_name_among_good_ones_fetches_nothing(tmp_path, server):
    server.files["/pub/s.edm4hep.root"] = CONTENT
    fl = [records.FileEntry("s.edm4hep.root", len(CONTENT), SHA),
          records.FileEntry("../x", 1, SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    with pytest.raises(stage_in.StageInError):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_name_with_space_and_hash_is_quoted(tmp_path, server):
    server.files["/pub/a%20b%23c.root"] = CONTENT
    fl = [records.FileEntry("a b#c.root", len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "a b#c.root").read_bytes() == CONTENT


def test_http_exception_tries_next_location(tmp_path, server, monkeypatch):
    server.files["/pub/s.edm4hep.root"] = CONTENT
    import http.client
    real = stage_in.fetch

    def flaky(loc, f, target, token):
        if "bad" in loc.base_url:
            raise http.client.IncompleteRead(b"")
        return real(loc, f, target, token)

    monkeypatch.setattr(stage_in, "fetch", flaky)
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/bad/", False),
                                       records.Location(server.url + "/pub/", False)])
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "s.edm4hep.root").read_bytes() == CONTENT


def test_main_reports_http_exception_without_traceback(tmp_path, server, monkeypatch, capsys):
    import http.client

    def boom(*a, **k):
        raise http.client.BadStatusLine("x")

    monkeypatch.setattr(stage_in, "stage_sample", boom)
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    assert stage_in.main([str(sj), str(dest), "s"]) == 1


def test_redirect_to_other_host_drops_token(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    allow(monkeypatch, server.url)
    other = Server()
    try:
        other.files["/t/s.edm4hep.root"] = CONTENT
        server.redirects["/priv/s.edm4hep.root"] = other.url + "/t/s.edm4hep.root"
        sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
        stage_in.stage_sample(sj, dest, "s")
        assert server.gets[0] == ("/priv/s.edm4hep.root", "Bearer sekret")
        assert other.gets == [("/t/s.edm4hep.root", None)]
    finally:
        other.httpd.shutdown()
        other.httpd.server_close()


def test_redirect_handler_drops_token_on_scheme_downgrade():
    import urllib.request
    req = urllib.request.Request("https://h/a", headers={"Authorization": "Bearer t"})
    h = records.SameHostRedirect()
    new = h.redirect_request(req, None, 302, "Found", {}, "http://h/b")
    assert "Authorization" not in {k.title() for k in new.headers}
    same = h.redirect_request(req, None, 302, "Found", {}, "https://h/b")
    assert "Authorization" in {k.title() for k in same.headers}


def test_corrupt_file_removed_when_all_locations_fail(tmp_path, server):
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)])
    (dest / "s").mkdir(parents=True)
    (dest / "s" / "s.edm4hep.root").write_bytes(b"corrupt")
    with pytest.raises(stage_in.StageInError):
        stage_in.stage_sample(sj, dest, "s")
    assert list((dest / "s").glob("*")) == []


def test_token_not_sent_to_unlisted_host(tmp_path, server, monkeypatch, capsys):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "other.example:1")
    server.files["/priv/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
    with pytest.raises(stage_in.StageInError) as e:
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []
    assert host_of(server.url) in str(e.value) and "S4P_TOKEN_HOSTS" in str(e.value)
    assert "S4P_TOKEN_HOSTS" in capsys.readouterr().out


def test_token_not_sent_when_hosts_unset(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    server.files["/priv/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
    with pytest.raises(stage_in.StageInError, match="S4P_TOKEN_HOSTS"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_host_comparison_is_case_insensitive(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "other:1, " + host_of(server.url).upper())
    server.files["/priv/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
    stage_in.stage_sample(sj, dest, "s")
    assert ("/priv/s.edm4hep.root", "Bearer sekret") in server.gets


def test_http_token_location_always_refused(tmp_path, server, monkeypatch):
    monkeypatch.undo()  # drop the http_tokens opt-in: production behaviour
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", host_of(server.url))
    server.files["/priv/s.edm4hep.root"] = CONTENT
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/priv/", True)])
    with pytest.raises(stage_in.StageInError, match="http"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_root_token_not_sent_to_unlisted_host(tmp_path, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("KEY4HEP_RELEASE", "r")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "elsewhere")
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    sj, dest = setup_sample(tmp_path, [records.Location("root://host//p/s/", True)])
    with pytest.raises(stage_in.StageInError, match="S4P_TOKEN_HOSTS"):
        stage_in.stage_sample(sj, dest, "s")
    assert calls == []


def write_record(path, name, files, locs, physics=None, **kw):
    doc = records.build_record(name, "d", files, locs, physics or {"ecm": 240}, DEF, **kw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    return doc


def test_relative_location_resolves_next_to_record(tmp_path):
    (tmp_path / "det").mkdir()
    (tmp_path / "det" / "card.tcl").write_bytes(CONTENT)
    write_record(tmp_path / "det" / "d-ro-crate-metadata.json", "d",
                 [records.FileEntry("card.tcl", len(CONTENT), SHA)],
                 [records.Location("./", False)])
    doc = stage_in.stage_record("det/d-ro-crate-metadata.json", tmp_path, tmp_path / "out")
    assert (tmp_path / "out" / "card.tcl").read_bytes() == CONTENT
    assert records.dataset(doc)["identifier"] == "fcc-tutorial:d"


def test_relative_location_resolves_against_url(tmp_path, server):
    server.files["/det/card.tcl"] = CONTENT
    doc = records.build_record("d", "d", [records.FileEntry("card.tcl", len(CONTENT), SHA)],
                               [records.Location("./", False)], {"ecm": 240}, DEF)
    server.files["/det/d-ro-crate-metadata.json"] = json.dumps(doc).encode()
    stage_in.stage_record(server.url + "/det/d-ro-crate-metadata.json", tmp_path,
                          tmp_path / "out")
    assert (tmp_path / "out" / "card.tcl").read_bytes() == CONTENT
    assert ("/det/card.tcl", None) in server.gets


@pytest.mark.parametrize("loc,fname", [("../", "card.tcl"), ("./", "../x"),
                                       ("/etc/", "card.tcl"), ("sub/../../", "card.tcl")])
def test_relative_location_escaping_refused(tmp_path, loc, fname):
    (tmp_path / "det").mkdir()
    (tmp_path / "card.tcl").write_bytes(CONTENT)
    (tmp_path / "x").write_bytes(CONTENT)
    write_record(tmp_path / "det" / "d.json", "d",
                 [records.FileEntry(fname, len(CONTENT), SHA)], [records.Location(loc, False)])
    with pytest.raises(stage_in.StageInError):
        stage_in.stage_record("det/d.json", tmp_path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_relative_location_escaping_refused_on_url(tmp_path, server):
    server.files["/card.tcl"] = CONTENT
    doc = records.build_record("d", "d", [records.FileEntry("card.tcl", len(CONTENT), SHA)],
                               [records.Location("../", False)], {"ecm": 240}, DEF)
    server.files["/det/d.json"] = json.dumps(doc).encode()
    with pytest.raises(stage_in.StageInError):
        stage_in.stage_record(server.url + "/det/d.json", tmp_path, tmp_path / "out")
    assert ("/card.tcl", None) not in server.gets
    assert not (tmp_path / "out").exists()


def test_relative_location_on_url_obeys_token_hosts(tmp_path, server, monkeypatch):
    monkeypatch.setenv("S4P_TOKEN", "sekret")
    monkeypatch.setenv("S4P_TOKEN_HOSTS", "other.example")
    server.files["/det/card.tcl"] = CONTENT
    doc = records.build_record("d", "d", [records.FileEntry("card.tcl", len(CONTENT), SHA)],
                               [records.Location("./", True)], {"ecm": 240}, DEF)
    server.files["/det/d.json"] = json.dumps(doc).encode()
    with pytest.raises(stage_in.StageInError, match="S4P_TOKEN_HOSTS"):
        stage_in.stage_record(server.url + "/det/d.json", tmp_path, tmp_path / "out")
    assert all(auth is None for _, auth in server.gets)
    assert ("/det/card.tcl", None) not in server.gets


def test_key_gen_follows_gen_record(tmp_path):
    (tmp_path / "gen.root").write_bytes(CONTENT)
    write_record(tmp_path / "reco-ro-crate-metadata.json", "reco", [], [],
                 {"crossSection": 0.5, "ecm": 240})
    write_record(tmp_path / "gen-ro-crate-metadata.json", "gen",
                 [records.FileEntry("gen.root", len(CONTENT), SHA)],
                 [records.Location("./", False)])
    (tmp_path / "samples.json").write_text(json.dumps({"samples": {"z": {
        "role": "background", "group": "ZZ", "record": "reco-ro-crate-metadata.json",
        "gen": "gen-ro-crate-metadata.json"}}}))
    stage_in.stage_sample(tmp_path / "samples.json", tmp_path / "in", "z", key="gen")
    assert (tmp_path / "in" / "z" / "gen.root").read_bytes() == CONTENT
    meta = json.loads((tmp_path / "in" / "z.sample.json").read_text())
    assert meta["record"] == "fcc-tutorial:gen"
    assert meta["crossSection"] == 0.5
    assert set(meta) == {"name", "role", "group", "crossSection", "record", "definition"}


def test_record_without_location_fails_clearly(tmp_path):
    write_record(tmp_path / "d.json", "d", [records.FileEntry("card.tcl", 1, SHA)], [])
    with pytest.raises(stage_in.StageInError) as e:
        stage_in.stage_record("d.json", tmp_path, tmp_path / "out")
    assert "fcc-tutorial:d" in str(e.value) and "no location" in str(e.value)


def test_main_record_option(tmp_path):
    (tmp_path / "card.tcl").write_bytes(CONTENT)
    write_record(tmp_path / "d.json", "d", [records.FileEntry("card.tcl", len(CONTENT), SHA)],
                 [records.Location("./", False)])
    assert stage_in.main(["--record", str(tmp_path / "d.json"), str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "card.tcl").read_bytes() == CONTENT


# --- bundles: files + record.json (+ sample.json) in one directory --------------------

def test_stage_bundle_writes_record_and_sample_json(tmp_path):
    (tmp_path / "gen.root").write_bytes(CONTENT)
    src = write_record(tmp_path / "gen-ro-crate-metadata.json", "gen",
                       [records.FileEntry("gen.root", len(CONTENT), SHA)],
                       [records.Location("./", False)])
    ident = records.dataset(src)["identifier"]
    sample = {"name": "gen", "record": ident}
    doc = stage_in.stage_bundle("gen-ro-crate-metadata.json", tmp_path, tmp_path / "gen", sample)
    assert records.dataset(doc)["identifier"] == ident
    assert (tmp_path / "gen" / "gen.root").read_bytes() == CONTENT
    assert json.loads((tmp_path / "gen" / "record.json").read_text()) == src
    assert json.loads((tmp_path / "gen" / "sample.json").read_text())["record"] == ident
    stage_in.stage_bundle("gen-ro-crate-metadata.json", tmp_path, tmp_path / "plain")
    assert not (tmp_path / "plain" / "sample.json").exists()


def test_main_bundle_with_sample(tmp_path):
    (tmp_path / "gen.root").write_bytes(CONTENT)
    write_record(tmp_path / "reco-ro-crate-metadata.json", "reco", [], [],
                 {"crossSection": 0.5, "ecm": 240})
    gen = write_record(tmp_path / "gen-ro-crate-metadata.json", "gen",
                       [records.FileEntry("gen.root", len(CONTENT), SHA)],
                       [records.Location("./", False)])
    (tmp_path / "samples.json").write_text(json.dumps({"samples": {"z": {
        "role": "background", "group": "ZZ", "record": "reco-ro-crate-metadata.json",
        "gen": "gen-ro-crate-metadata.json"}}}))
    out = tmp_path / "out" / "z"
    assert stage_in.main(["--bundle", str(tmp_path / "gen-ro-crate-metadata.json"), str(out),
                          "--key", "gen", "--samples", str(tmp_path / "samples.json"),
                          "--sample", "z"]) == 0
    assert (out / "gen.root").read_bytes() == CONTENT
    assert json.loads((out / "record.json").read_text()) == gen
    meta = json.loads((out / "sample.json").read_text())
    assert meta["record"] == records.dataset(gen)["identifier"]
    assert meta["crossSection"] == 0.5 and meta["name"] == "z"


@pytest.mark.parametrize("reserved", ["record.json", "sample.json"])
def test_record_listing_a_reserved_name_refused(tmp_path, server, reserved):
    server.files["/pub/" + reserved] = CONTENT
    fl = [records.FileEntry(reserved, len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    with pytest.raises(stage_in.StageInError, match="reserved"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_stage_bundle_recreates_subdirs(tmp_path):
    (tmp_path / "src" / "sel0").mkdir(parents=True)
    (tmp_path / "src" / "a.pdf").write_bytes(CONTENT)
    (tmp_path / "src" / "sel0" / "b.pdf").write_bytes(CONTENT)
    fl = [records.FileEntry("a.pdf", len(CONTENT), SHA),
          records.FileEntry("sel0/b.pdf", len(CONTENT), SHA)]
    write_record(tmp_path / "src" / "p-ro-crate-metadata.json", "p", fl,
                 [records.Location("./", False)])
    stage_in.stage_bundle("src/p-ro-crate-metadata.json", tmp_path, tmp_path / "out")
    assert (tmp_path / "out" / "a.pdf").read_bytes() == CONTENT
    assert (tmp_path / "out" / "sel0" / "b.pdf").read_bytes() == CONTENT
    assert (tmp_path / "out" / "record.json").is_file()
    assert not list((tmp_path / "out").rglob("*.part"))


def test_nested_reserved_name_is_allowed_below_top_level(tmp_path):
    (tmp_path / "src" / "sub").mkdir(parents=True)
    (tmp_path / "src" / "sub" / "record.json").write_bytes(CONTENT)
    fl = [records.FileEntry("sub/record.json", len(CONTENT), SHA)]
    write_record(tmp_path / "src" / "p-ro-crate-metadata.json", "p", fl,
                 [records.Location("./", False)])
    stage_in.stage_bundle("src/p-ro-crate-metadata.json", tmp_path, tmp_path / "out")
    assert (tmp_path / "out" / "sub" / "record.json").read_bytes() == CONTENT


def test_nested_name_is_fetched_with_slash_unquoted(tmp_path, server):
    server.files["/pub/sel0/b%20c.pdf"] = CONTENT
    fl = [records.FileEntry("sel0/b c.pdf", len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    stage_in.stage_sample(sj, dest, "s")
    assert (dest / "s" / "sel0" / "b c.pdf").read_bytes() == CONTENT


def test_record_listing_file_and_directory_of_same_name_refused(tmp_path, server):
    server.files["/pub/a"] = CONTENT
    server.files["/pub/a/b"] = CONTENT
    fl = [records.FileEntry("a", len(CONTENT), SHA), records.FileEntry("a/b", len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    with pytest.raises(stage_in.StageInError, match="fcc-tutorial:.*a"):
        stage_in.stage_sample(sj, dest, "s")
    assert server.gets == []


def test_file_in_the_way_of_a_directory_is_a_stage_in_error(tmp_path, server):
    server.files["/pub/a/b"] = CONTENT
    fl = [records.FileEntry("a/b", len(CONTENT), SHA)]
    sj, dest = setup_sample(tmp_path, [records.Location(server.url + "/pub/", False)], files=fl)
    (dest / "s").mkdir(parents=True)
    (dest / "s" / "a").write_bytes(b"in the way")
    with pytest.raises(stage_in.StageInError, match="a/b"):
        stage_in.stage_sample(sj, dest, "s")
