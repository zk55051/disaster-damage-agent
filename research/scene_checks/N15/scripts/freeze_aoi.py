"""Freeze the two N15 study squares before any imagery search."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from pyproj import Transformer


def square(lon, lat, width_m, epsg):
    forward = Transformer.from_crs(4326, epsg, always_xy=True)
    inverse = Transformer.from_crs(epsg, 4326, always_xy=True)
    x, y = forward.transform(lon, lat)
    d = width_m / 2
    xmin, ymin, xmax, ymax = x - d, y - d, x + d, y + d
    corners = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)]
    ll = [list(inverse.transform(e, n)) for e, n in corners]
    assert xmax - xmin == width_m and ymax - ymin == width_m
    for (e, n), (lng, latitude) in zip(corners, ll):
        e2, n2 = forward.transform(lng, latitude)
        assert abs(e - e2) < 0.001 and abs(n - n2) < 0.001
    return {
        "center_lon_lat": [lon, lat],
        "projected_crs": f"EPSG:{epsg}",
        "center_easting_northing_m": [x, y],
        "bbox_projected_xyxy_m": [xmin, ymin, xmax, ymax],
        "side_m": width_m,
        "geometry_wgs84": {"type": "Polygon", "coordinates": [ll]},
        "pixel_size_m": 10,
        "grid_width_px": width_m // 10,
        "grid_height_px": width_m // 10,
        "gdal_geotransform": [xmin, 10, 0, ymax, 0, -10],
    }


def freeze():
    shuicheng = square(104.67, 26.261, 4000, 32648)
    schu_url = "https://doi.org/10.1007/s10346-022-01956-x"
    shuicheng.update(
        scene="shuicheng_landslide",
        event_date_local="2019-07-23",
        center_definition="Published center of the Jichang landslide area in Pingdi village, Shuicheng.",
        center_dms="104°40′12.0″E, 26°15′39.6″N",
        source_datum="The same study reports WGS 1984 / UTM zone 48N for its UAV output.",
        source_urls=[schu_url],
    )
    rongjiang = square(108 + 30 / 60 + 55.73986 / 3600,
                       25 + 55 / 60 + 51.69479 / 3600, 8000, 32649)
    rongjiang.update(
        scene="rongjiang_flood",
        event_date_local="2025-06-24",
        center_definition="Rongjiang County People's Hospital in the Guzhou urban center; use the hospital point in EIA table 3-4.",
        center_dms="108°30′55.73986″E, 25°55′51.69479″N",
        source_datum="Unspecified in the published table. Interpret geographic degrees as WGS84 for this analysis; absolute accuracy unverified.",
        source_urls=[
            "https://www.rongjiang.gov.cn/xwzx_5903512/gsgg_5903517/202407/P020240711539369023365.pdf#page=6",
            "https://job.lzu.edu.cn/ueditor/upload/file/20250930/1759214402055024333.pdf#page=90",
            "https://sthj.qdn.gov.cn/xxgk_0/fdzdgknr/xzsp_5819700/spqgs_5819703/202108/P020210831393434282576.pdf#page=34",
        ],
    )
    data = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "task": "N15",
        "axis_order_geographic": "longitude, latitude",
        "extent_definition": "Each square is exact in its projected CRS. Geographic polygon corners are inverse-projected for catalog queries. Use projected bounds for processing and area.",
        "scenes": [shuicheng, rongjiang],
    }
    destination = Path(__file__).resolve().parent.parent / "aoi.json"
    payload = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    with destination.open("xb") as f:
        f.write(payload)
    assert destination.read_bytes() == payload
    print(hashlib.sha256(payload).hexdigest())
    print(data["frozen_at_utc"], [s["center_lon_lat"] for s in data["scenes"]])


if __name__ == "__main__":
    freeze()
