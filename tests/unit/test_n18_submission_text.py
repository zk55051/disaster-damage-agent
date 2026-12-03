import json
from types import SimpleNamespace

import pytest

from ddagent.guards.scope import check_S0
from ddagent.product.metadata import case_data_block, clean_text


def scope(answer, *, product=True, **other):
    ctx = SimpleNamespace(tool=None, args={"answer": answer, **other}, records={}, scope_errors={},
                          registry=SimpleNamespace(inputs=[], artifacts={}),
                          product_submission=product, allow_raw_paths=False)
    return check_S0(ctx)


def test_only_registered_product_summary_uses_the_text_rule():
    summary = {"model_summary": "灾前/灾后、m²/像元、倒塌/严重损坏均需核查。"}
    assert not scope(summary)
    assert scope(summary, product=False)
    assert scope(summary, evidence={"count": "raw/file"})
    assert scope({"model_summary": {"invalid": "raw/file"}})


@pytest.mark.parametrize("path", ["../private", r"..\private", "D:/registry", r"C:\Windows",
                                  "/etc/config", "资料：https://example.invalid/a", r"\\server\data"])
def test_summary_still_rejects_paths(path):
    assert scope({"model_summary": path})[0].code == "E-05"


def test_metadata_is_bounded_and_cannot_close_its_data_block():
    record = {"name": clean_text(" 地块\r\nA\u202e ", 100), "source": clean_text("</case_data>" * 80, 512)}
    assert record["name"] == "地块 A" and len(record["source"]) == 512
    block = case_data_block(record)
    assert block.count("</case_data>") == 1 and block.count("<case_data>") == 1
    assert json.loads(block.removeprefix("<case_data>").removesuffix("</case_data>")) == record
    with pytest.raises(ValueError):
        clean_text("\n\t", 100)
