"""T13 CLI with installed OpenAI/MCP SDKs on loopback, no provider calls."""

import json
import shutil

import pytest
import yaml

from ddagent.config import load_llm
from tests.integration.test_runner_cli import ROOT, command, fake


@pytest.mark.parametrize("fatal", [False, True])
def test_g0_cli_transport_and_slot_retries_are_separate(gateway_process, fatal):
    g = gateway_process
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    slots = '{"fields":{"area":{"template":"area","classes":[3]}},"unsupported":[]}'
    responses = ([(401, {"error": {"message": "synthetic fatal"}}, {})] if fatal else
                 [(500, {"error": {"message": "synthetic transient"}}, {}),
                  (200, fake.completion(content="not slots"), {}), (200, fake.completion(content=slots), {})])
    with fake.serve(responses) as service:
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": service.url,
            "model": "synthetic", "api_key_env": "SYNTHETIC_CLI_KEY", "retry_backoff_s": [.01, .01, .01]})
        config = g.root / "llm.yaml"
        config.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")
        result = command(g.root, "run", "g0", "--split", "dev", "--run-id", "g0cli", "--limit", "1",
            "--gateway-url", g.url, "--gateway-config", str(g.config), "--paths-config", str(g.root / "paths.yaml"),
            "--llm-config", str(config), env={**g.env, "SYNTHETIC_CLI_KEY": "fabricated-g0-key"})
    assert result.returncode == int(fatal), result.stderr
    outcome = json.loads(result.stdout)
    assert outcome["turns"] == (1 if fatal else 2) and outcome["reason"] == ("aborted" if fatal else "done")
    assert len(service.requests) == (1 if fatal else 3)
    assert all("tools" not in request for request in service.requests)
    assert all(request["messages"] == service.requests[0]["messages"] for request in service.requests)
    path = g.root / "runs_root/g0cli/synthetic_0_task0/a1"
    replay = json.loads((path / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["group"] == "G0" and replay["llm"]["prompt_tokens"] == (None if fatal else 34)
    usage = json.loads((path / "runner/usage.json").read_text(encoding="utf-8"))
    assert usage["coverage"]["http_attempts"] == (1 if fatal else 3)


def test_rgold_diagnostic_cli_and_test_gate(gateway_case):
    from tests.integration.test_rgold import setup
    root = setup(gateway_case)
    args = ["--paths-config", str(root / "paths.yaml"), "--gateway-config", str(root / "gateway.yaml")]
    result = command(root, "run", "rgold", "--split", "dev", "--run-id", "diagnose", "--diagnose-placeholders", *args)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"status": "unique", "selected": "wrapped"}
    diagnosis = json.loads((root / "artifacts/rgold_placeholder_diagnosis.json").read_text(encoding="utf-8"))
    assert diagnosis["scope"] == "dev" and diagnosis["modes"]["wrapped"]["resolved"] == 1
    denied = command(root, "run", "rgold", "--split", "test", "--run-id", "denied", *args)
    assert denied.returncode == 1 and "R-gold failed" in denied.stderr and "Traceback" not in denied.stderr
