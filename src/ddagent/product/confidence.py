"""Offline optical damage probabilities and their projection on reviewed regions."""

import importlib.util
import io
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ddagent.hashing import canonical_json, sha256_bytes, sha256_file_uncached, sha256_text
from ddagent.ledger import store as disk
from ddagent.product.cases import WEIGHT, RegisteredCase, _local_path

if TYPE_CHECKING:
    from ddagent.product.review import Inventory

DORA_COMMIT = "0463254facde24302fa4fef360975f6d1f195eee"
MODEL_CODE_SHA = "c7701439b2dc47a317777dd1f390d683ce44c60ef79958537c941c2fa280a3b4"


class PixelMismatch(ValueError):
    """The offline argmax and the original tool mask disagree."""

    def __init__(self, pixels: int | None) -> None:
        self.pixels = pixels
        reason = "栅格尺寸不同" if pixels is None else f"{pixels} 个像元不同"
        super().__init__(f"可信度一致性门槛未通过：{reason}")


def require_matching_mask(probabilities: np.ndarray, mask: np.ndarray) -> None:
    if probabilities.shape[1:] != mask.shape:
        raise PixelMismatch(None)
    differences = int(np.count_nonzero(probabilities.argmax(axis=0) != mask))
    if differences:
        raise PixelMismatch(differences)


def confidence_band(value: float) -> str:
    if not 0 <= value <= 1:
        raise ValueError("可信度须在 0 到 1 之间")
    return "低" if value < 0.6 else "中" if value < 0.8 else "高"


def _model_code(directory: Path) -> str:
    sources = [directory / "__init__.py", directory / "dpt.py", *sorted((directory / "dinov3").rglob("*.py"))]
    values = {p.relative_to(directory).as_posix(): sha256_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
              for p in sources}
    return sha256_text(canonical_json(values))


def load_fixed_model(checkpoints: Path, dora_root: Path | None = None):
    """The installed architecture/loader must match the vendored release before execution."""
    spec = importlib.util.find_spec("dora")
    if spec is None or not spec.origin:
        raise ValueError("缺少固定 DORA 发行版")
    installed = Path(spec.origin).parent / "tools" / "segmentation"
    paths = [installed]
    if dora_root is not None:
        paths.append(dora_root / "dora" / "tools" / "segmentation")
    if any(_model_code(path) != MODEL_CODE_SHA for path in paths):
        raise ValueError("DORA 模型架构与冻结的提交不一致")
    from dora.tools.segmentation import load_model

    return load_model("building_damage", checkpoints)


def confidence_identity(case: RegisteredCase) -> dict[str, str]:
    root = _local_path(case.public_root)
    weight_sha = sha256_file_uncached(_local_path(root / "checkpoints" / WEIGHT))
    if weight_sha != case.weight_sha256:
        raise ValueError("权重已偏离案例登记")
    return {
        "pre_sha256": sha256_file_uncached(_local_path(root / "images" / case.pre_rel)),
        "post_sha256": sha256_file_uncached(_local_path(root / "images" / case.post_rel)),
        "weight_sha256": weight_sha,
        "dora_commit": DORA_COMMIT,
        "architecture_sha256": MODEL_CODE_SHA,
        "inference_code_sha256": sha256_file_uncached(Path(__file__).with_name("dora_compat.py")),
        "cache_code_sha256": sha256_file_uncached(Path(__file__)),
    }


def _cache(case: RegisteredCase) -> Path:
    return _local_path(case.public_root.parent / "confidence")


def _record_path(folder: Path, identity: dict) -> Path:
    return disk.child(folder, f"receipt-{sha256_text(canonical_json(identity))}.json")


def _validate(probabilities: np.ndarray) -> None:
    if (probabilities.ndim != 3 or probabilities.shape[0] != 4 or min(probabilities.shape) < 1
            or probabilities.dtype != np.float32):
        raise ValueError("四类概率图格式无效")
    for start in range(0, probabilities.shape[1], 128):
        block = probabilities[:, start:start + 128]
        if (not np.isfinite(block).all() or np.any((block < 0) | (block > 1))
                or not np.allclose(block.sum(axis=0), 1, atol=2e-6, rtol=0)):
            raise ValueError("四类概率无效")


def publish_probabilities(case: RegisteredCase, identity: dict, probabilities: np.ndarray, device: str) -> dict:
    _validate(probabilities)
    if device not in {"cpu", "cuda"} or confidence_identity(case) != identity:
        raise ValueError("计算期间输入或代码身份已变更")
    folder = _cache(case)
    folder.mkdir(exist_ok=True)
    data = io.BytesIO()
    np.save(data, probabilities, allow_pickle=False)
    raw = data.getvalue()
    digest = sha256_bytes(raw)
    # Immutable content first. Competing writers only switch between complete manifests.
    disk.write_bytes(disk.child(folder, f"probabilities-{digest}.npy"), raw)
    row = {"schema": "damage-probabilities-v1", "identity": identity, "device": device,
           "probabilities_sha256": digest, "shape": list(probabilities.shape)}
    disk.write_json(_record_path(folder, identity), row)
    return row


def _load(case: RegisteredCase, identity: dict) -> tuple[dict, np.ndarray] | None:
    folder = _cache(case)
    receipt = _record_path(folder, identity)
    if not receipt.exists():
        return None
    row = json.loads(receipt.read_bytes())
    digest = row["probabilities_sha256"]
    if (row["schema"] != "damage-probabilities-v1" or row["identity"] != identity
            or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)):
        raise ValueError("可信度缓存来源无效")
    raw = disk.child(folder, f"probabilities-{digest}.npy").read_bytes()
    if sha256_bytes(raw) != digest:
        raise ValueError("可信度缓存校验失败")
    probabilities = np.load(io.BytesIO(raw), allow_pickle=False)
    if list(probabilities.shape) != row["shape"]:
        raise ValueError("可信度缓存网格无效")
    _validate(probabilities)
    return row, probabilities


def compute_case_confidence(
    case: RegisteredCase, *, dora_root: Path | None = None, mask_path: Path | None = None,
) -> dict:
    """Local backfill. The independent product CLI never claims a gateway GPU slot."""
    identity = confidence_identity(case)
    existing = _load(case, identity)
    if existing is None:
        from ddagent.product.dora_compat import building_probabilities

        root = case.public_root
        checkpoints = root / "checkpoints"
        probabilities = building_probabilities(
            load_fixed_model(checkpoints, dora_root), root / "images" / case.pre_rel,
            root / "images" / case.post_rel, "cpu", root.parent,
        )
    else:
        row, probabilities = existing
    if mask_path is not None:
        with Image.open(_local_path(mask_path)) as reference:
            require_matching_mask(probabilities, np.asarray(reference))
    if existing is None:
        row = publish_probabilities(case, identity, probabilities, "cpu")
    return row


def load_region_confidence(case: RegisteredCase, inventory: "Inventory") -> dict[str, float] | None:
    if case.case_id != inventory.sources["case_id"]:
        raise ValueError("区域与登记案例身份不一致")
    if not _cache(case).exists():
        return None
    existing = _load(case, confidence_identity(case))
    if existing is None:
        return None
    _, probabilities = existing
    levels = np.zeros(len(inventory.regions) + 1, dtype=np.uint8)
    for region in inventory.regions.values():
        levels[region["serial"]] = region["level"]
    require_matching_mask(probabilities, levels[inventory.grid])
    sums = np.bincount(inventory.grid.ravel(), weights=probabilities.max(axis=0).ravel(),
                       minlength=len(levels))
    return {key: float(sums[region["serial"]] / region["pixels"]) for key, region in inventory.regions.items()}
