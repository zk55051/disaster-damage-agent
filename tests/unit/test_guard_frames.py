"""Provenance and coordinate derivation boundaries, without opening data files."""

import pytest

from ddagent.guards.frames import bound_gsd, input_frame, mask_frame, source_image
from ddagent.guards.pre import check_P6, run_pre_guard
from ddagent.guards.profiles import PRE_CHECKS, Profile


@pytest.mark.parametrize("declared,projected,unit,x,y,expected", [
    (.4, True, "metre", .3, -.3, .4),
    (None, True, "metre", .3, -.3, .3),
    (0., True, "metre", .3, -.3, .3),
    (-1., True, "metre", .3, -.3, .3),
    (None, False, None, .3, -.3, None),
    (None, True, "foot", .3, -.3, None),
    (None, True, "metre", .3, -.31, None),
    (None, True, "metre", 0, 0, None),
    (None, True, "metre", -.3, .3, .3),
    (None, True, "metre", 1., -1.01, 1.),
    (None, True, "metre", 1., -1.01000001, None),
    (None, True, "metre", 1., -1.009, 1.),
])
def test_gsd_priority_and_eligible_transform(pre_case, declared, projected, unit, x, y, expected):
    r = pre_case.pre
    r.declared.pixel_size_m = declared
    r.file.is_projected, r.file.linear_unit = projected, unit
    r.file.transform[0], r.file.transform[4] = x, y
    value, source = bound_gsd(r)
    assert value == expected
    if expected is None:
        assert source is None
    else:
        assert source == ("input_data.pre_image.pixel_size_m" if declared and declared > 0
                          else "@in.pre_image.image_path.file.transform")


@pytest.mark.parametrize("x,warn", [(.3029, False), (.303, False), (.3031, True)])
def test_one_percent_declaration_warning_boundary(pre_case, x, warn):
    c = pre_case
    c.pre.file.transform[0], c.pre.file.transform[4] = x, -x
    result = check_P6(c.context("ras.area", {"mask_path": c.mask.handle, "classes": [3], "pixel_size_m": .3}))
    assert bool(result) == warn
    if warn:
        assert result[0].action == "warn" and result[0].detail["source"] == "input_data.pre_image.pixel_size_m"


@pytest.mark.parametrize("case", ["cycle", "unknown", "ambiguous", "unrelated"])
def test_vector_lineage_does_not_search_arbitrary_parents(pre_case, case):
    c = pre_case
    if case == "cycle":
        c.vector.inputs[0].handle = c.vector.handle
    elif case == "unknown":
        c.vector.inputs[0].handle = "@s99.mask_path"
    elif case == "ambiguous":
        c.vector.inputs.append(c.vector.inputs[0].model_copy())
    else:
        c.vector.inputs[0].param = "unrelated_parent"
    assert source_image(c.vector, c.registry, c.contracts) is None
    # Stale cached gsd_m is never an independent provenance source.
    c.vector.gsd_m, c.vector.gsd_source = .8, "another session"
    c.vector.frame = "pixel:" + c.pre.handle
    result = run_pre_guard(c.context("vec.intersect", {"vector_a_path": c.vector.handle,
        "vector_b_path": c.vector.handle, "pixel_size_m": .8}), Profile(PRE_CHECKS, frozenset(), "off"))
    assert "pixel_size_m" not in result.resolved_args
    assert any(e.check == "P6" and e.action == "warn" for e in result.guard_events)


def test_image_mask_vector_frames_and_no_crs_geojson(pre_case):
    c = pre_case
    assert input_frame(c.pre.handle, c.pre.file) == "world:EPSG:32628"
    c.pre.file.crs = None
    assert input_frame(c.pre.handle, c.pre.file) == "pixel:" + c.pre.handle
    assert mask_frame(c.pre.file, c.pre.handle) == "pixel:" + c.pre.handle
    c.osm.file.crs = None
    assert input_frame(c.osm.handle, c.osm.file, vector=True) == "world:EPSG:4326"
    c.osm.file.format = "ESRI Shapefile"
    assert input_frame(c.osm.handle, c.osm.file, vector=True) == "unknown"
    c.osm.file.crs = "EPSG:32629"
    assert input_frame(c.osm.handle, c.osm.file, vector=True) == "world:EPSG:32629"


def test_image_and_vector_chain_gsd_share_same_source(pre_case):
    c = pre_case
    assert source_image(c.pre, c.registry, c.contracts) is c.pre
    assert source_image(c.mask, c.registry, c.contracts) is c.pre
    assert source_image(c.vector, c.registry, c.contracts) is c.pre
    assert source_image(c.osm, c.registry, c.contracts) is None
    # frame_from can continue over multiple vector-producing operations.
    buffer = c.vector.model_copy(deep=True, update={"handle": "@s2.buffer_path", "output_key": "buffer_path"})
    buffer.producer.tool = "vec.buffer"
    buffer.inputs[0].param, buffer.inputs[0].handle = "vector_path", c.vector.handle
    c.registry.artifacts[buffer.handle] = buffer
    assert source_image(buffer, c.registry, c.contracts) is c.pre
