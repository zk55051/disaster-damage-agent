from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from PIL import Image
from rasterio import Affine
from rasterio.enums import ColorInterp
from rasterio.io import MemoryFile
from rasterio.warp import transform

from ddagent.hashing import sha256_bytes
from ddagent.product.preprocess import pixel_to_wgs84, preprocess_pair, read_valid_mask


def texture(shape=(128, 128, 3)):
    return np.random.default_rng(48).integers(40, 200, shape, dtype=np.uint8)


def png(array):
    data = BytesIO()
    Image.fromarray(array).save(data, format="PNG")
    return data.getvalue()


UTM_GRID = Affine(.2, 0, 500000, 0, -.2, 3100000)


def tif(array, *, affine=UTM_GRID, crs="EPSG:32628", nodata=None):
    h, w, bands = array.shape
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=w, height=h, count=bands, dtype=array.dtype, transform=affine,
                      crs=crs, nodata=nodata) as ds:
            ds.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.undefined)[:bands]
            ds.write(np.moveaxis(array, -1, 0))
        return mem.read()


def pair(path, pre, post=None, ext=".png", gsd=.8):
    path.mkdir(exist_ok=True)
    return preprocess_pair(BytesIO(pre), "before" + ext, BytesIO(pre if post is None else post), "after" + ext,
                           path, gsd, private_dir=path.parent)


def test_native_identity_and_explicit_scale(tmp_path):
    raw = png(texture())
    a, b, _, _, proof = pair(tmp_path, raw)
    assert (tmp_path / a).read_bytes() == (tmp_path / b).read_bytes() == raw
    assert proof["inputs"]["pre"]["sha256"] == sha256_bytes(raw)
    assert proof["working_gsd_m"] == .8 and not proof["resampled"]
    assert proof["registration"]["status"] == "green"
    assert pixel_to_wgs84(proof, 0, 0) is None
    with pytest.raises(ValueError, match="GSD"):
        pair(tmp_path, raw, gsd=None)


def test_geotiff_four_band_16bit_stretch_and_affine(tmp_path):
    rgb = texture((128, 128, 4)).astype("uint16") * 87
    rgb[:4] = 0
    raw = tif(rgb, nodata=0)
    a, _, obs, _, proof = pair(tmp_path, raw, ext=".tiff", gsd=None)
    assert proof["source_gsd_m"] == pytest.approx(.2)
    assert proof["gsd_source"] == "geotiff" and proof["working_gsd_m"] == pytest.approx(.8)
    expected = [np.percentile(rgb[4:, :, i], [2, 98]).tolist() for i in range(3)]
    assert proof["inputs"]["pre"]["stretch_percentiles"] == expected
    assert proof["resampling"]["crop_origin"] == [0, 4] and len(obs["features"]) == 6
    with rasterio.open(tmp_path / a) as ds:
        assert ds.count == 3 and ds.shape == (31, 32) and ds.dtypes == ("uint8",) * 3
        assert ds.crs.to_epsg() == 32628 and ds.res == pytest.approx((.8, .8))
        center = ds.xy(0, 0)
    lon, lat = transform("EPSG:32628", "EPSG:4326", [center[0]], [center[1]])
    assert pixel_to_wgs84(proof, 0, 0) == pytest.approx((lon[0], lat[0]))
    assert len(proof["working_grid"]["corners_wgs84"]) == 4


def test_border_connected_black_and_enclosed_black(tmp_path):
    rgb = texture()
    rgb[:10, :11] = 0
    rgb[41:45, 31:33] = 0
    _, _, obs, _, proof = pair(tmp_path / "images", png(rgb))
    assert proof["inputs"]["pre"]["valid_pixels"] == 128**2 - 110
    assert obs["features"][:3] == pytest.approx((rgb.sum(axis=(0, 1)) / (128**2 - 110)).tolist())
    case = SimpleNamespace(public_root=tmp_path / "public")
    valid = read_valid_mask(case, proof)
    assert not valid[:10, :11].any() and valid[41:45, 31:33].all()
    side = tmp_path / "preprocess_valid.png"
    side.write_bytes(b"changed")
    with pytest.raises(ValueError, match="哈希"):
        read_valid_mask(case, proof)


def test_equivalent_geotiff_grids_preserve_both_source_affines(tmp_path):
    rgb = texture()
    after = Affine(UTM_GRID.a + 2e-15, UTM_GRID.b, UTM_GRID.c, UTM_GRID.d, UTM_GRID.e - 5e-15, UTM_GRID.f)
    _, _, _, _, proof = pair(tmp_path, tif(rgb), tif(rgb, affine=after), ext=".tif", gsd=None)
    assert proof["inputs"]["pre"]["original_grid"]["affine"] == list(UTM_GRID[:6])
    assert proof["inputs"]["post"]["original_grid"]["affine"] == list(after[:6])
    assert proof["original_grid"] == proof["inputs"]["pre"]["original_grid"]


@pytest.mark.parametrize("transform_delta", [
    Affine.translation(.5, 0), Affine.translation(0, 1),
    Affine.translation(.8e-6, .8e-6), Affine.scale(1 + 2e-6 / 128, 1),
])
def test_real_pixel_grid_displacement_rejected(tmp_path, transform_delta):
    rgb = texture()
    with pytest.raises(ValueError, match="网格不一致"):
        pair(tmp_path, tif(rgb), tif(rgb, affine=UTM_GRID * transform_delta), ext=".tif", gsd=None)


def test_different_image_dimensions_rejected(tmp_path):
    with pytest.raises(ValueError, match="网格不一致"):
        pair(tmp_path, tif(texture()), tif(texture((128, 127, 3))), ext=".tif", gsd=None)


@pytest.mark.parametrize(("dy", "dx", "lamp", "correct"), [(0, 2, "green", False), (-3, 4, "yellow", True),
                                                          (6, -8, "yellow", True), (0, 11, "red", False)])
def test_shift_in_source_pixels_without_wraparound(tmp_path, dy, dx, lamp, correct):
    before = texture()
    after = np.roll(before, (dy, dx), axis=(0, 1))
    a, b, _, _, proof = pair(tmp_path, png(before), png(after))
    reg = proof["registration"]
    assert reg["status"] == lamp and reg["applied"] is correct
    assert (reg["dy_px"], reg["dx_px"]) == (-dy, -dx)
    if correct:
        with Image.open(tmp_path / a) as first, Image.open(tmp_path / b) as second:
            assert np.array_equal(np.asarray(first), np.asarray(second))
            assert first.size == (128 - abs(dx), 128 - abs(dy))


def test_large_frame_antialias_and_geographic_gsd(tmp_path):
    raw = png(texture((16, 8192, 3)))
    a, _, _, _, proof = pair(tmp_path / "wide", raw)
    assert proof["resampled"] and proof["working_gsd_m"] == pytest.approx(1.6)
    with Image.open(tmp_path / "wide" / a) as img:
        assert img.size == (4096, 8)
    geographic = tif(texture(), affine=Affine(1e-5, 0, 110, 0, -1e-5, 30), crs="EPSG:4326")
    *_, degree = pair(tmp_path / "degrees", geographic, ext=".tif", gsd=None)
    assert .9 < degree["source_gsd_m"] < 1.2
    assert pixel_to_wgs84(degree, 0, 0) == pytest.approx((110.000005, 29.999995))


def test_rejects_incompatible_pair_and_encodings(tmp_path):
    with pytest.raises(ValueError, match="Alpha"):
        pair(tmp_path, png(texture((64, 64, 4))))
    with pytest.raises(ValueError, match="RGB"):
        pair(tmp_path, png(texture((64, 64))))
    with pytest.raises(ValueError, match="签名"):
        pair(tmp_path, png(texture()), ext=".tif")
    with pytest.raises(ValueError, match="网格不一致"):
        pair(tmp_path, tif(texture()), tif(texture(), crs="EPSG:32631"), ext=".tif")
    with pytest.raises(ValueError, match="8192"):
        pair(tmp_path, png(texture((8, 8193, 3))))
    unrelated = np.random.default_rng(2).integers(1, 250, (128, 128, 3), dtype=np.uint8)
    *_, receipt = pair(tmp_path, png(texture()), png(unrelated))
    assert receipt["registration"]["status"] == "red"
