import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from test_cwl import locations
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A small repository with what the driver needs, committed clean."""
    r = tmp_path / "repo"
    for rel in ("Analysis/ee/reana", "Analysis/ee/detectors/IDEA", "Analysis/ee/detectors/IDEA_B05",
                "reana-design.yaml", "Analysis/ee/designs/IDEA_B05.json",
                "tools", "recipe", "workflows/cwl", "Analysis/ee/records", "Analysis/ee/analysis",
                "Analysis/ee/samples.json", "Sim/ee/reana"):
        src, dst = ROOT / rel, r / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copyfile(src, dst)
    (r / ".gitignore").write_text("runs/\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return r


def run(repo, *args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(repo / "tools" / "design_run.py"), *args],
                          cwd=repo, capture_output=True, text=True, env=e)


@pytest.fixture
def fake_client(tmp_path):
    """A reana-client on PATH that records its argv and the REANA_* environment."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls.json"
    exe = bindir / "reana-client"
    exe.write_text("#!%s\nimport json, os, sys\n"
                   "json.dump({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': {k: v for k, v in "
                   "os.environ.items() if k.startswith('REANA')}}, open(%r, 'w'))\n"
                   % (sys.executable, str(log)))
    exe.chmod(0o755)
    return {"PATH": str(bindir) + os.pathsep + os.environ["PATH"]}, log


def prepared(repo):
    r = run(repo, "prepare", "Analysis/ee/designs/IDEA_B05.json", "--force")
    assert r.returncode == 0, r.stderr
    return r


def test_prepare_writes_job_and_spec(repo):
    r = prepared(repo)
    job = yaml.safe_load((repo / "runs/IDEA_B05/design-job.yml").read_text())
    spec = yaml.safe_load((repo / "runs/IDEA_B05/reana.yaml").read_text())
    assert job["detector"] == {"class": "Directory", "location": "Analysis/ee/detectors/IDEA_B05"}
    assert job["git_commit"] == git(repo, "rev-parse", "HEAD")  # committed variant, regenerated identically
    assert spec["inputs"]["parameters"]["input"] == "runs/IDEA_B05/design-job.yml"
    assert "runs/IDEA_B05" in spec["inputs"]["directories"]
    assert (repo / "Analysis/ee/detectors/IDEA_B05/delphes_card.tcl").is_file()
    assert "reana-client run -w design-IDEA_B05 -f runs/IDEA_B05/reana.yaml" in r.stdout
    # everything else of both files is untouched
    orig = yaml.safe_load((ROOT / "workflows/cwl/design-job.yml").read_text())
    job["detector"], job["git_commit"] = orig["detector"], orig["git_commit"]
    assert job == orig


def test_job_paths_are_uploaded(repo):
    prepared(repo)
    job = yaml.safe_load((repo / "runs/IDEA_B05/design-job.yml").read_text())
    spec = yaml.safe_load((repo / "runs/IDEA_B05/reana.yaml").read_text())
    files, dirs = spec["inputs"]["files"], spec["inputs"]["directories"]
    locs = list(locations(job))
    assert "Analysis/ee/detectors/IDEA_B05" in locs
    for loc in locs:
        assert loc in files or any(loc == d or loc.startswith(d + "/") for d in dirs), loc
    # the job file itself and the workflow file are uploaded as well
    inp = spec["inputs"]["parameters"]["input"]
    assert any(inp.startswith(d + "/") for d in dirs)
    assert any(spec["workflow"]["file"].startswith(d + "/") for d in dirs)


def new_design(repo):
    d = json.loads((repo / "Analysis/ee/designs/IDEA_B05.json").read_text())
    d["name"] = "IDEA_B07"
    d["edits"] = [{"set": {"module": None, "name": "B", "value": "0.7"}}]
    (repo / "Analysis/ee/designs/IDEA_B07.json").write_text(json.dumps(d))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "design")
    return "Analysis/ee/designs/IDEA_B07.json"


def job_commit(repo, name):
    return yaml.safe_load((repo / ("runs/%s/design-job.yml" % name)).read_text())["git_commit"]


def test_prepare_new_design_has_no_commit_until_committed(repo):
    design = new_design(repo)
    r = run(repo, "prepare", design)
    assert r.returncode == 0, r.stderr
    assert job_commit(repo, "IDEA_B07") == ""
    assert "warning" in r.stderr.lower() and "Analysis/ee/detectors/IDEA_B07" in r.stderr
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "detector")
    r = run(repo, "prepare", design, "--force")
    assert r.returncode == 0, r.stderr
    assert job_commit(repo, "IDEA_B07") == git(repo, "rev-parse", "HEAD")
    assert "warning" not in r.stderr.lower()


def test_prepare_ignores_untracked_files_outside_the_uploads(repo):
    (repo / "stray.txt").write_text("x")
    prepared(repo)
    assert job_commit(repo, "IDEA_B05") == git(repo, "rev-parse", "HEAD")


def test_prepare_modified_upload_warns(repo):
    (repo / "Analysis/ee/reana/extra.txt").write_text("x")
    r = prepared(repo)
    assert "Analysis/ee/reana" in r.stderr
    assert job_commit(repo, "IDEA_B05") == ""


def test_input_rewrite_is_scoped_to_inputs_parameters(repo):
    import importlib.util
    spec = importlib.util.spec_from_file_location("design_run", ROOT / "tools/design_run.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    text = (ROOT / "reana-design.yaml").read_text().replace(
        "workflow:\n", "workflow:\n  parameters:\n    input: keep-me\n", 1)
    out = m.make_spec(text, "X")
    assert "    input: keep-me" in out and "input: runs/X/design-job.yml" in out


def test_prepare_refuses_existing_detector_without_force(repo):
    r = run(repo, "prepare", "Analysis/ee/designs/IDEA_B05.json")
    assert r.returncode != 0 and "--force" in r.stderr
    assert not (repo / "runs").exists()


def test_submit_calls_reana_client(repo, fake_client):
    prepared(repo)
    path, log = fake_client
    r = run(repo, "submit", "IDEA_B05", env=dict(path, REANA_SERVER_URL="https://reana.example",
                                                 REANA_ACCESS_TOKEN="s3cret"))
    assert r.returncode == 0, r.stderr
    call = json.loads(log.read_text())
    assert call["argv"] == ["run", "-w", "design-IDEA_B05", "-f", "runs/IDEA_B05/reana.yaml"]
    assert Path(call["cwd"]).resolve() == repo.resolve()
    assert call["env"]["REANA_ACCESS_TOKEN"] == "s3cret"
    assert "s3cret" not in " ".join(call["argv"])


@pytest.mark.parametrize("missing", ["REANA_ACCESS_TOKEN", "REANA_SERVER_URL"])
def test_submit_without_env_fails(repo, fake_client, missing):
    prepared(repo)
    path, log = fake_client
    env = dict(path, REANA_SERVER_URL="https://reana.example", REANA_ACCESS_TOKEN="s3cret")
    env.pop(missing)
    base = {k: v for k, v in os.environ.items() if not k.startswith("REANA")}
    r = subprocess.run([sys.executable, str(repo / "tools" / "design_run.py"), "submit", "IDEA_B05"],
                       cwd=repo, capture_output=True, text=True, env={**base, **env})
    assert r.returncode != 0 and missing in r.stderr
    assert not log.exists()


@pytest.fixture
def fake_download(tmp_path):
    """A reana-client whose `download` copies the run directory in $FAKE_DOWNLOAD_SRC into -o,
    bundles under outputs/ as reana-client keeps workspace-relative paths; argv goes to calls.json."""
    bindir = tmp_path / "bin2"
    bindir.mkdir()
    log = tmp_path / "dl.json"
    exe = bindir / "reana-client"
    exe.write_text("#!%s\nimport json, os, shutil, sys\n"
                   "a = sys.argv[1:]\njson.dump({'argv': a, 'cwd': os.getcwd()}, open(%r, 'w'))\n"
                   "out = a[a.index('-o') + 1]\nsrc = os.environ['FAKE_DOWNLOAD_SRC']\n"
                   "skip = os.environ.get('FAKE_MISSING', '').split(',')\n"
                   "for d in sorted(os.listdir(src)):\n"
                   "    if d != 'inputs' and d not in skip:\n"
                   "        shutil.copytree(os.path.join(src, d), os.path.join(out, 'outputs', d))\n"
                   "mode, tgt = os.environ.get('FAKE_ATTACK', ''), os.environ.get('FAKE_TARGET', '')\n"
                   "o = os.path.join(out, 'outputs')\n"
                   "if mode == 'file': os.symlink(tgt + '/secret', os.path.join(o, 'tracking', 'link'))\n"
                   "if mode == 'dir': os.symlink(tgt, os.path.join(o, 'plots', 'linkdir'))\n"
                   "if mode == 'outputs':\n"
                   "    shutil.rmtree(o); os.symlink(tgt, o)\n"
                   "if mode == 'inputs': shutil.copytree(os.path.join(src, 'tracking'), os.path.join(o, 'inputs'))\n"
                   # like the real reana-client, which sends a zip for a glob or a directory
                   "if os.environ.get('FAKE_ZIP'):\n"
                   "    import zipfile\n"
                   "    z = zipfile.ZipFile(os.path.join(out, 'download_x.zip'), 'w')\n"
                   "    for root, dirs, files in os.walk(o):\n"
                   "        for fn in files:\n"
                   "            p = os.path.join(root, fn)\n"
                   "            z.write(p, os.path.relpath(p, out))\n"
                   "    zattack = os.environ.get('FAKE_ZIP_ATTACK', '')\n"
                   "    if zattack == 'dotdot': z.writestr('../escaped.txt', 'x')\n"
                   "    if zattack == 'absolute': z.writestr(tgt + '/escaped.txt', 'x')\n"
                   "    if zattack == 'symlink':\n"
                   "        i = zipfile.ZipInfo('outputs/tracking/link'); i.external_attr = (0o120777 << 16)\n"
                   "        z.writestr(i, tgt)\n"
                   "    z.close(); shutil.rmtree(o)\n"
                   % (sys.executable, str(log)))
    exe.chmod(0o755)
    return {"PATH": str(bindir) + os.pathsep + os.environ["PATH"],
            "REANA_SERVER_URL": "https://reana.example", "REANA_ACCESS_TOKEN": "s3cret"}, log


@pytest.fixture(scope="module")
def fixture_run(tmp_path_factory):
    import run_fixture
    return run_fixture.build_run(tmp_path_factory.mktemp("fx"), detector="IDEA_B05",
                                 det_dir=ROOT / "Analysis/ee/detectors/IDEA_B05")


def fetched(repo, fake_download, fixture_run, dest, env=None, name="IDEA_B05"):
    e, log = fake_download
    return run(repo, "fetch", name, str(dest), env=dict(e, FAKE_DOWNLOAD_SRC=str(fixture_run), **(env or {})))


def test_fetch_assembles_crate(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out")
    assert r.returncode == 0, r.stderr
    argv = json.loads(fake_download[1].read_text())
    assert argv["cwd"] == str(repo.resolve()) or argv["cwd"] == str(repo)
    a = argv["argv"]
    assert a[:5] == ["download", "-w", "design-IDEA_B05", "-o", str(tmp_path / "out" / ".download")]
    assert "outputs/*/record.json" in a and "outputs/tracking" in a and "outputs/plots" in a
    out = tmp_path / "out"
    assert (out / "ro-crate-metadata.json").is_file() and (out / "tracking/record.json").is_file()
    assert not (out / "outputs").exists()
    crate = json.loads((out / "ro-crate-metadata.json").read_text())
    assert any(e["@id"] == "#step-tracking-perf" for e in crate["@graph"])
    assert "not a record" not in r.stderr


def test_fetch_relative_dest_made_absolute(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    r = fetched(repo, fake_download, fixture_run, "rel_out")
    assert r.returncode == 0, r.stderr
    assert json.loads(fake_download[1].read_text())["argv"][4].startswith("/")


def test_fetch_writes_input_records(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out")
    assert r.returncode == 0, r.stderr
    i = tmp_path / "out" / "inputs"
    for f in ("detector/delphes_card.tcl", "detector/output_settings.tcl",
              "detector/IDEA_B05-ro-crate-metadata.json", "run/IDEA_B05.json",
              "run/design-job.yml", "run/reana.yaml", "model-fccee_flavtagging_edm4hep_wc_v1.json",
              "gen-p8_ee_ZZ_mumu_ecm240.json"):
        assert (i / f).is_file(), f
    assert (i / "run/design-job.yml").read_text() == (repo / "runs/IDEA_B05/design-job.yml").read_text()


def test_fetch_detector_mismatch_is_an_error(repo, fake_download, tmp_path):
    import run_fixture
    prepared(repo)
    other = run_fixture.build_run(tmp_path / "idea", detector="IDEA")  # a run of another detector
    r = fetched(repo, fake_download, other, tmp_path / "out")
    assert r.returncode != 0 and "re-prepared" in r.stderr


def test_fetch_missing_output_is_a_warning(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out", env={"FAKE_MISSING": "tracking"})
    assert r.returncode == 0, r.stderr
    crate = json.loads((tmp_path / "out" / "ro-crate-metadata.json").read_text())
    ids = {e["@id"] for e in crate["@graph"]}
    assert "#step-tracking-perf" in ids and "FailedActionStatus" in json.dumps(crate)


@pytest.mark.parametrize("mode", ["file", "dir", "outputs", "inputs"])
def test_fetch_refuses_hostile_downloads(repo, fake_download, fixture_run, tmp_path, mode):
    prepared(repo)
    outside = tmp_path / "outside"
    (outside / "inputs").mkdir(parents=True)
    (outside / "secret").write_text("s")
    (outside / "tracking").mkdir()
    (outside / "tracking" / "record.json").write_text("{}")
    before = sorted(str(p) for p in outside.rglob("*"))
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out",
                env={"FAKE_ATTACK": mode, "FAKE_TARGET": str(outside)})
    assert r.returncode == 1, r.stderr
    assert sorted(str(p) for p in outside.rglob("*")) == before
    assert not (tmp_path / "out" / "ro-crate-metadata.json").exists()
    assert not (tmp_path / "out" / "tracking").exists()
    assert not (tmp_path / "out" / ".download").exists()


def test_refetch_leaves_no_stale_bundle(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    out = tmp_path / "out"
    assert fetched(repo, fake_download, fixture_run, out).returncode == 0
    assert (out / "tracking/record.json").is_file()
    r = fetched(repo, fake_download, fixture_run, out, env={"FAKE_MISSING": "tracking"})
    assert r.returncode == 0, r.stderr
    assert not (out / "tracking").exists()
    crate = json.loads((out / "ro-crate-metadata.json").read_text())
    assert "FailedActionStatus" in json.dumps(crate)


def test_fetch_refuses_foreign_or_repo_dest(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "mine.txt").write_text("keep")
    r = fetched(repo, fake_download, fixture_run, foreign)
    assert r.returncode == 1 and (foreign / "mine.txt").read_text() == "keep"
    assert not (foreign / "tracking").exists()
    r = fetched(repo, fake_download, fixture_run, repo)
    assert r.returncode == 1 and "repository" in r.stderr
    r = fetched(repo, fake_download, fixture_run, repo.parent)
    assert r.returncode == 1 and "repository" in r.stderr


def test_fetch_crate_lists_run_files(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    assert fetched(repo, fake_download, fixture_run, tmp_path / "out").returncode == 0
    crate = json.loads((tmp_path / "out" / "ro-crate-metadata.json").read_text())
    ids = {e["@id"] for e in crate["@graph"]}
    assert {"inputs/run/IDEA_B05.json", "inputs/run/design-job.yml", "inputs/run/reana.yaml"} <= ids


def test_fetch_without_env_or_run_dir(repo, fake_client, tmp_path):
    path, log = fake_client
    r = run(repo, "fetch", "IDEA_B05", str(tmp_path / "out"), env=path)
    assert r.returncode != 0 and "REANA_SERVER_URL" in r.stderr and not log.exists()


def test_fetch_requires_prepared_run(repo, fake_download, fixture_run, tmp_path):
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out")
    assert r.returncode != 0 and "design-job.yml" in r.stderr


def test_compare_subcommand(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    for n in ("a", "b"):
        assert fetched(repo, fake_download, fixture_run, tmp_path / n).returncode == 0
    r = run(repo, "compare", str(tmp_path / "a"), str(tmp_path / "b"), "--out", str(tmp_path / "cmp"),
            "--no-plots")
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "cmp").is_dir() and any((tmp_path / "cmp").iterdir())


def test_prepare_refuses_dot_in_name(repo):
    d = json.loads((repo / "Analysis/ee/designs/IDEA_B05.json").read_text())
    d["name"] = "IDEA_B0.5"
    (repo / "Analysis/ee/designs/IDEA_B0.5.json").write_text(json.dumps(d))
    r = run(repo, "prepare", "Analysis/ee/designs/IDEA_B0.5.json")
    assert r.returncode != 0 and "unusable name" in r.stderr


def test_fetch_refuses_symlink_alias_of_repo_parent(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    alias = tmp_path / "alias"
    alias.symlink_to(repo.parent)
    r = fetched(repo, fake_download, fixture_run, alias)
    assert r.returncode == 1 and "repository" in r.stderr
    r = fetched(repo, fake_download, fixture_run, tmp_path / "alias" / "repo")
    assert r.returncode == 1 and "repository" in r.stderr


def test_fetch_dangling_symlink_dest_is_a_clean_error(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    r = fetched(repo, fake_download, fixture_run, dangling)
    assert r.returncode == 1 and "Traceback" not in r.stderr and "dangling" in r.stderr


def test_fetch_unpacks_zip_downloads(repo, fake_download, fixture_run, tmp_path):
    prepared(repo)
    # reana-client sends a zip for a glob or a directory (seen on reana.cern.ch 0.9.4)
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out", env={"FAKE_ZIP": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    out = tmp_path / "out"
    assert (out / "tracking" / "summary.json").is_file()
    assert (out / "ro-crate-metadata.json").is_file()
    assert not list(out.glob("*.zip")) and not (out / ".download").exists()


@pytest.mark.parametrize("attack", ["dotdot", "absolute", "symlink"])
def test_fetch_refuses_hostile_zip(repo, fake_download, fixture_run, tmp_path, attack):
    prepared(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    r = fetched(repo, fake_download, fixture_run, tmp_path / "out",
                env={"FAKE_ZIP": "1", "FAKE_ZIP_ATTACK": attack, "FAKE_TARGET": str(outside)})
    assert r.returncode != 0
    assert "zip" in r.stderr
    assert list(outside.iterdir()) == []
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "out" / "escaped.txt").exists()
    assert not (tmp_path / "out" / "ro-crate-metadata.json").exists()
