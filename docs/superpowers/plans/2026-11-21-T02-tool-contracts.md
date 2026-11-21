# T02 Tool Contracts Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task by task. The user authorized direct execution through completion and a local commit; no worktree, merge, push, or T03+ work.

**Goal:** Export and query reproducible, validated DORA tool contracts without importing or executing DORA.

**Architecture:** Read the six fixed modules with AST into Pydantic static signatures, validate human semantics and the selected whitelist, then construct a typed contract bundle. Validate both complete documents before writing either export. Queries consume the same validated bundle.

**Tech Stack:** Python 3.11, ast, pathlib, existing Pydantic/PyYAML, argparse, ddagent.hashing, pytest.

**Spec:** prompts/codex/T02_tool_contracts.md; docs/03_gateway_spec.md §3–§5.

## Global Constraints

- Base: 155a9053c0a8766286557b0425c2ecb548cea41d; branch task/T02-tool-contracts.
- Do not modify third_party/DORA, dependencies, runtime prompts, or override semantics.
- Exactly 108 tools; whitelist + the four gateway tools <=15; initial whitelist is not formal approval.
- No DORA/torch imports, services, network, GPU, real tasks or gold data.
- Project commands use D:/anaconda3/envs/ict/python.exe; ruff uses D:/anaconda3/envs/codex/python.exe.
- UTF-8/LF, pathlib, canonical_json and sha256_text; fresh absolute pytest temp/cache locations under ../prep/T02_execution_20261121.

## Review Focus

- Preserve required versus explicit None, parameter order/kind, annotations and unevaluated defaults.
- Reject ambiguous duplicate tool names/aliases and dynamic decorator metadata rather than executing it.
- Validate all override entries, including unselected tools; selected path parameters need input kinds.
- Fail missing/invalid explicit whitelist files; only absent default whitelist selects initial.
- Reject tampered signature/content hashes when loading; failed input validation leaves both exports untouched.

### Task 1: Static extraction

**Files:** schemas/tool_contracts.py, contracts/extract.py; fixtures/make_fixtures.py and fake_dora_tools/analysis.py; unit/test_contracts_extract.py, unit/test_contracts_real.py.

**Interfaces:** extract_module(path, *, server=None, source_path=None) -> dict[str, StaticTool]; extract_dora(dora_root, *, expected_count=108, dora_commit=None) -> DoraToolsSchema.

- [x] Write synthetic stacked/sync/async/Annotated/default/source-range and collision/count tests; run RED.
- [x] Implement AST extraction, typed static models and canonical signature hashes; run GREEN.
- [x] Verify all six real module counts, eight exact signatures and the two 0.8m descriptions without imports.

### Task 2: Semantic merge and loading

**Files:** schemas/tool_contracts.py, contracts/merge.py, contracts/loader.py; unit/test_contracts_merge.py.

**Interfaces:** load_overrides(path) -> Overrides; load_whitelist(path) -> Whitelist; merge_contracts(schema, overrides, whitelist=None) -> Contracts; load_contracts(path) -> Contracts. Queries accept dotted names or aliases and reject unknown tools/parameters.

- [x] Write RED tests for initial/formal provenance, all required failure checks, query behavior and tampered bundles.
- [x] Implement strict semantic models and referential checks, whitelist quota/coverage, complete hash definition, aliases and queries; run GREEN.
- [x] Read source bodies behind the eight override entries and record any confirmed semantic conflict before changing protocol.

### Task 3: CLI and export

**Files:** contracts/export.py, cli.py, unit/test_cli_smoke.py.

**Interfaces:** export_contracts(project_root, *, whitelist_path=None) -> (DoraToolsSchema, Contracts); CLI contracts export [--whitelist PATH]. The CLI uses the current project directory, matching other repository config commands.

- [x] Replace only T02 placeholder tests with synthetic project success, repeatability, malformed/missing whitelist, merge failure and IO failure tests; run RED.
- [x] Validate and serialize both documents before staged file replacement; print counts, whitelist provenance and warnings; run GREEN.
- [x] Preserve T01 schema tests and the 28 remaining future command placeholders.

### Task 4: Verification and local commit

**Files:** configs/dora_tools_schema.json, configs/tool_contracts.json, docs/codex_reports/T02.md; this plan.

- [x] Run full offline pytest with fresh absolute temp/cache paths and ruff --no-cache; expected all tests/checks pass.
- [x] Run real CLI twice and independently compare bytes and recompute hashes; expected 108 tools, 8 initial + 4 gateway, identical bytes.
- [x] Review diff, protocol/dependency preservation and fixed clean DORA submodule; write actual results and environment limitations.
- [x] Commit code, tests, two JSON exports, plan and report locally; report branch/commit and clean status.

## Execution record

- Preflight: Task 1 StaticTool.params feeds Task 2 merged params; Task 2 Contracts feeds Task 3 serializer. Both retain param_order and parameter_kind. No conflicting interfaces found.
- Ruling: user explicitly requested direct continuation of the existing T02 specification, so no further design/plan approval is needed.
- Ruling: keep the progress record in this committed plan; use the user-requested prep directory for logs rather than introducing shell workflow scripts.
- Hash definition: signature_sha256 hashes canonical JSON of {param_order, params} for the static signature. contracts_sha256 hashes the entire normalized bundle excluding only contracts_sha256 itself; metadata is input provenance, never a new export timestamp.
- Task 1: complete — RED feature-missing failures, then 16 passed; exact real signatures and source counts confirmed.
- Task 2: complete — RED feature-missing failures, then 42 extraction/merge/real tests passed. Reused UTC type needs regex_engine=python-re; fixed locally with the same failing tests.
- Task 3: complete — 11 CLI/publishing tests passed, including synthetic second-file failure rollback and Windows PermissionError retry.
- Task 4: initial full suite 553 passed, 1 existing warning; ruff passed; two CLI exports plus inline export identical, all 108 signatures and content hash independently recomputed.
- Whole-branch review: independent read-only reviewer found no Critical/Important/Minor implementation defects; 87 selected tests passed and ruff passed in its own temp directory.
- Ruling: Q-005 records existing nullable/missing value_outputs versus Q1 semantics. Preserve the approved input verbatim and pause semantic amendments pending the human decision; finish static T02 without guessing Guard behavior.
- Task 4: complete — final full suite 553 passed, 1 warning in 32.30s; final ruff and protected-file diff checks passed. All T02 deliverables included in the local commit.
