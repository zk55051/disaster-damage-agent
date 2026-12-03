"""Case registration is separate from benchmark tasks and their resource roots."""

import errno
import math
import os
import re
import secrets
import shutil
import stat
import tempfile
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

import rasterio
from PIL import Image
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile

from ddagent.data.io import json_bytes, read_json
from ddagent.data.roots import MARKER, _manifest, verify_public_root
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ledger.store import replace
from ddagent.timeutil import utc_now_iso

MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_EDGE = 4096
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


def _text(value: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError("名称或来源为空、过长或含控制字符")
    return value.strip()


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


def _image(stream: BinaryIO, filename: str, dest: Path, role: str) -> tuple[str, tuple, dict]:
    from ddagent.product.health import describe_rgb

    ext = _suffix(filename)
    data = stream.read(MAX_IMAGE_BYTES + 1)
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("单幅影像须大于 0 且不超过 32 MiB")
    png = ext == ".png"
    if png:
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[24:26] not in (b"\x08\x02", b"\x08\x06"):
            raise ValueError("PNG 扩展名、编码或 RGB 波段不符")
    elif data[:4] not in (b"II*\x00", b"MM\x00*"):
        raise ValueError("GeoTIFF 扩展名或文件签名不符")
    # A private in-memory dataset has no external sidecars. The restricted
    # driver choice precedes decoding, so VRT or mislabelled containers fail.
    try:
        with (warnings.catch_warnings(), rasterio.Env(GDAL_PAM_ENABLED="NO", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
              MemoryFile(data, ext=ext) as mem):
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            with mem.open(driver="PNG" if png else "GTiff") as ds:
                if (max(ds.width, ds.height) > MAX_EDGE or min(ds.width, ds.height) < 1
                        or ds.count not in ((3, 4) if png else (3,)) or set(ds.dtypes) != {"uint8"}
                        or any(max(block) > MAX_EDGE for block in ds.block_shapes)
                        or [color.name for color in ds.colorinterp[:3]] != ["red", "green", "blue"]):
                    raise ValueError("影像尺寸、波段或位深超出允许范围")
                if ds.subdatasets or ds.gcps[0] or ds.rpcs is not None:
                    raise ValueError("需使用单幅已配准的仿射网格")
                if ds.count == 4 and not (ds.read(4) == 255).all():
                    raise ValueError("PNG 的 Alpha 必须全不透明")
                observation = describe_rgb(ds.read((1, 2, 3)))
                if not all(math.isfinite(v) for v in ds.transform) or ds.transform.is_degenerate:
                    raise ValueError("影像的仿射网格无效")
                grid = (ds.width, ds.height, ds.crs, tuple(ds.transform))
        if png:
            with Image.open(BytesIO(data)) as image:
                if image.is_animated:
                    raise ValueError("仅支持单帧 PNG")
                image.verify()
    except (rasterio.errors.RasterioError, OSError, SyntaxError) as exc:
        raise ValueError("影像无法完整解码") from exc
    leaf = role + ext
    _write_new(dest / leaf, data)
    return leaf, grid, observation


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
        if (not isinstance(row, dict) or set(row) != expected or row["case_id"] != case_id
                or marker["source"] != str(directory) or row["manifest_sha256"] != marker["manifest_sha256"]
                or row["pre_rel"] not in ("pre.png", "pre.tif") or row["post_rel"] not in ("post.png", "post.tif")
                or type(row["demo_xbd"]) is not bool or row["modality"] != "optical"
                or type(row["gsd_m"]) not in (int, float) or not math.isfinite(row["gsd_m"]) or row["gsd_m"] <= 0):
            raise ValueError("案例登记与公开根不一致")
        _text(row["name"], 100)
        _text(row["source"], 512)
        files = {item["path"]: item for item in marker["manifest"]}
        weight = f"checkpoints/{WEIGHT}"
        if set(files) != {f"images/{row['pre_rel']}", f"images/{row['post_rel']}", weight}:
            raise ValueError("案例公开根只允许本案影像和光学权重")
        for img in [row["pre_rel"], row["post_rel"]]:
            if sha256_file_uncached(public / "images" / img) != files[f"images/{img}"]["sha256"]:
                raise ValueError("影像哈希与登记不一致")
        if row["weight_sha256"] != files[weight]["sha256"] or sha256_file_uncached(public / weight) != row["weight_sha256"]:
            raise ValueError("权重身份与登记不一致")
        return RegisteredCase(public_root=public, **row)

    def create(self, pre: Path, post: Path, *, gsd: float, name: str, modality: str = "optical",
               source: str = "用户上传", demo_xbd: bool = False,
               pre_date: str | None = None, post_date: str | None = None) -> RegisteredCase:
        pre, post = _local_path(pre), _local_path(post)
        if not all(path.is_file() for path in (pre, post)):
            raise ValueError("需提供两份常规影像文件")
        with pre.open("rb") as before, post.open("rb") as after:
            return self.create_files(before, pre.name, after, post.name, gsd=gsd, name=name,
                                     modality=modality, source=source, demo_xbd=demo_xbd,
                                     pre_date=pre_date, post_date=post_date)

    def create_files(self, pre: BinaryIO, pre_name: str, post: BinaryIO, post_name: str, *,
                     gsd: float, name: str, modality: str = "optical", source: str = "用户上传",
                     demo_xbd: bool = False, pre_date: str | None = None,
                     post_date: str | None = None) -> RegisteredCase:
        from ddagent.product.health import SIDECAR, HealthRejected, assess

        name, source = _text(name, 100), _text(source, 512)
        if modality != "optical" or type(gsd) not in (int, float) or not math.isfinite(gsd):
            raise ValueError("光学影像须声明有限数值 GSD（米/像元）")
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
            pre_leaf, pre_grid, before = _image(pre, pre_name, images, "pre")
            post_leaf, post_grid, after = _image(post, post_name, images, "post")
            if pre_grid != post_grid:
                raise ValueError("两期影像尺寸、CRS 或仿射网格不一致")
            card = assess(before, after, gsd, pre_date, post_date)
            if card["status"] == "red":
                raise HealthRejected(card)
            weight_sha = _checkpoint(self.weights_root, public / "checkpoints" / WEIGHT)
            manifest = _manifest(public)
            identity = sha256_text(canonical_json(manifest))
            _write_new(public / MARKER, json_bytes({"source": str(dest), "manifest": manifest,
                       "manifest_sha256": identity, "generated_at": utc_now_iso()}))
            verify_public_root(public)
            row = dict(case_id=case_id, name=name, source=source, modality=modality, gsd_m=gsd,
                       pre_rel=pre_leaf, post_rel=post_leaf, manifest_sha256=identity,
                       weight_sha256=weight_sha, demo_xbd=demo_xbd)
            _write_new(stage / "case.json", json_bytes(row))
            _write_new(stage / SIDECAR, json_bytes(dict(card, case_id=case_id, manifest_sha256=identity)))
            replace(stage, dest)
        return RegisteredCase(public_root=dest / "public", **row)
