"""Audit published flood pixels from four input grids and the original catalogue receipts."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import rasterio
from scipy.signal import convolve2d
from skimage.measure import label
from PIL import Image

base = Path(__file__).resolve().parents[1]
out = base / 'C'
data = Path('D:/dda/n15/n15b/work/huarong')


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def china_date(timestamp):
    return datetime.fromisoformat(timestamp.replace('Z', '+00:00')).astimezone(timezone(timedelta(hours=8))).date().isoformat()


def filtered_db(values):
    eligible = np.isfinite(values) & (values > 0)
    kernel = np.ones((5, 5))
    sums = convolve2d(np.where(eligible, values, 0), kernel, mode='same')
    counts = convolve2d(eligible.astype(float), kernel, mode='same')
    result = np.full(values.shape, np.nan)
    result[eligible] = 10 * np.log10(sums[eligible] / counts[eligible])
    return result


def otsu256(values):
    counts, edges = np.histogram(values[np.isfinite(values)], bins=256)
    centers = (edges[:-1] + edges[1:]) / 2
    weight = np.cumsum(counts)
    moment = np.cumsum(counts * centers)
    left = weight[:-1]
    right = weight[-1] - left
    score = (moment[:-1] * weight[-1] - moment[-1] * left) ** 2 / (left * right)
    return float(centers[np.argmax(score)])


def main():
    scene = load(base.parent / 'N15/C/aoi_huarong.json')['scenes'][0]
    pair = load(out / 'pairing.json')
    providers = ('sentinel-1-grd', 'sentinel-1-rtc', 'CDSE', 'ASF')
    coverage = {}
    orbit_lookup = {}
    inventories = {k: load(out / f'huarong_inventory_{k}.json')['rows'] for k in providers}
    for rows in inventories.values():
        for row in rows:
            key = (row['satellite'], row['abs_orbit'])
            rel = row.get('relative_orbit')
            if rel is not None:
                assert orbit_lookup.setdefault(key, rel) == rel
    for provider in providers:
        receipt = load(out / f'rongjiang_inventory_{provider}.json')
        assert receipt['status'] == 'ok' and not receipt['rows']
        rows = inventories[provider]
        available = {(china_date(r['start_utc']), orbit_lookup[r['satellite'], r['abs_orbit']]) for r in rows}
        coverage[provider] = sorted([list(r) for r in available])
        pre = [(d, o) for d, o in available if '2024-06-05' <= d <= '2024-07-04']
        post = min((d, o) for d, o in available if '2024-07-06' <= d <= '2024-07-20' and any(t == o for _, t in pre))
        before = max((d, o) for d, o in pre if o == post[1])
        assert (before, post) == (('2024-07-04', 113), ('2024-07-16', 113))
    assert not pair['rongjiang']['passes_in_full_inventory']
    gt = rasterio.Affine.from_gdal(*scene['gdal_geotransform'])
    layers = {}
    for name in ('pre_power', 'post_power', 'dem', 'worldcover'):
        with rasterio.open(data / (name + '.tif')) as src:
            assert src.transform == gt and src.crs.to_string() == scene['projected_crs']
            layers[name] = src.read(1, masked=True).astype(np.float64).filled(np.nan)
    pre, post = (filtered_db(layers[k + '_power']) for k in ('pre','post'))
    raw = otsu256(post)
    threshold = raw if -24 <= raw <= -15 else -18.0
    dy, dx = np.gradient(layers['dem'], 10, 10)
    slope = np.degrees(np.arctan(np.hypot(dy, dx)))
    observed = np.isfinite(pre + post + slope)
    allowed = observed & (slope <= 5)
    groups = label(allowed & (pre > threshold) & (post <= threshold) & ((pre - post) >= 3), connectivity=2)
    counts = np.bincount(groups.ravel())
    flood = (counts[groups] >= 10) & (groups > 0)
    built = layers['worldcover'] == 50
    bright = allowed & built & ((post - pre) >= 3)
    maskpath, = out.rglob('flood_mask.tif')
    with rasterio.open(maskpath) as ds:
        assert ds.transform == gt and ds.crs.to_string() == scene['projected_crs']
        assert np.array_equal(ds.read(1), np.where(observed, flood, 255))
    yy, xx = np.indices(flood.shape)
    cx, cy = scene['center_easting_northing_m']
    east, north = gt * (xx + .5, yy + .5)
    disk = np.hypot(east - cx, north - cy) <= 1000
    component_ids = np.unique(groups[flood & disk])
    pngs = {}
    for path in out.rglob('*.png'):
        with Image.open(path) as im:
            im.verify()
            pngs[str(path.relative_to(out))] = list(im.size)
    record = dict(
        checked_utc=datetime.now(timezone.utc).isoformat(),
        method='Independent 2D convolution, 256-bin between-class variance, 8-neighbour component labelling; compared every output pixel.',
        orbit_source='Where CDSE supplies the absolute orbit only, join on (satellite, absolute orbit) to the three receipts with an explicit relative orbit.',
        orbit_date_pairs_by_provider=coverage, rongjiang_in_full_inventory=0,
        raw_otsu_db=raw, water_threshold_db=threshold, flood_area_m2=int(flood.sum())*100,
        flooded_built_up_area_m2=int((flood & built).sum())*100,
        suspected_unverified_built_up_brightening_m2=int(bright.sum())*100,
        center_1000m_flood_area_m2=int((flood & disk).sum())*100, center_1000m_component_count=len(component_ids),
        display_eligible=bool(flood.any() and component_ids.size), identical_binary_mask=True,
        flood_mask_sha256=digest(maskpath), verified_png_dimensions=pngs,
    )
    actual = load(out/'numbers.json')['huarong']
    for key in ('flood_area_m2','flooded_built_up_area_m2','suspected_unverified_built_up_brightening_m2',
                'center_1000m_flood_area_m2','center_1000m_component_count','water_threshold_db'):
        assert record[key] == actual[key], key
    assert abs(record['raw_otsu_db'] - actual['raw_otsu_db']) < 1e-6
    assert record['display_eligible'] == actual['video_eligible']
    (out/'catalogue_and_mask_audit.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print({k:v for k,v in record.items() if k.endswith('m2') or k.endswith('db') or k.endswith('eligible')})


if __name__ == '__main__':
    main()
