# Pluggable Data Steps Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Samples become RO-Crate data records that a generic stage-in step materialises and a stage-out step publishes (with rerunnable provenance), across all REANA specs of the FCC-ee chain.

**Architecture:** A stdlib-only record library (`records.py`) is shared by three CLIs: `make_record.py` (write a record for existing files), `stage_in.py` (record → `inputs/<name>/` + `inputs/<name>.sample.json`) and `stage_out.py` (upload to Storage4PUNCH via WebDAV + write a record with `CreateAction`, definition and equivalence). Specs call the CLIs; compute steps only read the `inputs/` contract.

**Tech Stack:** Python 3.9-compatible stdlib (`json`, `hashlib`, `urllib`, `subprocess`), pytest (tests only, via `uv`), REANA 0.9 serial/Snakemake 7.32/CWL v1.0/yadage, `xrdcp` from Key4hep.

**Spec:** `docs/superpowers/specs/2026-11-26-pluggable-data-steps-design.md`

## Global Constraints

- Scripts in `Analysis/ee/reana/` use the standard library only and run on Python 3.9 (the alma9 and wlcg-wn system `python3`): no `match`, no PEP 604 unions at runtime (`from __future__ import annotations` at the top of each module).
- Token: environment variable `S4P_TOKEN`, sent as `Authorization: Bearer <token>`, only to locations whose `DataDownload` has `conditionsOfAccess: "bearer token"`. Never to public locations.
- `davs://` is rewritten to `https://` for HTTP requests. `root://` uses `xrdcp` run through `Analysis/ee/reana/k4env.sh "$KEY4HEP_RELEASE"`, token in `BEARER_TOKEN`.
- Record files: `Analysis/ee/records/<name>-ro-crate-metadata.json` (RO-Crate 1.2 detached crate, context `https://w3id.org/ro/crate/1.2/context`).
- Per-sample contract: files in `inputs/<name>/`, metadata in `inputs/<name>.sample.json` with keys `name`, `role`, `group`, `crossSection`, `record`, `definition`.
- Dataset identifier `fcc-tutorial:<name>`; definition identifier `fcc-tutorial:def/<name>-<first 12 hex of sha256(json.dumps(content, sort_keys=True, separators=(",", ":")))>`.
- Units: `ecm` → `unitText` `GeV`, `unitCode` `http://qudt.org/vocab/unit/GigaEV`; `crossSection` → `unitText` `pb`, no `unitCode`; counts and factors carry no unit.
- Property names: `crossSection`, `kfactor`, `matchingEfficiency`, `numberOfEvents`, `ecm`, `detector`, `reaction`, optional `finalStatePdgIds`.
- New REANA parameters: `stage_out_url` (default `""`), `git_commit` (default `""`), `whizard_seed` (default `4711`), `pythia_seed` (default `4712`). `input_url` is removed everywhere. Delphes keeps `set RandomSeed 123` from its card.
- Student files stay untouched: `Analysis/ee/0*_*.py` (top level), `Analysis/ee/*.md`, `Analysis/ee/plot_cut_vars.py`.
- Repository: `https://github.com/HEP-FCC/LiveSoftwareTutorials`; raw files at `https://raw.githubusercontent.com/HEP-FCC/LiveSoftwareTutorials/<commit>/<path>`.

## Review Focus

1. Token set while a record lists a public location first: the token must not be sent to `fccsw.web.cern.ch` (leak). Owned by Task 3.
2. A download that fails half-way or has the wrong `sha256` must not leave a file in `inputs/<name>/` that a later `--from stage1` run would use. Owned by Task 3.
3. Rerunning stage-in in an existing workspace (`run_local.py --from`, REANA restart) must skip files whose `sha256` already matches instead of downloading again. Owned by Task 3.
4. A sample whose file name is not `<name>.edm4hep.root`, or which has several files: all land in `inputs/<name>/` under their record names. Owned by Task 3.
5. Stage-out against a run directory that already exists must fail before uploading anything, and an empty `stage_out_url` must skip stage-out without needing a token. Owned by Task 5.

## Precondition

The working tree has uncommitted changes in most specs and analysis scripts (the `samples.json` refactor). Before Task 1, the user commits or stashes them; every task below starts from a clean tree on branch `reana`.

Between Task 4 and Task 8 the Snakemake, CWL and yadage specs are broken (the stage 2 solution already reads `.sample.json`, their fetch steps don't write it yet). The branch is mergeable only after Task 8.

---

### Task 1: Record library

**Files:**
- Create: `Analysis/ee/reana/records.py`
- Test: `tests/test_records.py`, `tests/conftest.py` (adds `Analysis/ee/reana` to `sys.path`)

**Interfaces:**
- Produces:
  - `FileEntry = NamedTuple("FileEntry", name: str, size: int, sha256: str)`
  - `Location = NamedTuple("Location", base_url: str, needs_token: bool)` (`base_url` ends in `/`)
  - `load_record(ref: str, base_dir: Path) -> dict` — `ref` is a path relative to `base_dir` or an `https://` URL; returns the JSON-LD document
  - `dataset(doc: dict) -> dict` — the entity the metadata descriptor's `about` points to
  - `physics(doc: dict) -> dict` — `additionalProperty` as `{name: value}`
  - `files(doc: dict) -> list[FileEntry]`, `locations(doc: dict) -> list[Location]` (record order)
  - `definition(doc: dict) -> dict | None` — the `CreativeWork` the dataset's `exampleOfWork` points to
  - `producer(doc: dict) -> dict | None` — `{repository, commit, spec, parameters}` from the `CreateAction`, else `None`
  - `definition_id(name: str, content: dict) -> str`
  - `sha256_file(path: Path) -> str`
  - `build_record(name: str, description: str, files: list[FileEntry], locations: list[Location], physics: dict, definition_content: dict, create_action: dict | None = None, based_on: list[str] = (), relation: tuple[str, str] | None = None, keywords: list[str] = ()) -> dict` — `relation` is `(relationType, identifier)`, e.g. `("IsVariantFormOf", "fcc-tutorial:x")`; `create_action` keys: `repository`, `commit`, `spec`, `step`, `output_path`, `image`, `parameters` (dict), `start_time`, `end_time`, `agent` (optional)

- [ ] **Step 1: Write the failing tests**

```python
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
    props = {p["name"]: p for p in records.dataset(records.build_record(
        "s", "d", [], [], {"crossSection": 1.0, "ecm": 240, "numberOfEvents": 10}, {}))["additionalProperty"]}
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
    rel = [p for p in records.dataset(doc)["additionalProperty"] if p["name"] == "relationType"]
    assert rel == [{"@type": "PropertyValue", "name": "relationType",
                    "value": "IsVariantFormOf", "valueReference": "fcc-tutorial:old"}]
```

Also a test that the output validates with ro-crate-py: `rocrate.rocrate.ROCrate` can read a directory containing the record saved as `ro-crate-metadata.json` (detached naming is checked by name in Task 2).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --python 3.9 --with pytest --with rocrate pytest tests/test_records.py -q`
Expected: FAIL, `ModuleNotFoundError: records`

- [ ] **Step 3: Implement `Analysis/ee/reana/records.py`** with the interfaces above. `File` entities have `@id` `#<file name>`; the `Dataset` `@id` is `#<name>`; the definition `CreativeWork` `@id` is its identifier. `load_record` fetches URLs with `urllib.request` (3 attempts).

- [ ] **Step 4: Run tests to verify they pass** (same command). Expected: PASS.

- [ ] **Step 5: Commit** `records.py`, `tests/`: "Add RO-Crate record library for samples".

### Task 2: `make_record.py` and the tutorial records

**Files:**
- Create: `Analysis/ee/reana/make_record.py`, `Analysis/ee/records/{wzp8_ee_mumuH_Hbb_ecm240,p8_ee_ZZ_mumubb_ecm240,p8_ee_WW_mumu_ecm240}-ro-crate-metadata.json`
- Test: `tests/test_make_record.py`

**Interfaces:**
- Consumes: `records.build_record`, `records.sha256_file`, `records.FileEntry`, `records.Location`
- Produces: CLI `make_record.py --name NAME --description TEXT --location URL [--location URL ...] [--token-location URL ...] --prop KEY=VALUE ... --def KEY=VALUE ... [--keyword URI ...] --out PATH FILE...` — values are parsed as JSON when possible, else kept as strings; `--location` = public, `--token-location` = needs token; files are hashed locally.

- [ ] **Step 1: Write the failing test** `test_cli_writes_record`: run the CLI on a 3-byte temp file with `--prop crossSection=0.25792 --prop ecm=240 --def 'reaction=E+ E- --> W+ W-'`; assert the written record's `physics == {"crossSection": 0.25792, "ecm": 240}`, `files[0].sha256 == hashlib.sha256(b"abc").hexdigest()`, `files[0].size == 3`.
- [ ] **Step 2: Run** `uv run --python 3.9 --with pytest pytest tests/test_make_record.py -q`; expected FAIL.
- [ ] **Step 3: Implement** `make_record.py` (argparse, `main() -> int`).
- [ ] **Step 4: Run** the test; expected PASS.
- [ ] **Step 5: Download the three samples** from `https://fccsw.web.cern.ch/tutorials/gen-to-ana/bnl-cern-2026/delphes/<name>/<name>.edm4hep.root` into a scratch directory outside the repo and count events: `uv run --with uproot python -c "import uproot,sys; print(uproot.open(sys.argv[1])['events'].num_entries)" <file>`.
- [ ] **Step 6: Write the three records** with `make_record.py`, `--location` the HTTPS directory URL (trailing `/`), `--out Analysis/ee/records/<name>-ro-crate-metadata.json`, and:

| name | crossSection | reaction | finalStatePdgIds |
|---|---|---|---|
| `wzp8_ee_mumuH_Hbb_ecm240` | `3.940e-3` | `E+ E- --> Z0 H, Z0 --> MU+ MU-, H --> B BBAR` | `[13, -13, 5, -5]` |
| `p8_ee_ZZ_mumubb_ecm240` | `0.01404652064` | `E+ E- --> Z0 Z0, Z0 --> MU+ MU-, Z0 --> B BBAR` | `[13, -13, 5, -5]` |
| `p8_ee_WW_mumu_ecm240` | `0.25792` | `E+ E- --> W+ W-, W+ --> MU+ NU_MU, W- --> MU- NU_MUBAR` | `[13, -13, 14, -14]` |

  All: `ecm=240`, `detector="IDEA (Delphes, winter2023)"`, `numberOfEvents` from Step 5, `kfactor=1.0`, `matchingEfficiency=1.0`. `--def` gets `reaction`, `ecm`, `detector`. `--description` states the origin (FCC central production, winter2023, downloaded from the tutorial area); the ZZ description carries the `_crossSection` note from `samples.json` (`2 * 1.35899 * 0.034 * 0.152: sigma(ZZ) x BR(Z->mumu) x BR(Z->bb), either Z can decay to muons`). `--keyword`: two PhySH concept URIs found with the browser on `https://physh.org/browse` for Higgs bosons and electron-positron collisions; verify each with `curl -sI <uri>` returning 200 before using it.
- [ ] **Step 7: Validate** each record: `uv run --with rocrate python -c "from rocrate.rocrate import ROCrate; ..."` loading a temp copy named `ro-crate-metadata.json`; expected no exception.
- [ ] **Step 8: Commit** `make_record.py`, the records, the test: "Add sample records for the tutorial samples".

### Task 3: `stage_in.py`

**Files:**
- Create: `Analysis/ee/reana/stage_in.py`
- Test: `tests/test_stage_in.py` (serves files from `http.server.ThreadingHTTPServer` on `127.0.0.1:0` with a handler that records request headers and returns 401 without the expected token on token paths)

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
  - CLI `stage_in.py [--metadata-only] <samples.json> <dest-dir> [<name> ...]`; names default to all samples in `samples.json`; exit code 0 on success, 1 on failure
  - `stage_sample(samples_json: Path, dest: Path, name: str, metadata_only: bool = False) -> None` (raises `StageInError`)
  - `fetch(location: Location, file: FileEntry, target: Path, token: str | None) -> None`
  - environment: `S4P_TOKEN` (optional), `KEY4HEP_RELEASE` (needed only for `root://`)

- [ ] **Step 1: Write the failing tests**
  - `test_public_location_staged`: one public location; after `stage_sample`, `dest/s/s.edm4hep.root` has the content and `json.loads((dest/"s.sample.json").read_text()) == {"name": "s", "role": "background", "group": "WW", "crossSection": 0.25792, "record": "fcc-tutorial:s", "definition": <definition_id>}`.
  - `test_token_not_sent_to_public_location`: `S4P_TOKEN` set, public location first; the server saw no `Authorization` header.
  - `test_token_location_used_when_public_fails`: public path returns 404, token location serves; succeeds and the token request carried `Bearer <token>`.
  - `test_token_location_skipped_without_token`: only a token location, no `S4P_TOKEN`; raises `StageInError` whose message contains `fcc-tutorial:s`.
  - `test_checksum_mismatch_leaves_no_file`: server serves wrong bytes; raises, and `dest/s/` contains no `*.edm4hep.root` and no partial file.
  - `test_existing_matching_file_not_downloaded`: pre-place correct file; server records zero GETs for it.
  - `test_multiple_files_and_odd_names`: record with `a.root` and `b.root`; both staged under `dest/s/`.
  - `test_metadata_only_fetches_nothing`: `metadata_only=True` writes `s.sample.json`, no GET, no `dest/s/`.
  - `test_failure_message_names_producer`: record with a `CreateAction`; when every location fails, the message contains its repository, commit and spec.
  - `test_root_url_uses_xrdcp`: monkeypatch `subprocess.run`; a `root://` location calls `bash <k4env> <release> xrdcp -f <url> <tmp>` with `BEARER_TOKEN` in `env`.
- [ ] **Step 2: Run** `uv run --python 3.9 --with pytest pytest tests/test_stage_in.py -q`; expected FAIL.
- [ ] **Step 3: Implement.** Download to `<target>.part`, verify size and `sha256`, then `os.replace` to the target; delete the `.part` on any failure. `k4env.sh` path is resolved relative to `stage_in.py`'s own directory.
- [ ] **Step 4: Run** the tests; expected PASS.
- [ ] **Step 5: Commit** "Add stage-in data step".

### Task 4: Serial cutover

**Files:**
- Modify: `Analysis/ee/samples.json` (drop `crossSection` and `_crossSection`, add `"record": "records/<name>-ro-crate-metadata.json"` to each sample, update `_doc`)
- Modify: `Analysis/ee/solutions/02_selection_and_hist.py:29-44` (read `crossSection` from `inputs/<name>.sample.json`; missing file → `sys.exit` naming the file and `python3 reana/stage_in.py --metadata-only samples.json inputs <name>`)
- Modify: `reana.yaml`, `reana-c4p.yaml`, `Analysis/ee/reana.yaml`
- Modify: `run_local.py:205-219` (forward `S4P_TOKEN` when set in the host environment: `--env S4P_TOKEN=…` for apptainer/singularity, `-e S4P_TOKEN` for docker/podman)
- Delete: `Analysis/ee/reana/fetch_inputs.sh`
- Test: `tests/test_run_local.py`

**Interfaces:**
- Consumes: `stage_in.py` CLI.

- [ ] **Step 1: Write the failing test** `test_wrap_forwards_token`: with `S4P_TOKEN=t` in `os.environ`, `run_local.wrap("apptainer", "/x", "img", Path("/w"), "true", cvmfs_stub)` contains `"--env", "S4P_TOKEN=t"`; without it, no `S4P_TOKEN` appears. Same for docker (`"-e", "S4P_TOKEN"`).
- [ ] **Step 2: Run** `uv run --with pytest --with pyyaml pytest tests/test_run_local.py -q`; expected FAIL.
- [ ] **Step 3: Implement** the `run_local.py` change.
- [ ] **Step 4: Edit the specs.**
  - `reana.yaml` / `reana-c4p.yaml`: `fetch-backgrounds` → `stage-in-backgrounds` running `python3 Analysis/ee/reana/stage_in.py Analysis/ee/samples.json Analysis/ee/inputs $$(python3 Analysis/ee/reana/samples.py Analysis/ee/samples.json backgrounds)`; after `sim-delphes`'s command add `python3 Analysis/ee/reana/stage_in.py --metadata-only Analysis/ee/samples.json Analysis/ee/inputs $$signal`; `gen-whizard` writes `work/gen/mumuH.sin` as `seed = ${whizard_seed}` followed by `Gen/ee/mumuH.sin`; `gen-pythia` appends `Random:setSeed = on` and `Random:seed = ${pythia_seed}` to `work/gen/mumuH_Hbb.cmd` after copying; parameters gain `whizard_seed`, `pythia_seed`, `stage_out_url: ""`, `git_commit: ""`, lose `input_url`; `inputs.files` gain `stage_in.py`, `records.py` and the records directory (as `inputs.directories: [Analysis/ee/records]`), lose `fetch_inputs.sh`; header comments updated.
  - `Analysis/ee/reana.yaml`: `fetch-inputs` → `stage-in` (`python3 reana/stage_in.py samples.json inputs`), same input-file changes, `input_url` removed.
- [ ] **Step 5: Verify**
  - `uv run --with pytest --with pyyaml pytest tests -q` → PASS
  - `./run_local.py --dry-run` and `./run_local.py --dry-run -f Analysis/ee/reana.yaml` → print the substituted commands, no `${...}` left
  - `uvx --python 3.11 --with 'setuptools<81' --from reana-client==0.9.6 reana-client validate -f reana.yaml` (and `-f reana-c4p.yaml`, and from `Analysis/ee` without `-f`) → "Valid REANA specification file"
  - `uv run python Analysis/ee/reana/stage_in.py Analysis/ee/samples.json /tmp/si p8_ee_WW_mumu_ecm240` → downloads and verifies the real sample
- [ ] **Step 6: Commit** "Switch the serial workflows to sample records and stage-in".

### Task 5: `stage_out.py`, provenance, equivalence

**Files:**
- Create: `Analysis/ee/reana/stage_out.py`
- Modify: `reana.yaml`, `reana-c4p.yaml` (add `stage-out` step, add the spec file itself and `stage_out.py` to `inputs.files`, add `records-out` to `outputs.directories`)
- Test: `tests/test_stage_out.py` (a WebDAV stub on `http.server`: `PROPFIND` → 207 if path exists else 404, `MKCOL` → 201, `PUT` → 201, stores bodies in a dict; `GET` on a fake raw base for the commit check)

**Interfaces:**
- Consumes: Task 1 functions; `inputs/<name>.sample.json` from Task 3.
- Produces: CLI
  `stage_out.py --url BASE --name NAME --samples SAMPLES_JSON --record-out PATH --spec SPEC --step STEP --image IMAGE [--param K=V ...] [--definition-file PATH ...] [--git-commit SHA] [--repository URL] [--raw-base URL] [--run-id ID] FILE...`
  - `--repository` default `https://github.com/HEP-FCC/LiveSoftwareTutorials`, `--raw-base` default `https://raw.githubusercontent.com/HEP-FCC/LiveSoftwareTutorials`, `--run-id` default `$REANA_WORKFLOW_UUID` else UTC `YYYYmmddTHHMMSSZ`
  - upload target `<BASE>/<NAME>/<run-id>/`; record uploaded as `<NAME>-ro-crate-metadata.json` next to the files and written to `--record-out`

- [ ] **Step 1: Write the failing tests**
  - `test_publish_writes_record_with_provenance`: files uploaded under `/<name>/<run-id>/`; record `locations == [Location("<BASE>/<name>/<run-id>/", True)]`; `producer(...) == {"repository": ..., "commit": "abc", "spec": "reana.yaml", "parameters": {"key4hep_release": "2026-04-08", ...}}`; `isBasedOn` absent when nothing was staged in.
  - `test_existing_run_dir_refused`: `PROPFIND` returns 207 → exit 1 and no `PUT`/`MKCOL` was received.
  - `test_reproducible_false_without_commit`: no `--git-commit` → `physics(...)["reproducible"] is False`, and a reason string is in the record (`additionalProperty` `reproducibleReason`).
  - `test_reproducible_false_on_mismatch`: raw base serves a different `mumuH.sin` → `reproducible is False`; serving identical bytes → `True`.
  - `test_definition_and_variant`: definition content = the original record's `reaction`, `ecm`, `detector` + `{path: sha256}` of `--definition-file`s + params except `whizard_seed`, `pythia_seed`, `ncpus`, `git_commit`, `stage_out_url`; when that id equals the `samples.json` record's definition id, `relationType` is `IsVariantFormOf` → original identifier, and `IsIdenticalTo` when every file `sha256` also matches; different id → no relation.
  - `test_physics_copied_from_original_record`: `crossSection`, `ecm`, `reaction` equal the original record's.
- [ ] **Step 2: Run** `uv run --python 3.9 --with pytest pytest tests/test_stage_out.py -q`; expected FAIL.
- [ ] **Step 3: Implement** with `urllib.request.Request(method=...)` for `PROPFIND`, `MKCOL` (each path level; 405 means it exists), `PUT`. Token from `S4P_TOKEN`; missing token → exit 1 with a message. Stage-out does not know when the run started, so it records only `end_time` (upload time, UTC ISO 8601) and `agent` from `$REANA_USER` when set; `output_path` is the common parent of the files relative to the workspace.
- [ ] **Step 4: Run** the tests; expected PASS.
- [ ] **Step 5: Add the `stage-out` step** to `reana.yaml` and `reana-c4p.yaml`, after `plots`:
  `mkdir -p records-out && if [ -n "${stage_out_url}" ]; then signal=$$(python3 Analysis/ee/reana/samples.py Analysis/ee/samples.json signal) && python3 Analysis/ee/reana/stage_out.py --url ${stage_out_url} --name $$signal --samples Analysis/ee/samples.json --record-out records-out/$$signal-ro-crate-metadata.json --spec <this spec> --step sim-delphes --image <this step's image> --git-commit "${git_commit}" --param key4hep_release=${key4hep_release} --param whizard_seed=${whizard_seed} --param pythia_seed=${pythia_seed} --definition-file Gen/ee/mumuH.sin --definition-file Gen/ee/mumuH_Hbb.cmd --definition-file Gen/ee/pythia_gen.py --definition-file Sim/ee/solutions/delphes_IDEA_mumuH_baseline.py --definition-file Sim/ee/solutions/delphes_card_IDEA.tcl --definition-file Sim/ee/edm4hep_IDEA.tcl Analysis/ee/inputs/$$signal/*; fi`
  On C4P, the step has the same `compute_backend` settings as the others.
- [ ] **Step 6: Verify** `pytest tests -q`, `./run_local.py --dry-run` (stage-out command substituted, `if` on empty string), `reana-client validate` for both specs as in Task 4.
- [ ] **Step 7: Commit** "Add stage-out data step with rerunnable provenance".

### Task 6: Snakemake migration

**Files:**
- Modify: `workflows/snakemake/rules.smk`, `Snakefile`, `Snakefile-c4p`, `config.yaml`, `reana-snakemake.yaml`, `reana-snakemake-c4p.yaml`

**Interfaces:**
- Consumes: `stage_in.py` CLI.

- [ ] **Step 1: Edit.** `fetch_backgrounds` becomes `stage_in` with wildcard `{sample}` constrained to `BACKGROUNDS`, output `directory(f"{ANA}/inputs/{{sample}}")` and `f"{ANA}/inputs/{{sample}}.sample.json"`, input `samples.json`, `stage_in.py`, `records.py`, the sample's record. New rule `signal_metadata` (input `delphes(SIGNAL)`, output `inputs/<SIGNAL>.sample.json`, `stage_in.py --metadata-only`). `stage1` inputs: `delphes(SIGNAL)` and the background directories; `stage2` inputs add every `.sample.json`. `gen_whizard`/`gen_pythia` get the seed edits from Task 4 with `config["whizard_seed"]`/`config["pythia_seed"]`. `config.yaml`: drop `input_url`, add the four new parameters. `RESOURCES` key `fetch_backgrounds` → `stage_in` (C4P keeps `c4p(1, 2000)`). Specs: input files as in Task 4 (records directory under `inputs.directories`).
- [ ] **Step 2: Verify** `uvx --python 3.11 --with 'setuptools<81' --from reana-client==0.9.6 reana-client validate -f reana-snakemake.yaml` and `-f reana-snakemake-c4p.yaml` → valid; and `uvx --python 3.11 --with 'setuptools<81' --from snakemake==7.32.4 snakemake -s workflows/snakemake/Snakefile --configfile workflows/snakemake/config.yaml -n` from the repo root → dry-run DAG lists one `stage_in` job per background and one `signal_metadata` job.
- [ ] **Step 3: Commit** "Migrate the Snakemake workflow to stage-in".

### Task 7: CWL migration

**Files:**
- Modify: `workflows/cwl/steps/fetch-backgrounds.cwl` → rename to `workflows/cwl/steps/stage-in.cwl`; modify `steps/sim-delphes.cwl`, `steps/stage2.cwl`, `gentoana.cwl`, `gentoana-c4p.cwl`, `gentoana-job.yml`, `reana-cwl.yaml`, `reana-cwl-c4p.yaml`

**Interfaces:**
- Consumes: `stage_in.py` CLI.

- [ ] **Step 1: Edit.**
  - `stage-in.cwl`: inputs `stage_in` (File), `records_py` (File), `records` (Directory), `samples_json`, `samples_py`; `InitialWorkDirRequirement` stages `samples.json` and `records/` in the working directory; runs `stage_in.py samples.json inputs <backgrounds>`; outputs `files` (glob `inputs/*/*`) and `metadata` (glob `inputs/*.sample.json`).
  - `sim-delphes.cwl`: also stages `stage_in.py`, `records.py`, `records/`, runs `--metadata-only` for the signal; new output `metadata` (glob `inputs/*.sample.json`).
  - `stage2.cwl`: new input `sample_metadata: File[]`, each staged as `inputs/<basename>`.
  - `gentoana(-c4p).cwl`: wire `stage-in/metadata` + `sim-delphes/metadata` into `stage2` (`linkMerge: merge_flattened`), replace `fetch_inputs`/`input_url` inputs with `stage_in`, `records_py`, `records`; add `whizard_seed`, `pythia_seed` (type `[int, string]`) wired into the Gen tools, which apply the seed edits from Task 4.
  - `gentoana-job.yml`: matching entries (`records` as `class: Directory`, `location: Analysis/ee/records`); drop `fetch_inputs`, `input_url`; add seeds.
- [ ] **Step 2: Verify** `reana-client validate -f reana-cwl.yaml` and `-f reana-cwl-c4p.yaml` (same `uvx` form) → valid; `uvx --from cwltool==3.1.20210628163208 cwltool --validate workflows/cwl/gentoana.cwl` and `gentoana-c4p.cwl` → valid.
- [ ] **Step 3: Commit** "Migrate the CWL workflow to stage-in".

### Task 8: yadage migration

**Files:**
- Modify: `workflows/yadage/steps.yml`, `steps-c4p.yml`, `workflow.yml`, `workflow-c4p.yml`, `reana-yadage.yaml`, `reana-yadage-c4p.yaml`

- [ ] **Step 1: Edit.** `fetch-backgrounds` → `stage-in`: `python3 ../Analysis/ee/reana/stage_in.py ../Analysis/ee/samples.json inputs $(python3 ../Analysis/ee/reana/samples.py ../Analysis/ee/samples.json backgrounds)`, publishes `samples` (`{workdir}/inputs/*/*`) and `metadata` (`{workdir}/inputs/*.sample.json`). `sim-delphes` also runs `--metadata-only` into `outputs/` and publishes `metadata`. `stage2` takes `metadata` from both stages and hard-links (cp fallback) them into `inputs/`. Seeds in `gen-whizard`/`gen-pythia` as in Task 4, from `init`. Specs: parameters and input files as in Task 4.
- [ ] **Step 2: Verify** `reana-client validate -f reana-yadage.yaml` and `-f reana-yadage-c4p.yaml` → valid.
- [ ] **Step 3: Commit** "Migrate the yadage workflow to stage-in".

### Task 9: Documentation

**Files:**
- Modify: `REANA.md`

- [ ] **Step 1: Edit.** New section "Samples as data records" (record location and format, `samples.json` `record` field, stage-in, the `inputs/<name>.sample.json` contract, writing a record for your own files with `make_record.py`). New section "Publishing and reusing outputs" (`stage_out_url`, `S4P_TOKEN` secret: `reana-client secrets-add --env S4P_TOKEN=…`, `-p git_commit=$(git rev-parse HEAD)`, pointing a `record` at a published record, reproducibility flag, equivalence via sample definitions, DRPHub's future role). Parameters section: remove `input_url`, add the four new ones; Outputs: `records-out/`. Step tables: `fetch-*` → `stage-in`. Local section: `S4P_TOKEN` forwarding.
- [ ] **Step 2: Verify** `grep -rn "input_url\|fetch_inputs" --include='*.yaml' --include='*.yml' --include='*.cwl' --include='*.smk' --include='Snakefile*' --include='*.md' --include='*.py' .` → no hits outside `docs/superpowers/`.
- [ ] **Step 3: Commit** "Document sample records, stage-in and stage-out".

## Not covered here

End-to-end runs on reana.cern.ch and Compute4PUNCH, and a real stage-out against Storage4PUNCH, need CVMFS, REANA access and the real endpoint and token (open question in the spec). After Task 9, the user runs `reana-client run -w gentoana-zh` (default, no stage-out) and, once the endpoint exists, `-p stage_out_url=… -p git_commit=$(git rev-parse HEAD)`.
