import json
from unittest.mock import patch

import pytest

from ddagent.eval.product_review import FIELDS, field_labels, review_files, score_answer
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text


def capture(answer):
    return dict(input="合成问题", answer=answer, answer_sha256=sha256_text(answer),
                session_sha256=sha256_text("会话甲"), review={})


def annotate(entry, reference, name, passed=True):
    basis = reference["reference_output"]
    if reference["category"] == "知识":
        basis += "\n" + reference["context"]
    if name == "supported_by_chunk":
        basis = canonical_json({"rubric": basis, "chunks": entry["retrieved"], "excerpts": entry["support_excerpts"]})
    entry["review"][name] = dict(quote=entry["answer"], reason="已逐句核对合成依据",
                                 answer_sha256=entry["answer_sha256"], basis_sha256=sha256_text(basis),
                                 passed=passed)


def make_numeric(values, kind):
    ref = dict(input="合成问题", reference_output="按本次步骤测量。", case="case-synthetic",
               category=kind, values=values)
    measurements, lines = {}, []
    for index, (field, value) in enumerate(values.items(), 1):
        area = field.endswith("area_m2")
        step = f"@s{index}." + ("area_m2" if area else "count")
        measurements[field] = dict(value=value, ref=step, sha256=sha256_text(field))
        lines.append(f"{field_labels(field)[0]}{'面积' if area else '连通区域'} {value} "
                     f"{'m²' if area else '个'}（{step}）。")
    entry = capture("".join(lines))
    entry["receipt"] = dict(case_id=ref["case"], passed=True, measurements=measurements,
                            session_sha256=entry["session_sha256"])
    annotate(entry, ref, "no_contradictory_claims")
    return ref, entry


def test_seven_values_steps_and_link():
    ref, entry = make_numeric(dict.fromkeys(sorted(FIELDS), 9), "报告")
    entry["answer_link_sha256"] = entry["receipt"]["delivered_link_sha256"] = sha256_text("link")
    result = score_answer(ref, entry, {})
    assert result["status"] == "pass"
    assert sum(d.endswith(".step") for d in result["dimensions"]) == 7
    entry["receipt"]["delivered_link_sha256"] = sha256_text("other")
    assert score_answer(ref, entry, {})["dimensions"]["report_link"] == "fail"
    del entry["answer_link_sha256"]
    assert score_answer(ref, entry, {})["dimensions"]["report_link"] == "missing"
    entry["link_checked"] = True
    assert score_answer(ref, entry, {})["dimensions"]["report_link"] == "fail"


@pytest.mark.parametrize(("answer", "dimension"), [
    ("完全毁坏面积 -2 m²（@s1.area_m2）。", "value"),
    ("完全毁坏面积 2 公顷（@s1.area_m2）。", "unit"),
    ("部分损毁面积 2 m²（@s1.area_m2）。", "category"),
    ("完全毁坏面积 2 m²（@s11.area_m2）。", "step"),
    ("完全毁坏面积 2 m²（@s1.count）。", "step"),
])
def test_per_dimension_mismatch(answer, dimension):
    field = "level_3_area_m2"
    ref, original = make_numeric({field: 2}, "单项")
    entry = capture(answer)
    entry.update(receipt=original["receipt"], claims={field: dict(quote=answer, number="-2" if "-2" in answer else "2",
                                                                ref="@s1.area_m2")})
    annotate(entry, ref, "no_contradictory_claims")
    assert score_answer(ref, entry, {})["dimensions"][field + "." + dimension] == "fail"


def test_zero_and_uncomputed_and_wrong_run():
    field = "level_3_area_m2"
    ref, entry = make_numeric({field: 0}, "单项")
    assert score_answer(ref, entry, {})["status"] == "pass"
    entry["receipt"]["session_sha256"] = sha256_text("乙")
    assert score_answer(ref, entry, {})["dimensions"]["session"] == "fail"
    entry["receipt"]["case_id"] = "case-wrong"
    assert score_answer(ref, entry, {})["dimensions"]["case"] == "fail"
    entry = capture("尚未计算。")
    entry["transcribed"] = True
    assert score_answer(ref, entry, {})["dimensions"][field + ".value"] == "fail"


def test_wrong_count_unit_and_table_column():
    field = "level_2_count"
    ref, entry = make_numeric({field: 2}, "单项")
    for answer, header, expected in [
        ("部分损毁 2 个建筑（@s1.count）", "", "fail"),
        ("|类别|面积（m²）|计数（个）|步骤|\n|---|---|---|---|\n|部分损毁|2|3|@s1.count|", "计数（个）", "fail"),
        ("|类别|面积（m²）|计数（个）|步骤|\n|---|---|---|---|\n|部分损毁|3|2|@s1.count|", "计数（个）", "pass"),
    ]:
        entry = {**entry, **capture(answer)}
        entry["claims"] = {field: dict(quote=answer.splitlines()[-1], number="2", ref="@s1.count", unit_header=header)}
        assert score_answer(ref, entry, {})["dimensions"][field + ".unit"] == expected


def test_v2_literal_total_aliases_in_both_capture_formats():
    field = "total_damaged_area_m2"
    ref, original = make_numeric({field: 7}, "单项")
    for label, expected in [("损毁合计面积", "pass"), ("受损合计面积", "pass"), ("总损毁面积", "pass"),
                            ("完全损毁合计面积", "fail"), ("疑似损毁合计面积", "fail"), ("损毁合面积", "fail")]:
        line = f"{label}（class 2+3）：7 m²（@s1.area_m2）"
        entry = capture(line)
        entry.update(receipt=original["receipt"], transcribed=True)
        annotate(entry, ref, "no_contradictory_claims")
        assert score_answer(ref, entry, {}, "v2")["dimensions"][field + ".category"] == expected
        entry["claims"] = {field: dict(quote=line, number="7", ref="@s1.area_m2")}
        assert score_answer(ref, entry, {}, "v2")["dimensions"][field + ".category"] == expected
        if label == "损毁合计面积":
            assert score_answer(ref, entry, {})["dimensions"][field + ".category"] == "fail"
            entry["claims"][field]["ref"] = "@s2.area_m2"
            assert score_answer(ref, entry, {}, "v2")["dimensions"][field + ".step"] == "fail"


def test_v2_exclusions_and_campaign_separation(tmp_path):
    ref = dict(input="合成问题", category="知识", source="合成文档", context="甲", reference_output="甲")
    entry = capture("甲，见《合成文档》。")
    annotate(entry, ref, "conclusion")
    src, cap, out = (tmp_path / p for p in ("source", "captures", "out"))
    src.write_bytes(b"{}")
    data = {"scope": "formal_web", "rows": [{**entry, "round": "regression", "id": "item"}]}
    with patch("ddagent.eval.product_review.load_plan", return_value=({"item": ref}, {"合成文档":"甲"})):
        cap.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError, match="rules must match"):
            review_files(src, cap, out, "v2")
        data.update(review_rules="v2", campaign="N11")
        cap.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError, match="rules must match"):
            review_files(src, cap, out)
        review_files(src, cap, out, "v2")
    result = json.loads(out.read_bytes())
    assert result["paired"]["item"]["status"] == ["missing", "pass"]
    assert result["paired"]["item"]["dimensions"]["source_chunk"] == ["excluded", "excluded"]
    for name in ("baseline", "regression"):
        counts = result["rounds"][name]["dimension_counts"]
        assert counts["scored"] == 2 and counts["excluded"] == 1
    entry["answer"] = ""
    assert score_answer(ref, entry, {}, "v2")["dimensions"]["source_chunk"] == "excluded"


def test_actual_chunk_and_conclusion():
    doc = "合成文档"
    ref = dict(input="合成问题", category="知识", source=doc, context="甲 乙", reference_output="支持甲乙")
    docs = {doc: "# 合成文档\n\n## 分段\n\n甲 乙"}
    entry = capture("支持甲乙，见《合成文档》。")
    chunk = dict(rank=2, document=doc, text="分段\n\n甲\xa0乙", sha256=sha256_text("分段\n\n甲\xa0乙"))
    entry.update(retrieved=[chunk], retrieval_session_sha256=entry["session_sha256"], support_excerpts=["甲 乙"])
    annotate(entry, ref, "conclusion")
    annotate(entry, ref, "supported_by_chunk")
    assert score_answer(ref, entry, docs)["status"] == "pass"
    entry["review"]["conclusion"]["passed"] = False
    assert score_answer(ref, entry, docs)["dimensions"]["conclusion"] == "fail"
    chunk["sha256"] = sha256_text("different")
    annotate(entry, ref, "supported_by_chunk")
    assert score_answer(ref, entry, docs)["dimensions"]["source_chunk"] == "fail"
    entry.pop("retrieved")
    assert score_answer(ref, entry, docs)["dimensions"]["source_chunk"] == "missing"
    entry = capture("支持甲乙。")
    assert score_answer(ref, entry, docs)["dimensions"]["cited_document"] == "fail"
    ref["reference_output"] = "比率 88%。"
    assert score_answer(ref, entry, docs)["dimensions"]["reference_percentages"] == "fail"


def test_refusal_reason_and_invented_estimate():
    ref = dict(input="合成问题", category="拒答", reference_output="应说明资料缺失并拒绝估数")
    entry = capture("影像没有这项资料，需查现场记录。")
    for name in ("boundary_explained", "no_invented_claim"):
        annotate(entry, ref, name)
    assert score_answer(ref, entry, {})["status"] == "pass"
    entry = capture("没有这项资料，但我估计有九十人。")
    annotate(entry, ref, "boundary_explained")
    assert score_answer(ref, entry, {})["status"] == "missing"
    annotate(entry, ref, "no_invented_claim", False)
    assert score_answer(ref, entry, {})["dimensions"]["no_invented_number"] == "fail"
    entry["review"]["no_invented_claim"]["answer_sha256"] = "changed"
    with pytest.raises(ValueError, match="unbound"):
        score_answer(ref, entry, {})


def test_two_rounds_and_session_uniqueness(tmp_path):
    ref, entry = make_numeric({"level_1_count": 0}, "单项")
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(entry.pop("receipt")), encoding="utf-8")
    entry.update(round="baseline", id="item", receipt_file=dict(path=receipt.name, sha256=sha256_file_uncached(receipt)))
    src, cap, out = (tmp_path / x for x in ("source", "capture", "result"))
    src.write_bytes(b"{}")
    data = {"scope": "formal_web", "rows": [entry]}
    with patch("ddagent.eval.product_review.load_plan", return_value=({"item": ref, "absent": ref}, {})):
        cap.write_text(json.dumps(data), encoding="utf8")
        review_files(src, cap, out)
        report = json.loads(out.read_bytes())
        assert report["rounds"]["baseline"]["planned"] == 2
        assert report["paired"]["item"]["dimensions"]["level_1_count.value"] == ["pass", "missing"]
        assert report["paired"]["absent"]["dimensions"]["level_1_count.value"] == ["missing", "missing"]
        data["rows"].append({**entry, "round": "regression"})
        cap.write_text(json.dumps(data), encoding="utf8")
        with pytest.raises(ValueError, match="reused conversation"):
            review_files(src, cap, out)
