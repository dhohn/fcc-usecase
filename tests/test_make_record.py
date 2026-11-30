import hashlib
import json
import subprocess
import sys
from pathlib import Path

import records

SCRIPT = Path(__file__).resolve().parent.parent / "Analysis" / "ee" / "reana" / "make_record.py"


def test_cli_writes_record(tmp_path):
    data = tmp_path / "s.edm4hep.root"
    data.write_bytes(b"abc")
    out = tmp_path / "out.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "--name", "s", "--description", "d",
         "--location", "https://h/s/", "--token-location", "davs://p/s/",
         "--prop", "crossSection=0.25792", "--prop", "ecm=240",
         "--def", "reaction=E+ E- --> W+ W-", "--keyword", "https://k/1",
         "--out", str(out), str(data)], check=True)
    doc = json.loads(out.read_text())
    assert records.physics(doc) == {"crossSection": 0.25792, "ecm": 240}
    f = records.files(doc)[0]
    assert f.sha256 == hashlib.sha256(b"abc").hexdigest() and f.size == 3
    assert f.name == "s.edm4hep.root"
    assert records.locations(doc) == [records.Location("https://h/s/", False),
                                      records.Location("davs://p/s/", True)]
    assert json.loads(records.definition(doc)["text"]) == {"reaction": "E+ E- --> W+ W-"}
    assert records.dataset(doc)["keywords"] == ["https://k/1"]


def test_make_record_based_on(tmp_path):
    data = tmp_path / "s.edm4hep.root"
    data.write_bytes(b"abc")
    out = tmp_path / "out.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "--name", "s", "--description", "d",
         "--based-on", "fcc-tutorial:g", "--out", str(out), str(data)], check=True)
    assert records.based_on(json.loads(out.read_text())) == ["fcc-tutorial:g"]


def test_make_record_identifier(tmp_path):
    data = tmp_path / "s.edm4hep.root"
    data.write_bytes(b"abc")
    out = tmp_path / "out.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "--name", "s", "--description", "d",
         "--identifier", "fcc-tutorial:gen/s", "--out", str(out), str(data)], check=True)
    assert records.dataset(json.loads(out.read_text()))["identifier"] == "fcc-tutorial:gen/s"
