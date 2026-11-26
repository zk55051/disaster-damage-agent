"""All T12 command routes through real subprocess CLI and loopback services."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from ddagent.cli import build_parser
from ddagent.config import load_llm

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("cli_fake_openai", ROOT / "tests/helpers/openai_synthetic.py")
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)


def command(root, *args, env=None):
    return subprocess.run([sys.executable, "-B", "-m", "ddagent", *args], cwd=root,
        env={**os.environ, **(env or {}), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, encoding="utf-8", timeout=60)


@pytest.mark.parametrize("args,group", [
    (["admin", "close", "--session", "s-0123456789abcdef", "--reason", "done"], "admin"),
    (["prompt", "render", "--session", "s-0123456789abcdef"], "prompt"),
    (["admin", "new-session", "--group", "G2", "--run-id", "run", "--task-id",
      "synthetic_0_task0", "--split", "dev"], "admin"),
    (["run", "local", "--group", "G2", "--run-id", "run", "--split", "dev"], "run"),
])
def test_group_argument_never_overwrites_command_route(args, group):
    parsed = build_parser().parse_args(args)
    assert parsed.group == group
    if group == "run":
        assert parsed.concurrency == 1 and parsed.group_option == "G2"


def test_admin_new_prompt_render_close_real_cli(gateway_process):
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    common = ["--gateway-url", g.url, "--gateway-config", str(g.config),
              "--paths-config", str(g.root / "paths.yaml")]
    new = command(g.root, "admin", "new-session", "--group", "G2", "--split", "dev",
                  "--run-id", "cliadmin", "--task-id", "synthetic_0_task0", *common, env=g.env)
    assert new.returncode == 0, new.stderr
    info = json.loads(new.stdout)
    rendered = command(g.root, "prompt", "render", "--session", info["session"], *common, env=g.env)
    assert rendered.returncode == 0, rendered.stderr
    assert f'"session": "{info["session"]}"' in rendered.stdout
    assert "Question: Estimate synthetic destroyed area." in rendered.stdout
    assert "{{SESSION}}" not in rendered.stdout
    closed = command(g.root, "admin", "close", "--session", info["session"], "--reason", "aborted", *common, env=g.env)
    assert closed.returncode == 0, closed.stderr
    assert json.loads(closed.stdout)["state"] == "aborted"


def test_local_cli_real_sdk_to_real_mcp_fallback(gateway_process):
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    with fake.serve([(200, fake.completion(content='<Answer>{"area":7}</Answer>'), {})]) as service:
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": service.url,
            "model": "synthetic", "api_key_env": "SYNTHETIC_CLI_KEY"})
        config = g.root / "llm.yaml"
        config.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")
        result = command(g.root, "run", "local", "--group", "G2", "--split", "dev", "--run-id", "clilocal",
            "--limit", "1", "--task-ids", "synthetic_0_task0", "--gateway-url", g.url,
            "--gateway-config", str(g.config), "--paths-config", str(g.root / "paths.yaml"),
            "--llm-config", str(config), env={**g.env, "SYNTHETIC_CLI_KEY": "fabricated-cli-key"})
    assert result.returncode == 0, result.stderr
    outcome = json.loads(result.stdout)
    assert outcome["state"] == "closed" and outcome["turns"] == 1
    directory = g.root / "runs_root/clilocal/synthetic_0_task0/a1"
    replay = json.loads((directory / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["final"]["answer"] == {"area": 7} and replay["llm"]["prompt_tokens"] == 17
    request = service.requests[0]
    assert len(request["messages"]) == 1 and request["messages"][0]["role"] == "user"
    assert "parallel_tool_calls" not in request
    assert len(request["tools"]) == 11 and all(t["type"] == "function" for t in request["tools"])


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
def test_thinking_history_roundtrip_actual_sdk_and_gateway(gateway_process, group):
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    reasoning = ["  synthetic plan\nfabricated-cli-key\n", "", "synthetic final reasoning"]

    def action(turn):
        def respond(payload):
            assistants = [m for m in payload["messages"] if m["role"] == "assistant"]
            assert [m["reasoning_content"] for m in assistants] == reasoning[:turn]
            assert payload["thinking"] == {"type": "enabled"}
            if turn < 2:
                session = re.search(r'"session": "(s-[0-9a-f]{16})"', payload["messages"][0]["content"])[1]
                calls = [{"id": f"synthetic-{turn}", "type": "function", "function": {
                    "name": "calc_div", "arguments": json.dumps({"session": session, "a": 1, "b": 2})}}]
                body = fake.completion(content=None, tool_calls=calls)
            else:
                body = fake.completion(content='<Answer>{"area":7}</Answer>')
            body["choices"][0]["message"]["reasoning_content"] = reasoning[turn]
            return 200, body, {}
        return respond

    with fake.serve([action(turn) for turn in range(3)]) as service:
        config = g.root / "llm.yaml"
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
            "base_url": service.url, "model": "synthetic", "api_key_env": "SYNTHETIC_CLI_KEY",
            "extra_body": {"thinking": {"type": "enabled"}}})
        config.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")
        result = command(g.root, "run", "local", "--group", group, "--split", "dev", "--run-id", "thinking",
            "--task-ids", "synthetic_0_task0", "--gateway-url", g.url, "--gateway-config", str(g.config),
            "--paths-config", str(g.root / "paths.yaml"), "--llm-config", str(config),
            env={**g.env, "SYNTHETIC_CLI_KEY": "fabricated-cli-key"})
    assert result.returncode == 0, result.stderr
    outcome = json.loads(result.stdout)
    assert outcome["turns"] == 3 and outcome["state"] == "closed"
    assert len(service.requests) == 3
    directory = g.root / "runs_root/thinking/synthetic_0_task0/a1/runner"
    messages = json.loads((directory / "messages.json").read_text(encoding="utf-8"))
    assert [m["reasoning_content"] for m in messages if m["role"] == "assistant"] == [
        reasoning[0].replace("fabricated-cli-key", "[redacted]"), "", reasoning[2]]
    assert all("reasoning_content" not in m for m in messages if m["role"] != "assistant")
    assert all("fabricated-cli-key" not in p.read_text(encoding="utf-8") for p in directory.iterdir())


def test_concurrency_denied_before_credentials_or_clients(tmp_path):
    result = command(tmp_path, "run", "local", "--group", "G2", "--split", "dev",
                     "--run-id", "parallel", "--concurrency", "2")
    assert result.returncode == 1 and "05 §3" in result.stderr and "R-gold" in result.stderr


def test_test_split_prereg_gate_before_clients_in_new_synthetic_git(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.verify import verify
    root = synthetic_project
    args = ["run", "local", "--group", "G2", "--split", "test", "--run-id", "gate"]
    failed = command(root, *args)
    assert failed.returncode == 1 and "prereg verify failed" in failed.stderr
    freeze(root, stage=1)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Synthetic", "-c",
                    "user.email=synthetic@example.invalid", "commit", "-m", "synthetic stage1"],
                   check=True, capture_output=True)
    freeze(root, stage=2)
    assert verify(root)["ok"]
    # Successful verify progresses to configuration/authentication. No real
    # test manifest, provider, credentials, or gateway is consulted here.
    passed_gate = command(root, *args, env={"DDA_ADMIN_TOKEN": ""})
    assert passed_gate.returncode == 1 and "prereg verify failed" not in passed_gate.stderr
    assert "check configuration" in passed_gate.stderr
    path = root / "configs/llm.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("max_tokens: 4096", "max_tokens: 4097"), encoding="utf-8")
    changed = command(root, *args)
    assert changed.returncode == 1 and "prereg verify failed" in changed.stderr



def test_local_cli_sdk_batches_and_submission_stop(gateway_process):
    import re
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    def first(request):
        token = re.search(r'"session": "(s-[0-9a-f]{16})"', request["messages"][0]["content"])[1]
        def call(name, args, id):
            return {"id": id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
        body = fake.completion(content=None, tool_calls=[
            call("seg_building_damage", {"session": token, "pre_image_path": "@in.pre_image.image_path",
                                        "post_image_path": "@in.post_image.image_path"}, "seg"),
            call("ras_area", {"session": token, "mask_path": "@s0.mask_path", "pixel_size_m": .3, "classes": [3]}, "area")])
        return 200, body, {}
    def second(request):
        messages = request["messages"]
        token = re.search(r'"session": "(s-[0-9a-f]{16})"', messages[0]["content"])[1]
        assert [m.get("tool_call_id") for m in messages if m["role"] == "tool"] == ["seg", "area"]
        value = json.loads(messages[-1]["content"])["result"]["area_m2"]
        calls = [{"id": id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
                 for id, name, args in [
                     ("submit", "task_submit_answer", {"session": token, "answer": {"area": value},
                                                        "evidence": {"area": "@s1.area_m2"}}),
                     ("extra", "calc_div", {"session": token, "a": 1, "b": 2})]]
        return 200, fake.completion(content=None, tool_calls=calls), {}
    with fake.serve([first, second]) as service:
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": service.url,
            "model": "synthetic", "api_key_env": "SYNTHETIC_CLI_KEY"})
        config = g.root / "llm.yaml"
        config.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")
        result = command(g.root, "run", "local", "--group", "G2", "--split", "dev", "--run-id", "clibatch",
            "--task-ids", "synthetic_0_task0", "--gateway-url", g.url, "--gateway-config", str(g.config),
            "--paths-config", str(g.root / "paths.yaml"), "--llm-config", str(config),
            env={**g.env, "SYNTHETIC_CLI_KEY": "fabricated-cli-key"})
    assert result.returncode == 0, result.stderr
    assert len(service.requests) == 2 and json.loads(result.stdout)["turns"] == 2
    path = g.root / "runs_root/clibatch/synthetic_0_task0/a1"
    messages = json.loads((path / "runner/messages.json").read_text(encoding="utf-8"))
    assert json.loads(messages[-1]["content"])["error"]["code"] == "E-11"
    replay = json.loads((path / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["final"]["submitted_by"] == "agent" and replay["llm"]["prompt_tokens"] == 34
    assert not (path / "fallback.json").exists()



@pytest.mark.parametrize("status", [400, 401])
def test_fatal_http_error_is_one_request_and_nonzero_cli_exit(gateway_process, status):
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    with fake.serve([(status, {"error": {"message": "synthetic fatal request"}}, {})]) as service:
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": service.url,
            "model": "synthetic", "api_key_env": "SYNTHETIC_CLI_KEY"})
        config = g.root / "llm.yaml"
        config.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")
        result = command(g.root, "run", "local", "--group", "G2", "--split", "dev",
            "--run-id", "fatal", "--limit", "1", "--gateway-url", g.url, "--gateway-config", str(g.config),
            "--paths-config", str(g.root / "paths.yaml"), "--llm-config", str(config),
            env={**g.env, "SYNTHETIC_CLI_KEY": "fabricated-cli-key"})
    assert result.returncode == 1, result.stderr
    assert len(service.requests) == 1 and json.loads(result.stdout)["reason"] == "aborted"
    path = g.root / "runs_root/fatal/synthetic_0_task0/a1"
    replay = json.loads((path / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["close_reason"] == "aborted" and replay["final"]["answer"] == {}
    assert replay["llm"]["prompt_tokens"] is None
    assert len((g.root / "runs_root/fatal/index.jsonl").read_text(encoding="utf-8").splitlines()) == 1
