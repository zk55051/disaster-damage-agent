"""Protocol snapshots, with explicit field selection; never import/read gold."""

import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from ddagent.config import PathsConfig, load_gateway, load_llm, load_paths
from ddagent.hashing import canonical_json, sha256_text
from ddagent.hashing import sha256_file_uncached as sha256_file

AUDIT_DOCS = ("docs/04_eval_spec.md", "docs/05_experiments.md")
PROTOCOL_FILES = ("configs/tool_contracts.json", "configs/tool_whitelist.json", "configs/exp_plan_1126.yaml")
INFRA_POLICY = (
    "Agent/tool/LLM-content failures: record, no rerun. Infrastructure failures (gateway/host crash, "
    "LLM API 5xx or connection failure after retries, disk full): infra_aborted; one rerun as a2. "
    "Keep both attempts and report counts by group; a2 failure counts as failure. Resume skips only closed "
    "sessions; interrupted open sessions become infra_aborted. Shuffle tasks per repetition and interleave groups."
)


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=30)
    if result.returncode:
        raise ValueError("Git prerequisite failed")
    return result.stdout.strip()


def project_paths(root: Path, config: str | Path = "configs/paths.yaml") -> PathsConfig:
    location = Path(config)
    paths = load_paths(location if location.is_absolute() else root / location)
    return paths.model_copy(update={key: (value if value.is_absolute() else root / value).resolve()
                                    for key, value in paths.__dict__.items()})


def code_snapshot(root: Path) -> dict:
    files = set()
    for directory in ("src", "patches"):
        parent = root / directory
        if parent.exists():
            files.update(p for p in parent.rglob("*") if p.is_file()
                         and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"))
    if (root / "pyproject.toml").exists():
        files.add(root / "pyproject.toml")
    hashes = {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(files)}
    dora = root / "third_party/DORA"
    return {"files": hashes, "dora_gitlink": git(root, "ls-files", "--stage", "third_party/DORA"),
            "dora_head": git(dora, "rev-parse", "HEAD") if dora.exists() else None,
            "dora_dirty": bool(git(dora, "status", "--porcelain")) if dora.exists() else False}


def protocol_snapshot(root: Path) -> dict:
    root = root.resolve()
    gateway = load_gateway(root / "configs/gateway.yaml")
    llm = load_llm(root / "configs/llm.yaml")
    if (gateway.budgets.answer_retries != 2 or gateway.budgets.session_deadline_s != 720
            or llm.max_llm_turns != 25):
        raise ValueError("configured budgets conflict with stage 1 constants")
    gateway_protocol = {key: getattr(gateway, key).model_dump(mode="json")
                        for key in ("profiles", "group_profiles", "budgets")}
    llm_protocol = {key: getattr(llm, key) for key in
                    ("model", "model_version_note", "temperature", "max_tokens", "max_retries")}
    host = urlsplit(llm.base_url).hostname
    if not host:
        raise ValueError("LLM base_url requires a hostname")
    llm_protocol["base_url_host"] = host
    prompts = sorted(p for p in (root / "prompts/runtime").rglob("*") if p.is_file())
    if not prompts:
        raise ValueError("runtime prompts missing")
    files = [root / p for p in PROTOCOL_FILES]
    configured = gateway.contracts if gateway.contracts.is_absolute() else root / gateway.contracts
    # Preserve the legacy snapshot shape. Expanded bundles must freeze the
    # actual selected, project-contained files, not the old default filenames.
    if json.loads(configured.read_text(encoding="utf-8")).get("version") == 2:
        from ddagent.contracts.loader import load_contracts
        from ddagent.contracts.merge import load_whitelist

        selected = load_contracts(configured)
        whitelist = gateway.whitelist if gateway.whitelist.is_absolute() else root / gateway.whitelist
        try:
            configured = configured.resolve(strict=True)
            whitelist = whitelist.resolve(strict=True)
            configured.relative_to(root.resolve())
            whitelist.relative_to(root.resolve())
        except (OSError, ValueError):
            raise ValueError("v2 protocol files must be inside the project") from None
        if selected.whitelist_source != "formal" or load_whitelist(whitelist) != selected.whitelist:
            raise ValueError("v2 freeze requires the matching formal whitelist")
        files = [configured, whitelist, root / "configs/exp_plan_1126.yaml"]
    files += prompts
    return {"file_sha256": {p.relative_to(root).as_posix(): sha256_file(p) for p in files},
            "gateway_protocol": gateway_protocol, "llm_protocol": llm_protocol,
            "gateway_sha256": sha256_text(canonical_json(gateway_protocol)),
            "llm_sha256": sha256_text(canonical_json(llm_protocol))}
