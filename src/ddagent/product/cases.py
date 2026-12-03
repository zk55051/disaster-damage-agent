"""Case registration is separate from benchmark tasks and their resource roots."""

import errno
import math
import os
import re
import secrets
import shutil
import stat
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

from ddagent.data.io import json_bytes, read_json
from ddagent.data.roots import MARKER, _manifest, verify_public_root
from ddagent.hashing import canonical_json, sha256_bytes, sha256_file_uncached, sha256_text
from ddagent.ledger.store import replace
from ddagent.product.metadata import clean_text
from ddagent.product.preprocess import preprocess_pair
from ddagent.timeutil import utc_now_iso

CASE_ID = re.compile(r"case-[0-9a-f]{32}")
WEIGHT = "seg_building_damage.safetensors"


@dataclass(frozen=True)
class RegisteredCase:
    case_id: str
    name: str
    source: str
    modality: str
    gsd_m: float
    public_root: Path
    pre_rel: str
    post_rel: str
    manifest_sha256: str
    weight_sha256: str
    demo_xbd: bool
    preprocess_sha256: str | None = None


def _local_path(path: Path) -> Path:
    path = Path(path).absolute()
    if path.anchor.startswith(("//", "\\\\")):
        raise ValueError("仅支持本机文件")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        if part == ".." or ":" in part or PureWindowsPath(part).is_reserved() or part.endswith((".", " ")):
            raise ValueError("路径含有无效分量")
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) & 0x20000000:
            raise ValueError("不能使用重定向的文件或目录")
    return path


def _suffix(filename: str) -> str:
    # The caller's name is used only for a type check. No caller-controlled
    # name participates in the storage path.
    if (not isinstance(filename, str) or len(filename) > 255 or not filename.isprintable()
            or PureWindowsPath(filename).name != filename or "/" in filename or ":" in filename
            or PureWindowsPath(filename).is_reserved()):
        raise ValueError("影像文件名无效")
    ext = Path(filename).suffix.lower()
    if ext not in {".png", ".tif", ".tiff"}:
        raise ValueError("仅支持 PNG 或 GeoTIFF")
    return ".png" if ext == ".png" else ".tif"


def _write_new(path: Path, data: bytes) -> None:
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _checkpoint(source: Path, target: Path) -> str:
    marker = read_json(_local_path(source / MARKER))
    resources = marker["manifest"]
    if sha256_text(canonical_json(resources)) != marker["manifest_sha256"]:
        raise ValueError("权重来源的公开根清单无效")
    key = f"checkpoints/{WEIGHT}"
    records = [row for row in resources if row["path"] == key]
    if len(records) != 1:
        raise ValueError("公开根中缺少已登记的建筑损毁光学权重")
    weight = _local_path(source / key)
    if not weight.is_file() or weight.stat().st_size != records[0]["size"] or not weight.stat().st_size:
        raise ValueError("权重文件与登记不符")
    try:
        os.link(weight, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.copyfile(weight, target)
    checksum = sha256_file_uncached(target)
    if checksum != records[0]["sha256"]:
        raise ValueError("权重文件哈希与登记不符")
    return checksum


class CaseRegistry:
    """One atomically published directory and private registration per opaque ID."""

    def __init__(self, root: Path, weights_root: Path | None = None) -> None:
        self.root = _local_path(root)
        self.weights_root = _local_path(weights_root) if weights_root is not None else None
        if self.weights_root and (self.root.is_relative_to(self.weights_root)
                                  or self.weights_root.is_relative_to(self.root)):
            raise ValueError("案例登记目录与权重来源须分离")
        if (self.root / MARKER).exists():
            raise ValueError("案例登记不能使用已有公开根")
        self.root.mkdir(parents=True, exist_ok=True)

    def ids(self) -> list[str]:
        return sorted(path.name for path in _local_path(self.root).iterdir()
                      if CASE_ID.fullmatch(path.name) and _local_path(path).is_dir())

    def open(self, case_id: str) -> RegisteredCase:
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            raise ValueError("案例编号无效")
        directory = _local_path(self.root / case_id)
        row = read_json(_local_path(directory / "case.json"))
        public = _local_path(directory / "public")
        for leaf in (MARKER, "images", "checkpoints"):
            _local_path(public / leaf)
        verify_public_root(public)
        marker = read_json(public / MARKER)
        expected = {"case_id", "name", "source", "modality", "gsd_m", "pre_rel", "post_rel",
                    "manifest_sha256", "weight_sha256", "demo_xbd"}
        if (not isinstance(row, dict) or set(row) not in (expected, expected | {"preprocess_sha256"})
                or row["case_id"] != case_id
                or marker["source"] != str(directory) or row["manifest_sha256"] != marker["manifest_sha256"]
                or row["pre_rel"] not in ("pre.png", "pre.tif") or row["post_rel"] not in ("post.png", "post.tif")
                or type(row["demo_xbd"]) is not bool or row["modality"] != "optical"
                or type(row["gsd_m"]) not in (int, float) or not math.isfinite(row["gsd_m"]) or row["gsd_m"] <= 0):
            raise ValueError("案例登记与公开根不一致")
        row["name"] = clean_text(row["name"], 100)
        row["source"] = clean_text(row["source"], 512)
        files = {item["path"]: item for item in marker["manifest"]}
        weight = f"checkpoints/{WEIGHT}"
        if set(files) != {f"images/{row['pre_rel']}", f"images/{row['post_rel']}", weight}:
            raise ValueError("案例公开根只允许本案影像和光学权重")
        for img in [row["pre_rel"], row["post_rel"]]:
            if sha256_file_uncached(public / "images" / img) != files[f"images/{img}"]["sha256"]:
                raise ValueError("影像哈希与登记不一致")
        if row["weight_sha256"] != files[weight]["sha256"] or sha256_file_uncached(public / weight) != row["weight_sha256"]:
            raise ValueError("权重身份与登记不一致")
        case = RegisteredCase(public_root=public, **row)
        if "preprocess_sha256" in row:
            from ddagent.product.health import read_preprocess

            if not isinstance(case.preprocess_sha256, str) or not re.fullmatch("[0-9a-f]{64}", case.preprocess_sha256):
                raise ValueError("案例预处理回执指纹无效")
            read_preprocess(case)
        return case

    def create(self, pre: Path, post: Path, *, gsd: float | None = None, name: str, modality: str = "optical",
               source: str = "用户上传", demo_xbd: bool = False,
               pre_date: str | None = None, post_date: str | None = None,
               footprints: Path | None = None) -> RegisteredCase:
        pre, post = _local_path(pre), _local_path(post)
        if not all(path.is_file() for path in (pre, post)):
            raise ValueError("需提供两份常规影像文件")
        with ExitStack() as stack:
            before, after = (stack.enter_context(path.open("rb")) for path in (pre, post))
            outlines = stack.enter_context(_local_path(footprints).open("rb")) if footprints else None
            return self.create_files(before, pre.name, after, post.name, gsd=gsd, name=name,
                                     modality=modality, source=source, demo_xbd=demo_xbd,
                                     pre_date=pre_date, post_date=post_date, footprints=outlines)

    def create_files(self, pre: BinaryIO, pre_name: str, post: BinaryIO, post_name: str, *,
                     gsd: float | None = None, name: str, modality: str = "optical", source: str = "用户上传",
                     demo_xbd: bool = False, pre_date: str | None = None,
                     post_date: str | None = None, footprints: BinaryIO | None = None) -> RegisteredCase:
        from ddagent.product.health import PREPROCESS_SIDECAR, SIDECAR, HealthRejected, assess

        name, source = clean_text(name, 100), clean_text(source, 512)
        if modality != "optical" or (gsd is not None and (type(gsd) not in (int, float) or not math.isfinite(gsd))):
            raise ValueError("需提供光学影像和有效的 GSD（米/像元）")
        if type(demo_xbd) is not bool:
            raise ValueError("演示来源标记无效")
        if self.weights_root is None:
            raise ValueError("缺少受信权重来源")
        case_id = "case-" + secrets.token_hex(16)
        dest = _local_path(self.root / case_id)
        if dest.exists():
            raise FileExistsError("案例编号已登记")
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".case-staging-") as tmp:
            # A nonempty destination cannot be replaced on POSIX or Windows.
            stage = Path(tmp) / "entry"
            public = stage / "public"
            images = public / "images"
            images.mkdir(parents=True)
            (public / "checkpoints").mkdir()
            pre_leaf, post_leaf, before, after, receipt = preprocess_pair(
                pre, pre_name, post, post_name, images, gsd, private_dir=stage)
            working_gsd = receipt["working_gsd_m"]
            card = assess(before, after, working_gsd, pre_date, post_date, preprocess=receipt)
            if card["status"] == "red":
                raise HealthRejected(card)
            if footprints is not None:
                from ddagent.product.spatial import OUTLINES, prepare_outlines

                geometry_data, receipt["building_footprints"] = prepare_outlines(footprints, receipt["working_grid"])
                _write_new(stage / OUTLINES, geometry_data)
            weight_sha = _checkpoint(self.weights_root, public / "checkpoints" / WEIGHT)
            manifest = _manifest(public)
            identity = sha256_text(canonical_json(manifest))
            _write_new(public / MARKER, json_bytes({"source": str(dest), "manifest": manifest,
                       "manifest_sha256": identity, "generated_at": utc_now_iso()}))
            verify_public_root(public)
            preprocessing = json_bytes(dict(receipt, case_id=case_id, manifest_sha256=identity,
                                             intake_observations={"pre": before, "post": after}, dates=card["dates"]))
            _write_new(stage / PREPROCESS_SIDECAR, preprocessing)
            row = dict(case_id=case_id, name=name, source=source, modality=modality, gsd_m=working_gsd,
                       pre_rel=pre_leaf, post_rel=post_leaf, manifest_sha256=identity,
                       weight_sha256=weight_sha, demo_xbd=demo_xbd, preprocess_sha256=sha256_bytes(preprocessing))
            _write_new(stage / "case.json", json_bytes(row))
            _write_new(stage / SIDECAR, json_bytes(dict(card, case_id=case_id, manifest_sha256=identity)))
            replace(stage, dest)
        return RegisteredCase(public_root=dest / "public", **row)
