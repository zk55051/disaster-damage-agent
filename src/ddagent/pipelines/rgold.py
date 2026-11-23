"""Isolated evaluation-side replay; gold never enters an Agent process."""

import copy
import json
import math
import re
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import anyio

from ddagent.config import load_gateway
from ddagent.contracts.loader import load_contracts
from ddagent.data.gold import iter_gold_tasks
from ddagent.data.io import read_json
from ddagent.data.roots import MARKER, verify_public_root
from ddagent.data.task_identity import project_task_id, select_task_records
from ddagent.dora_bridge.paths import unaliased_child
from ddagent.eval.dora_compat import normalize_tool_name
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.gateway.submission import submit
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ids import validate_run_id
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import project_paths
from ddagent.prereg.verify import verify
from ddagent.schemas.public_task import PublicTask
from ddagent.timeutil import utc_now_iso

PLACEHOLDER = re.compile(r"<([^<>]+)>\s+from\s+trajectory\[(\d+)\]\.obs\Z")
CHECKS = ["S0", *[f"P{i}" for i in range(1, 9)], *[f"Q{i}" for i in range(1, 6)],
          *[f"A{i}" for i in range(1, 4)]]


class ReplayResolutionError(ValueError):
    """No proven input/output source; never guess by basename."""


def walk(value, path=()):
    yield path, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, (*path, key))
    elif isinstance(value, list):
        for key, child in enumerate(value):
            yield from walk(child, (*path, key))


def at(value, path):
    for key in path:
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def observation(value):
    """Decode synthetic/direct obs and DORA's MCP text-content JSON obs."""
    if isinstance(value, dict):
        if (set(value) == {"text"} or (set(value) == {"type", "text"} and value.get("type") == "text")) and isinstance(value["text"], str):
            return observation(json.loads(value["text"]))
        return value
    if isinstance(value, str):
        return observation(json.loads(value))
    if isinstance(value, list):
        decoded = [observation(v) for v in value]
        if len(decoded) == 1:
            return decoded[0]
        merged = {}
        for item in decoded:
            for key, child in item.items():
                if key in merged and merged[key] != child:
                    raise ReplayResolutionError("conflicting observation content")
                merged[key] = child
        return merged
    if value is None:
        return {}
    raise ReplayResolutionError("observation is not a JSON object")


@dataclass
class GoldStep:
    tool: str
    args: dict
    obs: dict
    wrapped: int


def steps_of(trajectory: list) -> list[GoldStep]:
    result, counter = [], 0

    def first_executable(nodes):
        for node in nodes:
            name = normalize_tool_name(node.get("call") or node.get("name"))
            if name not in {"tool.loop", "tool.reduce"}:
                return node
            args = node.get("args", node.get("inputs", {}))
            body = args.get("calls") if isinstance(args, dict) else None
            if isinstance(body, list) and (first := first_executable(body)) is not None:
                return first
        return None

    def visit(nodes):
        nonlocal counter
        if not isinstance(nodes, list):
            raise ReplayResolutionError("trajectory must be a list")
        for position, node in enumerate(nodes):
            wrapped, counter = counter, counter + 1
            name = normalize_tool_name(node.get("call") or node.get("name"))
            args = node.get("args", node.get("inputs", {}))
            if not name or not isinstance(args, dict):
                raise ReplayResolutionError("invalid trajectory call")
            nested = args.get("calls")
            if name in {"tool.loop", "tool.reduce"}:
                if nested is None:
                    # Pinned evaluation.py L663–686 describes wrappers followed
                    # by expanded sibling calls. No executable nested body.
                    if not any(normalize_tool_name(n.get("call") or n.get("name")) not in {"tool.loop", "tool.reduce"}
                               for n in nodes[position + 1:]):
                        raise ReplayResolutionError("wrapper has no executable body")
                elif not isinstance(nested, list) or not nested:
                    raise ReplayResolutionError("wrapper requires nonempty calls")
                elif position + 1 < len(nodes):
                    # A nested body also appearing as following expanded calls
                    # is ambiguous without source metadata. Never run both or
                    # globally deduplicate (legitimate repeated calls survive).
                    first = first_executable(nested)
                    following = first_executable(nodes[position + 1:])
                    if (first is not None and following is not None and
                            normalize_tool_name(first.get("call") or first.get("name")) ==
                            normalize_tool_name(following.get("call") or following.get("name")) and
                            ("obs" not in first or first.get("args", first.get("inputs", {})) ==
                             following.get("args", following.get("inputs", {})))):
                        raise ReplayResolutionError("mixed nested and expanded wrapper representation")
            else:
                result.append(GoldStep(name, args, observation(node.get("obs")), wrapped))
            if nested is not None:
                visit(nested)
    visit(trajectory)
    return result


def placeholder_source(value: str, current: int, steps: list[GoldStep], mode: str):
    match = PLACEHOLDER.fullmatch(value)
    if match is None:
        raise ReplayResolutionError("malformed placeholder")
    index = int(match[2])
    target = (index if mode == "expanded" else
              next((i for i, step in enumerate(steps) if step.wrapped == index), -1))
    if target < 0 or target >= current:
        raise ReplayResolutionError("placeholder must reference an earlier executed step")
    path = tuple(match[1].split("."))
    try:
        at(steps[target].obs, path)
    except (KeyError, IndexError, TypeError, ValueError):
        raise ReplayResolutionError("placeholder key missing") from None
    return target, path


def diagnose(cases: dict[str, dict]) -> dict:
    """Q004 is unknown until REAL dev evidence. Both counters are zero-based;
    wrapped is preorder including tool.loop/reduce; expanded skips wrappers.
    An equivalent interpretation must name the SAME producer/key, even if two
    gold outputs happen to contain equal values (real outputs can differ).
    """
    modes = {name: {"resolved": 0, "failed": 0} for name in ("wrapped", "expanded")}
    bindings = {name: [] for name in modes}
    details = []
    for task_id, task in sorted(cases.items()):
        try:
            steps = steps_of(task["trajectory"])
        except ReplayResolutionError:
            return {"version": 1, "scope": "dev", "index_base": 0,
                    "wrapped_definition": "preorder including loop/reduce wrappers",
                    "modes": modes, "status": "structural_ambiguity", "selected": None,
                    "blocked_task_id": task_id, "details": details}
        for current, step in enumerate(steps):
            for arg_path, value in walk(step.args):
                if not isinstance(value, str) or "from trajectory[" not in value:
                    continue
                detail = {"task_id": task_id, "expanded_step": current, "argument_path": list(arg_path),
                          "interpretations": {}}
                for mode, counts in modes.items():
                    try:
                        target, key = placeholder_source(value, current, steps, mode)
                        counts["resolved"] += 1
                        bindings[mode].append((task_id, current, arg_path, target, key))
                        detail["interpretations"][mode] = {"resolved": True, "producer_step": target,
                                                           "key_path": list(key)}
                    except ReplayResolutionError:
                        counts["failed"] += 1
                        detail["interpretations"][mode] = {"resolved": False}
                details.append(detail)
    valid = [name for name, counts in modes.items() if counts["failed"] == 0]
    selected, status = None, "unresolved"
    if len(valid) == 1:
        selected, status = valid[0], "unique"
    elif len(valid) == 2:
        if bindings["wrapped"] == bindings["expanded"]:
            selected, status = "expanded", "equivalent"
        else:
            status = "ambiguous"
    return {"version": 1, "scope": "dev", "index_base": 0,
            "wrapped_definition": "preorder including loop/reduce wrappers",
            "modes": modes, "status": status, "selected": selected, "details": details}


def equal(value, gold):
    if isinstance(gold, bool):
        return type(value) is bool and value == gold
    if type(gold) in {int, float}:
        return (type(value) in {int, float} and math.isfinite(value) and math.isfinite(gold)
                and abs(value - gold) <= 1e-9 * (abs(gold) or 1))
    if isinstance(gold, dict):
        return isinstance(value, dict) and value.keys() == gold.keys() and all(equal(value[k], v) for k, v in gold.items())
    if isinstance(gold, list):
        return isinstance(value, list) and len(value) == len(gold) and all(equal(v, g) for v, g in zip(value, gold, strict=True))
    return type(value) is type(gold) and value == gold


def map_answer(task: dict, steps: list[GoldStep], actual: dict[int, dict], public_fields: dict,
               call_steps: dict[int, int]) -> tuple[dict, dict, list[dict]]:
    answer, evidence, unmapped = {}, {}, []
    final = task.get("final_answer") or {}
    for field in public_fields:
        matches = [(i, path) for i, step in enumerate(steps) for path, value in walk(step.obs)
                   if field in final and equal(value, final[field])]
        answer[field] = None
        reason = "unmapped"
        if matches:
            index, path = matches[-1]  # 04 §6: latest step, deterministic JSON traversal within it.
            if index in actual:
                try:
                    answer[field] = copy.deepcopy(at(actual[index], path))
                    evidence[field] = "@s" + str(call_steps[index]) + "." + ".".join(map(str, path))
                    continue
                except (KeyError, IndexError, TypeError, ValueError):
                    reason = "missing_output_field"
            else:
                reason = "not_replayed"
        evidence[field] = "reason:" + reason
        unmapped.append({"field": field, "reason": reason})
    return answer, evidence, unmapped


class Resolver:
    def __init__(self, public: PublicTask, data_public: Path, steps: list[GoldStep], mode: str):
        self.steps, self.mode = steps, mode
        self.sources: dict[str, set[str]] = {}
        self.actual: dict[int, dict] = {}
        for handle, ref in public.input_handles.items():
            self.add(ref.rel_path, handle)
            self.add(str(data_public / "images" / ref.rel_path), handle)

    def add(self, path, handle):
        if isinstance(path, str) and isinstance(handle, str):
            self.sources.setdefault(path.replace("\\", "/"), set()).add(handle)

    def string(self, value: str) -> str:
        sources = self.sources.get(value.replace("\\", "/"), set())
        if len(sources) > 1:
            raise ReplayResolutionError("ambiguous full path provenance")
        return next(iter(sources)) if sources else value

    def resolve(self, value, current: int, *, path_parameter=False):
        if isinstance(value, dict):
            return {key: self.resolve(v, current, path_parameter=path_parameter) for key, v in value.items()}
        if isinstance(value, list):
            return [self.resolve(v, current, path_parameter=path_parameter) for v in value]
        if isinstance(value, str):
            if "from trajectory[" in value:
                index, path = placeholder_source(value, current, self.steps, self.mode)
                try:
                    value = copy.deepcopy(at(self.actual[index], path))
                except (KeyError, IndexError, TypeError, ValueError):
                    raise ReplayResolutionError("placeholder output unavailable") from None
                # The value is from the real current replay, never gold obs.
                if path_parameter and (not isinstance(value, str) or not value.startswith(("@in.", "@s"))):
                    raise ReplayResolutionError("placeholder is not a proven path handle")
                return value
            resolved = self.string(value)
            if path_parameter and not resolved.startswith(("@in.", "@s")):
                raise ReplayResolutionError("unproven path argument")
            return resolved
        return value

    def record(self, index: int, actual: dict):
        self.actual[index] = actual
        for path, gold_value in walk(self.steps[index].obs):
            try:
                value = at(actual, path)
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if isinstance(value, str) and value.startswith("@s"):
                self.add(gold_value, value)


def load_cases(root: Path, paths, split: str, task_ids: list[str] | None = None, limit: int | None = None):
    if split not in {"dev", "test"} or (limit is not None and limit < 1):
        raise ValueError("invalid split or limit")
    if split == "test" and not verify(root, paths_config=paths.config_file, require_stage2=False,
        preregistration=getattr(paths, "selected_preregistration", None))["ok"]:
        raise ValueError("R-gold test requires preregistration stage 1")
    partition = read_json(paths.event_split)
    if set(partition["dev_events"]) & set(partition["test_events"]):
        raise ValueError("events overlap")
    available = partition[f"{split}_task_ids"]
    ids = task_ids if task_ids is not None else available
    if not ids or len(ids) != len(set(ids)) or set(ids) - set(available):
        raise ValueError("tasks must be unique members of the frozen split")
    if split == "dev" and set(ids) & set(partition.get("test_task_ids_all", partition["test_task_ids"])):
        raise ValueError("development selection overlaps heldout tasks")
    ids = ids[:limit] if limit else ids
    records, source_hashes = {}, {}
    for source, sample, index, task in iter_gold_tasks(paths.data_full):
        records[project_task_id(source.stem, sample['sample_id'], index)] = (source, task)
    selected = select_task_records(records, ids)
    cases = {identifier: row[1] for identifier, row in selected.items()}
    for source, _ in selected.values():
        source_hashes[source.name] = sha256_file_uncached(source)
    manifests = {task_id: sha256_file_uncached(disk.child(paths.public_tasks, split, task_id + ".json")) for task_id in ids}
    identity = {"split": split, "task_ids_sha256": sha256_text(canonical_json(ids)),
                "event_split_sha256": sha256_file_uncached(paths.event_split),
                "gold_source_sha256": source_hashes, "public_manifest_sha256": manifests}
    return {task_id: cases[task_id] for task_id in ids}, identity


async def run_rgold(split: str, run_id: str, warm_cache: bool, *, project_root: Path | None = None,
                    paths_config: str | Path = "configs/paths.yaml", gateway_config: str | Path = "configs/gateway.yaml",
                    diagnose_placeholders: bool = False, task_ids: list[str] | None = None,
                    limit: int | None = None, bridge_factory=None, preregistration=None) -> dict:
    """Called in its own CLI evaluation process; injected bridges are synthetic tests only."""
    root = (project_root or Path.cwd()).resolve()
    validate_run_id(run_id)
    if diagnose_placeholders and split != "dev":
        raise ValueError("placeholder diagnosis is development-only")
    paths = project_paths(root, paths_config)
    # Keep a config location out of the frozen PathsConfig model.
    from types import SimpleNamespace
    loading = SimpleNamespace(**paths.__dict__, config_file=paths_config, selected_preregistration=preregistration)
    cases, identity = await anyio.to_thread.run_sync(partial(load_cases, root, loading, split, task_ids, limit))
    diagnosis_path = disk.child(paths.artifacts, "rgold_placeholder_diagnosis.json")
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    if split == "dev":
        diagnosis = await anyio.to_thread.run_sync(diagnose, cases)
        diagnosis.update(identity=identity, generated_at=utc_now_iso())
        await anyio.to_thread.run_sync(disk.write_json, diagnosis_path, diagnosis)
    else:
        # Heldout data never chooses a convention. Revalidate the dev diagnosis
        # against its exact source/public identities before replaying test.
        diagnosis = read_json(diagnosis_path)
        dev_cases, dev_identity = await anyio.to_thread.run_sync(partial(load_cases, root, loading, "dev"))
        expected = diagnose(dev_cases)
        if diagnosis.get("identity") != dev_identity or expected != {key: diagnosis.get(key) for key in expected}:
            raise ValueError("missing or stale development diagnosis")
    if diagnose_placeholders:
        return diagnosis
    mode = diagnosis.get("selected")
    if mode not in {"wrapped", "expanded"} or diagnosis.get("status") not in {"unique", "equivalent"}:
        raise ReplayResolutionError("Q004 unresolved or ambiguous; inspect dev diagnosis and register OPEN_QUESTIONS")
    config = load_gateway(root / gateway_config)
    config = config.model_copy(deep=True)
    config.paths_config = Path(paths_config) if Path(paths_config).is_absolute() else root / paths_config
    config.contracts = root / config.contracts
    config.cache.enabled = bool(warm_cache and config.cache.enabled)
    if config.group_profiles.RGOLD != "replay":
        raise ValueError("RGOLD must use replay profile")
    # Own attempt tree and bridge scratch; only cache_root is shared. The bridge
    # always receives data_public, which must contain resources only.
    replay_paths = paths.model_copy(update={"runs_root": disk.child(paths.eval_root, "rgold_runs"),
        "bridge_tmp": disk.child(paths.eval_root, "rgold_bridge", run_id)})
    if (paths.data_public / "tasks").exists():
        raise ValueError("data_public contains tasks")
    await anyio.to_thread.run_sync(verify_public_root, paths.data_public)
    for name in ("runs_root", "bridge_tmp", "cache_root", "data_public"):
        candidate = getattr(replay_paths, name).resolve()
        if any(candidate == p.resolve() or candidate.is_relative_to(p.resolve()) for p in (paths.data_full, paths.gold_root)):
            raise ValueError("replay resources overlap gold roots")
    contracts = load_contracts(config.contracts)
    store = SessionStore(config, replay_paths, project_root=root, internal_replay=True)
    await anyio.to_thread.run_sync(store.load)
    if bridge_factory is None:
        from ddagent.dora_bridge.stdio_bridge import StdioBridge
        bridge = StdioBridge(replay_paths.bridge_tmp, replay_paths.data_public, contracts=contracts,
            mode=config.bridge.mode, servers=config.bridge.servers, cuda_visible_devices=config.bridge.cuda_visible_devices)
    else:
        bridge = bridge_factory(replay_paths)
    executor = Executor(config, contracts, store, bridge, internal_replay=True)
    await anyio.to_thread.run_sync(executor.cache.load_index)
    before = set(executor.cache.index)
    unmapped, shadow = [], dict.fromkeys(CHECKS, 0)
    successes = hits = perception_calls = verified_calls = 0
    used_keys = set()
    summary = {"version": 1, "run_id": run_id, "identity": identity, "n_tasks": len(cases),
               "warm_cache_requested": warm_cache, "placeholder_mode": mode,
               "cache_root_identity": sha256_text(str(paths.cache_root)),
               "data_public_manifest_sha256": sha256_file_uncached(unaliased_child(paths.data_public, MARKER)),
               "dora_commit": contracts.dora_commit, "contracts_sha256": sha256_file_uncached(config.contracts)}
    try:
        await bridge.start()
        for task_id, task in cases.items():
            state, _ = await store.create(NewSession(run_id=run_id, task_id=task_id, split=split, group="RGOLD", client="rgold",
                                                    preregistration=str(preregistration) if preregistration else None))
            close_reason, task_ok = "done", True
            try:
                public = store.task(state)
                steps = steps_of(task["trajectory"])
                resolver, call_steps = Resolver(public, paths.data_public, steps, mode), {}
                for index, step in enumerate(steps):
                    tool = contracts.tools.get(step.tool)
                    if tool is None:
                        task_ok = False
                        break
                    try:
                        args = {key: resolver.resolve(value, index, path_parameter=key in contracts.path_params(step.tool))
                                for key, value in step.args.items()}
                    except ReplayResolutionError:
                        task_ok = False
                        break
                    obs = await executor.handle_call(tool.alias, {"session": state.session, **args})
                    if obs["status"] != "ok":
                        task_ok = False
                        break
                    resolver.record(index, obs["result"])
                    call_steps[index] = obs["step"]
                answer, refs, missing = map_answer(task, steps, resolver.actual, public.answer_fields, call_steps)
                unmapped.extend({"task_id": task_id, **entry} for entry in missing)
                if state.state == "open":
                    # Same admin fallback operation, called directly under the
                    # store lock; no public admin/raw-path privilege is added.
                    async with store.locks[state.session]:
                        receipt, _ = await anyio.to_thread.run_sync(partial(submit, store, state,
                            store.redact(answer), store.redact(refs), submitted_by="fallback", raw_text=""))
                    task_ok &= receipt.verdict in {"accepted", "accepted_unverified"}
                else:
                    task_ok = False
            except ReplayResolutionError:
                task_ok, close_reason = False, "aborted"
            except Exception:
                task_ok, close_reason = False, "infra_aborted"
            finally:
                await store.close(state.session, close_reason)
            successes += int(task_ok)
            for call in store.calls[state.session]:
                for event in call.shadow_events:
                    shadow[event.check] += 1
                tool = contracts.tools.get(call.tool)
                if tool and tool.category == "perception" and call.status != "REPLAYED":
                    perception_calls += 1
                    if call.status == "SUCCEEDED" and call.cache_key:
                        try:
                            await anyio.to_thread.run_sync(executor.cache._receipt, call.cache_key)
                            verified_calls += 1
                            used_keys.add(call.cache_key)
                            hits += int(call.metrics.cache_hit)
                        except (ValueError, OSError, KeyError, TypeError):
                            pass  # Completion flag below stays false; no unverified cache credit.
            for receipt in store.submits[state.session]:
                for event in receipt.shadow_events:
                    shadow[event.check] += 1
    finally:
        await bridge.stop()
        receipts = {}
        for key in sorted(used_keys):
            try:
                _, digest = await anyio.to_thread.run_sync(executor.cache._receipt, key)
                receipts[key] = digest
            except (OSError, ValueError, KeyError, TypeError):
                pass
        summary.update(n_succeeded=successes, n_failed=len(cases) - successes,
            cache_new_entries=len(used_keys - before), cache_hits=hits, n_unmapped_fields=len(unmapped),
            perception_calls=perception_calls, cache_verified_calls=verified_calls, cache_receipt_sha256=receipts,
            warm_cache_complete=bool(warm_cache and config.cache.enabled and successes == len(cases)
                                     and perception_calls > 0 and verified_calls == perception_calls
                                     and len(receipts) == len(used_keys)),
            completed=successes == len(cases), finished_at=utc_now_iso())
        await anyio.to_thread.run_sync(disk.write_json, disk.child(paths.artifacts, f"rgold_{run_id}_unmapped.json"), unmapped)
        if split == "dev":
            await anyio.to_thread.run_sync(disk.write_json, disk.child(paths.artifacts, "rgold_dev_shadow_report.json"),
                {"run_id": run_id, "identity": identity, "counts": shadow,
                 "completed": summary["completed"], "gate_passed": summary["completed"] and not any(shadow.values())})
        await anyio.to_thread.run_sync(disk.write_json, disk.child(paths.artifacts, f"rgold_{run_id}_summary.json"), summary)
    return summary
