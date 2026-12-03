"""Independently replay B's measurements from disk, without calling DORA."""
import ast
import hashlib
import json
import math
import re
import xml.etree.ElementTree as et
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from pyproj import Geod, Transformer
from rasterio.features import geometry_mask, shapes
from shapely.geometry import Point, shape

PREP = Path(__file__).resolve().parents[2]
OUT = PREP / "N15b/B"
PRIOR = PREP / "N15/B"
SOURCE = PREP.parent / "disaster-damage-agent/third_party/DORA/dora/tools/perception.py"
BANDS = [f"B{i:02}" for i in range(1, 13)] + ["slope", "elevation"]
PIN = {"pre": "4fe5402ce8275a9ba4d5da6f0d77a654e0d5c0f3ebf0539816f0f7ffa07391ab",
       "post": "cd0ef15c3b4946f936422be3ef1831622bfec9038d448bd9aa1038d08a05c90b"}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def factor():
    match = re.search(r"\n    band_mean = (\[[^\]]+\])", SOURCE.read_text(encoding="utf-8").split(
        "def landslide4sense_sliding_infer", 1)[1])
    return np.array(ast.literal_eval(match[1]), dtype=np.float64)


def compare(value, reference):
    if value is None or reference is None:
        assert value is None and reference is None, (value, reference)
    else:
        assert math.isclose(value, reference, rel_tol=1e-9, abs_tol=1e-8), (value, reference)


def cloud_mask(path, raster):
    root = et.parse(path).getroot()
    assert all(code.endswith(str(raster.crs.to_epsg())) for e in root.iter() if (code := e.get("srsName")))
    polygons = []
    for element in root.findall(".//{*}Polygon"):
        rings = []
        for ring in [element.find("{*}exterior"), *element.findall("{*}interior")]:
            coords = ring.find(".//{*}posList")
            dim = int(coords.attrib.get("srsDimension", "2"))
            a = np.fromstring(coords.text, sep=" ").reshape(-1, dim)
            rings.append(a[:, :2].tolist())
        polygons.append({"type": "Polygon", "coordinates": rings})
    return (geometry_mask(polygons, out_shape=raster.shape, transform=raster.transform,
                          invert=True, all_touched=False) if polygons else np.zeros(raster.shape,dtype=bool))


def inside_metrics(mask_path, extent, clouds):
    with rasterio.open(mask_path) as ds:
        assert ds.crs == extent.crs and ds.shape == extent.shape and ds.transform == extent.transform
        values = ds.read(1)
        assert np.isin(values, [0, 255]).all()
        m = values == 255
        tx = ds.transform
        x0, y0 = Transformer.from_crs(4326, ds.crs, always_xy=True).transform(104.670, 26.261)
        projected_point = Point(x0, y0)
        center_rows, center_cols = np.ogrid[:ds.height, :ds.width]
        x = tx.c + tx.a * (0.5 + center_cols)
        y = tx.f + tx.e * (0.5 + center_rows)
        assert tx.b == 0 and tx.d == 0
        within = np.square(x-x0) + np.square(y-y0) <= 150**2
        near = min((shape(g).distance(projected_point) for g,_ in shapes(
            m.astype("uint8"), mask=m, transform=tx)), default=None)
        positives = int(np.count_nonzero(m))
        pixel_area = abs(tx.determinant)
        overlap = int(np.count_nonzero(m & clouds))
        return dict(mask_sha256=digest(mask_path), positive_pixels=positives, positive_area_m2=positives*pixel_area,
            within_150m_center_area_m2=int(np.count_nonzero(m & within))*pixel_area,
            nearest_positive_footprint_distance_m=near, cloud_pixels=int(clouds.sum()),
            predicted_positive_centers_inside_cloud=overlap, fraction_of_positive_inside_cloud=overlap/positives if positives else None,
            prediction_to_published_reference_area_ratio=positives*pixel_area/320000)


def main():
    receipt = read(OUT / "reference_manifest.json")
    assert receipt["status"] == "verified"
    table = [[] for _ in range(14)]
    refs = {}
    geod = Geod(ellps="WGS84")
    for row in receipt["files"]:
        path = Path(row["path"])
        assert digest(path) == row["expected_sha256"] and path.stat().st_size == row["expected_bytes"]
        region = path.name.rsplit("_",1)[0]
        with rasterio.open(path) as ds:
            rasters = refs.setdefault(region, {})
            component = path.stem.rsplit("_",1)[-1]
            index = {"sentinel":0,"slope":12,"dem":13}[component]
            assert ds.count == (12 if index == 0 else 1)
            x,y = ds.xy(ds.height//2, ds.width//2)
            ex,ey = ds.xy(ds.height//2, ds.width//2+1)
            sx,sy = ds.xy(ds.height//2+1, ds.width//2)
            rasters[component] = dict(crs=ds.crs.to_string(), shape_rows_cols=list(ds.shape),
                affine_gdal=list(ds.transform.to_gdal()), band_count=ds.count, nodata=ds.nodata, units=list(ds.units),
                center_column_pixel_m=abs(geod.inv(x,y,ex,ey)[-1]),center_row_pixel_m=abs(geod.inv(x,y,sx,sy)[-1]),
                sensing_datetime_tags={k:v for k,v in ds.tags().items() if any(s in k.lower() for s in ("time","date"))})
            for band in ds.indexes:
                a = ds.read(band,masked=True).compressed()
                a = a[np.isfinite(a)].astype("float64")
                table[index+band-1].append(a)
                if index in (12,13):
                    rasters[component]["raw_median"] = float(np.median(a))
    paths = {p.stem.rsplit("_",1)[0]:p for p in OUT.glob("Japan_Region*_mask.tif")}
    fractions = {}
    for region, rasters in refs.items():
        p = paths[region]
        with rasterio.open(p) as ds:
            a = ds.read(1)
            assert np.isin(a, [0,255]).all() and rasters["sentinel"]["crs"] == ds.crs.to_string()
            assert list(ds.shape) == rasters["sentinel"]["shape_rows_cols"]
            assert rasters["sentinel"]["affine_gdal"] == list(ds.transform.to_gdal())
            fractions[region] = dict(positive_count=int(np.count_nonzero(a)),total=a.size,
                    fraction=np.count_nonzero(a)/a.size,mask_sha256=digest(p))
    independent = {"completed_utc": datetime.now(timezone.utc).isoformat(),
              "authority":"按 N15b 冻结协议执行",
              "method":"Independent pixel-weighted source band statistics and 0/255 mask counts; GIS center rasterization of native product cloud polygons; geometric distance to polygonized predicted footprints. No model calls.",
              "references":refs, "controls":fractions,"positive_control_pass":any(v["fraction"]>=.01 for v in fractions.values()),
              "artifact_attribution":{"reference_images":"DORA v1.1 Japan_Region1/2; Landslide4Sense / IARAI; Sentinel-2 and ALOS PALSAR source family per original paper.",
                    "specific_reference_image_license_from_local_release":None,
                    "model_code":"DORA README and the vendored SegFormer license identify NVIDIA's non-commercial terms.",
                    "scope":"The local release README licenses code and DORA annotations separately. It provides no image-specific redistribution license for these six files."},
              "loader":{"source":"https://github.com/iarai/Landslide4Sense-2022/blob/main/dataset/landslide_dataset.py",
                       "band1_mean":-.4914,"band1_std":.9325,"h5_reader":"Reads img, converts to float32, then subtracts mean and divides by std. Earlier H5 construction is outside the loader."}}
    numbers_file = OUT / "numbers.json"
    if not numbers_file.exists():
        numbers_file = OUT / "scale_pending.json"
    numbers = read(numbers_file)
    independent["statistics_identity"] = {"file":numbers_file.name,"sha256":digest(numbers_file)}
    assert len(fractions) == 2
    for region,stat in fractions.items():
        control = numbers["positive_controls"][region]
        assert stat["positive_count"] == control["positive_pixels"] and stat["mask_sha256"] == control["mask_sha256"]
        compare(stat["fraction"],control["positive_fraction"])
    assert independent["positive_control_pass"] == numbers["positive_control_pass"]
    if independent["positive_control_pass"]:
        factors = factor()
        independent["bands"] = []
        for idx, pieces in enumerate(table):
            pooled = np.concatenate(pieces)/factors[idx]
            row = {"band":BANDS[idx], "reference": {"n":len(pooled), "mean":float(pooled.mean()), "std":float(pooled.std()),
                                                    "raw_pooled_median":float(np.median(np.concatenate(pieces)))}}
            for key,val in row["reference"].items():
                compare(val,numbers["band_statistics"][idx]["reference"][key])
            independent["bands"].append(row)
        independent["scale"] = {}
        independent["baseline"] = {}
        independent["after"] = {}
        origin = read(PRIOR / "stack_receipt.json")
        for phase in ("pre","post"):
            row = origin["periods"][phase]
            stack = Path(row["path"])
            assert digest(stack) == PIN[phase]
            with rasterio.open(stack) as ds:
                clouds = cloud_mask(Path("D:/dda/n15/raw/shuicheng")/row["product_id"]/row["native_mask"],ds)
                above = 0
                for idx in range(14):
                    raw = ds.read(idx+1, masked=True)
                    good = ~np.ma.getmaskarray(raw) & np.isfinite(raw.data) & ~clouds
                    # Compute the moment in raw input units before applying the scale factor.
                    a = raw.data[good].astype("float64")
                    mu, sigma = a.mean()/factors[idx], a.std()/factors[idx]
                    ref = independent["bands"][idx]["reference"]
                    flag = bool(abs(mu-ref["mean"])>ref["std"])
                    state = dict(n=len(a),mean=float(mu),std=float(sigma),above_ref_sigma=flag)
                    for key,val in state.items():
                        compare(val,numbers["band_statistics"][idx][phase][key])
                    independent["bands"][idx][phase] = state
                    above += int(idx < 12 and flag)
                independent["scale"][phase] = {"spectral_over":above,"needs_alignment":above>=8}
                assert above == numbers["scale"][phase]["spectral_bands_over"]
                if phase in numbers.get("alignment_inputs",{}):
                    info = numbers["alignment_inputs"][phase]
                    aligned_path = Path(info["path"])
                    assert digest(aligned_path) == info["sha256"]
                    errors = []
                    with rasterio.open(aligned_path) as mapped:
                        assert (mapped.shape, mapped.transform, mapped.crs) == (ds.shape, ds.transform, ds.crs)
                        for idx in range(14):
                            raw = ds.read(idx+1)
                            fitted = mapped.read(idx+1)
                            if idx >= 12:
                                assert np.array_equal(raw, fitted)
                                errors.append(0.)
                                continue
                            r = independent["bands"][idx]
                            # Rebuild in raw units. Include cloudy cells in this comparison.
                            source_std = r[phase]["std"]*factors[idx]
                            reference_std = r["reference"]["std"]*factors[idx]
                            source_mean = r[phase]["mean"]*factors[idx]
                            reference_mean = r["reference"]["mean"]*factors[idx]
                            theoretical = (raw.astype("float64")-source_mean)*reference_std/source_std + reference_mean
                            allowed = np.maximum(1, np.abs(theoretical)) * np.finfo("float32").eps
                            assert np.all(np.abs(fitted.astype("float64")-theoretical) <= allowed)
                            errors.append(float(np.max(np.abs(fitted.astype("float64")-theoretical))))
                    independent.setdefault("alignment_verified",{})[phase] = dict(
                        sha256=info["sha256"], spectrum_all_cells_within_float32_precision=True,
                        full_array_max_abs_errors_by_band=errors,terrain_bitwise_equal=True)
                for group, label, source in (("baseline","before",PRIOR/f"{phase}_mask.tif"),
                                             ("after","after",OUT/f"{phase}_mask.tif")):
                    if phase not in numbers.get(label,{}):
                        continue
                    row_numbers = numbers[label][phase]
                    actual = inside_metrics(Path(row_numbers.get("mask_path",source)), ds, clouds)
                    for key,val in actual.items():
                        if key == "mask_sha256":
                            assert val == row_numbers[key]
                        else:
                            compare(val,row_numbers[key])
                    independent[group][phase] = actual
        if "video_eligible" in numbers and isinstance(numbers["video_eligible"],bool):
            if numbers_file.name == "numbers.json":
                assert set(independent.get("alignment_verified",{})) == {"post"}
                assert digest(OUT/"pre_mask.tif") == digest(PRIOR/"pre_mask.tif")
                independent["pre_reused_original_mask_bytes"] = True
            final = independent["baseline"] | independent["after"]
            pre, post = final["pre"], final["post"]
            near = post["nearest_positive_footprint_distance_m"]
            eligible = (independent["positive_control_pass"] and near is not None and near<=150
                        and pre["within_150m_center_area_m2"] < .2 * post["within_150m_center_area_m2"])
            assert eligible == numbers["video_eligible"]
            independent["video_eligible"] = eligible
    figures = {}
    for path in sorted(OUT.glob("*.png")):
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            assert im.size == (1920,1080)
            figures[path.name] = {"size":list(im.size), "sha256":digest(path)}
    independent["figures"] = figures
    independent["independent_status"] = "all_available_metrics_agree"
    target = OUT / "independent_check.json"
    stage = target.with_suffix(".tmp")
    stage.write_text(json.dumps(independent,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8",newline="\n")
    stage.replace(target)
    print("verified",numbers_file.name,"figures",len(figures))


if __name__ == "__main__":
    main()
