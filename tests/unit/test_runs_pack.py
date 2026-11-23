"""Run export snapshots, privacy, archives and filesystem boundaries."""

import hashlib
import json
import os
import tarfile

import pytest

from ddagent.ops import runpack


@pytest.fixture
def case(tmp_path):
    runs = tmp_path / "runs"
    attempt = runs / "synthetic" / "fabricated_task0" / "a1"
    (attempt / "evidence").mkdir(parents=True)
    (attempt / "artifacts/c-0000").mkdir(parents=True)
    (attempt / "session.json").write_text(json.dumps({"run_id": "synthetic", "state": "closed",
        "session": "s-1234567890abcdef", "prompt_tokens": 123, "credentials_sent": False}), encoding="utf-8")
    (attempt / "evidence/index.html").write_text('<a href="https://gateway.invalid/evidence/s-1234567890abcdef?sig=fake-signature&amp;exp=42">evidence</a>', encoding="utf-8")
    (attempt / "artifacts/c-0000/mask.tif").write_bytes(b"synthetic-raster")
    (attempt / "evidence/overlay.png").write_bytes(b"synthetic-png")
    return runs, attempt, tmp_path / "export.tar.gz"


@pytest.mark.parametrize("include", [False, True])
def test_manifest_complete_hashes_rasters_and_no_source_mutation(case, include):
    runs, attempt, output = case
    before = {str(p): p.read_bytes() for p in runs.rglob("*") if p.is_file()}
    manifest = runpack.pack_run(runs, "synthetic", output, include_rasters=include)
    with tarfile.open(output) as archive:
        members = archive.getmembers()
        assert all(m.isfile() and not m.name.startswith("/") and ".." not in m.name.split("/") for m in members)
        saved = json.load(archive.extractfile("synthetic/MANIFEST.json"))
        assert saved == manifest and len(members) == len(manifest["files"]) + 1
        for item in manifest["files"]:
            data = archive.extractfile("synthetic/" + item["path"]).read()
            assert hashlib.sha256(data).hexdigest() == item["sha256"]
            source = runs / "synthetic" / item["path"]
            assert hashlib.sha256(source.read_bytes()).hexdigest() == item["source_sha256"]
            assert b"fake-signature" not in data and b"s-1234567890abcdef" not in data
        assert any(m.name.endswith("mask.tif") for m in members) is include
    assert before == {str(p): p.read_bytes() for p in runs.rglob("*") if p.is_file()}


@pytest.mark.parametrize("state", ["closed", "aborted", "expired", "infra_aborted", "open", "submitted"])
def test_terminal_states_preserved_active_refused(case, state):
    runs, attempt, output = case
    file = attempt / "session.json"
    body = json.loads(file.read_text())
    body["state"] = state
    file.write_text(json.dumps(body), encoding="utf-8")
    if state in {"open", "submitted"}:
        with pytest.raises(ValueError, match="terminal"):
            runpack.pack_run(runs, "synthetic", output)
        assert not output.exists()
    else:
        assert runpack.pack_run(runs, "synthetic", output)["files"]


@pytest.mark.parametrize("name,content", [("env", "fake"), ("private.key", "fake"),
    ("credentials.json", "fake"), ("ordinary.txt", "-----BEGIN PRIVATE KEY-----"),
    ("ordinary.json", '{"api_key":"synthetic-secret"}'),
    ("ordinary.json", '{"authorization":"Basic synthetic-secret"}'),
    ("ordinary.txt", 'Authorization: Digest username="synthetic", nonce="synthetic-nonce", response="synthetic-response"')])
def test_secret_material_refused_without_copying(case, name, content):
    runs, attempt, output = case
    (attempt / "evidence" / name).write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        runpack.pack_run(runs, "synthetic", output)
    assert not output.exists() and not list(output.parent.glob("runpack-*.tmp"))


def test_known_secret_in_binary_refused(case, monkeypatch):
    runs, attempt, output = case
    monkeypatch.setenv("SYNTHETIC_API_KEY", "synthetic-binary-key")
    (attempt / "evidence/overlay.png").write_bytes(b"synthetic-binary-key")
    with pytest.raises(ValueError, match="secret"):
        runpack.pack_run(runs, "synthetic", output)
    assert not output.exists()


def test_source_alias_hardlink_and_output_boundary(case, directory_alias):
    runs, attempt, output = case
    with pytest.raises(ValueError):
        runpack.pack_run(runs, "../synthetic", output)
    with pytest.raises(ValueError, match="input tree"):
        runpack.pack_run(runs, "synthetic", attempt / "export.tar.gz")
    alias = attempt / "linked"
    directory_alias(alias, attempt / "evidence")
    with pytest.raises(ValueError):
        runpack.pack_run(runs, "synthetic", output)
    assert not output.exists()


def test_hardlink_and_existing_output_refused(case):
    runs, attempt, output = case
    output.write_bytes(b"user-existing")
    with pytest.raises(ValueError, match="exists"):
        runpack.pack_run(runs, "synthetic", output)
    assert output.read_bytes() == b"user-existing"
    output.unlink()
    os.link(attempt / "evidence/overlay.png", attempt / "evidence/alias.png")
    with pytest.raises(ValueError):
        runpack.pack_run(runs, "synthetic", output)
    assert not output.exists()


def test_concurrent_tree_mutation_refused(case, monkeypatch):
    runs, attempt, output = case
    addfile = tarfile.TarFile.addfile
    def changed(self, info, *args, **kwargs):
        result = addfile(self, info, *args, **kwargs)
        if info.name.endswith("MANIFEST.json"):
            (attempt / "evidence/added.png").write_bytes(b"concurrent")
        return result
    monkeypatch.setattr(tarfile.TarFile, "addfile", changed)
    with pytest.raises(ValueError, match="changed"):
        runpack.pack_run(runs, "synthetic", output)
    assert not output.exists() and not list(output.parent.glob("runpack-*.tmp"))


@pytest.mark.anyio
@pytest.mark.parametrize("reason", ["done", "aborted", "deadline", "infra_aborted"])
async def test_real_gateway_terminal_audit_is_exportable(gateway_case, monkeypatch, reason):
    from ddagent.gateway.sessions import NewSession
    c = gateway_case
    for name, char in (("DDA_AGENT_TOKEN", "a"), ("DDA_ADMIN_TOKEN", "b"), ("DDA_SIGNING_SECRET", "c")):
        monkeypatch.setenv(name, char * 48)
    await c.bridge.start()
    try:
        s, _ = await c.store.create(NewSession(run_id="actual", task_id="synthetic_0_task0", group="G3"))
        if reason == "done":
            for alias, args in [("seg_building_damage", {"pre_image_path": "@in.pre_image.image_path",
                "post_image_path": "@in.post_image.image_path"}),
                ("ras_area", {"mask_path": "@s0.mask_path", "classes": [3], "pixel_size_m": .3})]:
                assert (await c.executor.handle_call(alias, {"session": s.session, **args}))["status"] == "ok"
            value = c.store.calls[s.session][-1].observation["result"]["area_m2"]
            result = await c.executor.handle_call("task_submit_answer", {"session": s.session,
                "answer": {"area": value}, "evidence": {"area": "@s1.area_m2"}})
            assert result["result"]["verdict"] == "accepted"
        await c.store.close(s.session, reason)
        output = c.paths.runs_root.parent / "actual.tar.gz"
        result = runpack.pack_run(c.paths.runs_root, "actual", output)
        assert any(row["path"].endswith("replay_record.json") for row in result["files"])
        assert output.exists()
    finally:
        await c.bridge.stop()
