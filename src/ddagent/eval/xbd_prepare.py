"""Offline preparation of exact, pre-authorized xBD archive members."""

import hashlib
import json
import re
import tarfile
from pathlib import Path

from PIL import Image

from ddagent.hashing import sha256_bytes, sha256_file_uncached


def copy_selected_members(archive: Path, expected_sha: str, sizes: dict[str, int], destination: Path) -> dict:
    """Write selected regular files to a new, caller-owned private directory."""
    if sha256_file_uncached(archive) != expected_sha:
        raise ValueError("xBD archive identity mismatch")
    for name in sizes:
        if not re.fullmatch(r"(hold|test)/(images|labels)/[a-z0-9-]+_[0-9]{8}_(pre|post)_disaster\.(png|json)", name):
            raise ValueError("invalid xBD member path")
        _, category, leaf = name.split("/")
        if category == "images" and not leaf.endswith(("_pre_disaster.png", "_post_disaster.png")):
            raise ValueError("unexpected xBD image member")
        if category == "labels" and not leaf.endswith("_post_disaster.json"):
            raise ValueError("unexpected xBD label member")
    found = {}
    with tarfile.open(archive, "r|gz", bufsize=1024 * 1024) as tar:
        for entry in tar:
            name = entry.name
            if name not in sizes:
                continue
            if name in found or not entry.isreg() or entry.size != sizes[name] or entry.size <= 0:
                raise ValueError("duplicate, non-regular or changed xBD member")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with tar.extractfile(entry) as source, target.open("xb") as output:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    output.write(block)
                    digest.update(block)
            value = digest.hexdigest()
            if target.stat().st_size != entry.size or sha256_file_uncached(target) != value:
                raise OSError("xBD extracted member integrity mismatch")
            found[name] = {"bytes": entry.size, "sha256": value}
    if found.keys() != sizes.keys():
        raise ValueError("missing xBD whitelist members")
    return found


def compare_rgb(dora_image: Path, xbd_image: Path) -> dict:
    """Compare decoded RGB bytes in stored row order, with no spatial transforms."""
    def load(path: Path) -> tuple[tuple[int, int], bytes]:
        with Image.open(path) as image:
            if image.format != "PNG" or image.mode not in {"RGBA", "RGB"}:
                raise ValueError("expected RGB or RGBA PNG")
            return image.size, image.convert("RGB").tobytes()

    dora_size, dora_rgb = load(dora_image)
    xbd_size, xbd_rgb = load(xbd_image)
    return {
        "dora_size": list(dora_size), "xbd_size": list(xbd_size),
        "dora_rgb_sha256": sha256_bytes(dora_rgb), "xbd_rgb_sha256": sha256_bytes(xbd_rgb),
        "identical": dora_size == xbd_size and dora_rgb == xbd_rgb,
    }


def label_schema(path: Path) -> dict:
    """Expose only field names and types when checking an original post label."""
    document = json.loads(path.read_bytes())
    features = document["features"]["xy"]
    return {
        "top": sorted(document), "layers": sorted(document["features"]),
        "metadata": {k: type(v).__name__ for k, v in document["metadata"].items()},
        "feature_keys": sorted({key for f in features for key in f}),
        "property_keys": sorted({key for f in features for key in f["properties"]}),
    }
