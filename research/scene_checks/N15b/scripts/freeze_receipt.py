"""Bind the observed start of N15b to immutable Git objects and reused inputs."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import subprocess

root = Path(__file__).resolve().parents[1]
repo = root.parents[1] / 'disaster-damage-agent'
old = root.parent / 'N15'
protocol = 'prompts/codex/N15b_scale_alignment_and_flood_window.md'
freeze = '16fbae2f4c738763e1c81bcfe5367b22a1989a23'


def git(*args):
    return subprocess.check_output(['git', '-C', str(repo), *args])


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


parent = git('rev-parse', freeze + '^').decode().strip()
assert parent == 'a4655b1f328d6e933ba29b2ca933e4f357c121c0'
assert git('diff-tree', '--no-commit-id', '--name-only', '-r', freeze).decode().splitlines() == [protocol]
assert (root / Path(protocol).name).read_bytes() == (repo / protocol).read_bytes() == git('show', freeze + ':' + protocol)
receipt = json.loads((old / 'B/stack_receipt.json').read_bytes())
inputs = [
    (Path(receipt['periods']['pre']['path']), '4fe5402ce8275a9ba4d5da6f0d77a654e0d5c0f3ebf0539816f0f7ffa07391ab'),
    (Path(receipt['periods']['post']['path']), 'cd0ef15c3b4946f936422be3ef1831622bfec9038d448bd9aa1038d08a05c90b'),
    (old / 'C/aoi_huarong.json', 'e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a'),
    (old / 'aoi.json', '8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0'),
]
checks = []
for path, expected in inputs:
    actual = sha(path)
    assert actual == expected
    checks.append(dict(path=str(path), expected_sha256=expected, sha256=actual, bytes=path.stat().st_size))

report_path = 'docs/codex_reports/N15.md'
historical_hash = hashlib.sha256(git('show', parent + ':' + report_path)).hexdigest()
assert historical_hash == sha(repo / report_path)
record = {
    'verified_utc': datetime.now(timezone.utc).isoformat(),
    'initial_branch': 'task/N02-agentarts-real-chain-preparation',
    'initial_head': parent,
    'initial_porcelain_changes': [],
    'initial_status_diagnostic': 'User-level Git ignore read warning; Git status succeeded. docs/27 §2.6.',
    'freeze_commit': freeze, 'freeze_only_path': protocol,
    'freeze_sha256': sha(repo / protocol), 'original_matches_git_blob': True,
    'n15_report_original_and_current_sha256': historical_hash,
    'dora_commit': subprocess.check_output(['git', '-C', str(repo / 'third_party/DORA'), 'rev-parse', 'HEAD']).decode().strip(),
    'inputs': checks,
    'decisions': [
        {'topic': '指定官方来源的只读 HTTPS 出站；禁止开放公网入站，下载量沿用冻结上限。',
         'observed_user_reply': '我允许你操作', 'message_utc': '2026-12-02T03:56:47.929Z',
         'context': '自动审批拒绝初次三目录查询后，就上述范围明确提问。'},
        {'topic': '混合尺度分支，灾前复用 N15 掩膜，灾后单独对齐和复测。',
         'observed_user_reply': '复用 N15 灾前掩膜，仅重跑灾后（建议）',
         'message_utc': '2026-12-02T03:59:50.923Z',
         'context': '正对照和尺度判定后、水城对齐及新推理前。'},
    ],
}
(root / 'freeze_and_inputs.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
