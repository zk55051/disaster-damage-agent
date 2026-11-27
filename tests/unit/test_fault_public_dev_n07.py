"""Synthetic public contexts exercise N07 selection and actual-receipt binding."""

import copy

import pytest

from ddagent.faults.public_dev import (
    SCALAR19_ALIASES,
    SELECTION_RULE_VERSION,
    PublicPlanUnsupported,
    answer_from_outputs,
    build_public_dev_plan,
    resolve_public_dev_args,
)


def task(*, fields=None, question=None, sar=False, gsd=.3):
    if fields == {"destroyed_building_count": "scalar_count"} and question is None:
        question = "Count totally destroyed buildings."
    return {"split": "dev", "task_id": "invented", "question": question or
            "Count totally destroyed buildings and calculate their total footprint area.",
            "answer_fields": fields or {"destroyed_building_count": "scalar_count",
                                         "destroyed_building_area_m2": "scalar_continuous"},
            "metadata": {"classes": {"building_damage": {"1": "intact", "2": "partially damaged",
                                                          "3": "totally destroyed"}},
                         "input_data": {"pre_image": {"image_path": "@in.pre_image.image_path",
                                                       "modality": "optical", "pixel_size_m": gsd},
                                        "post_image": {"image_path": "@in.post_image.image_path",
                                                       "modality": "sar" if sar else "optical"}}}}


def truck_task():
    result = task(fields={"destroyed_building_area_m2": "scalar_continuous",
                          "debris_volume_m3": "scalar_continuous", "truck_trips_count": "scalar_count"},
                  question="Estimate truck trips for totally destroyed buildings, assuming an average "
                           "debris depth of 4 meters and a truck capacity of 18 cubic meters.")
    result["metadata"]["scalar_constants"] = {"height": {"role": "depth_m", "value": 4.},
                                              "load": {"role": "capacity_m3", "value": 18.}}
    return result


def ratio_task():
    return task(fields={"destroyed_building_pct": "ratio_pct", "destroyed_building_ratio": "ratio_pct"},
                question="What is the percentage of destroyed building area relative to intact building area?")


def unsupported(context, scenario, reason):
    with pytest.raises(PublicPlanUnsupported) as exc:
        build_public_dev_plan(context, scenario)
    assert exc.value.reason == reason
    assert str(exc.value) == reason


def test_complete_chain_and_prefill_minimum_are_different():
    context = truck_task()
    before = copy.deepcopy(context)
    plan = build_public_dev_plan(context, "F04")
    assert [c["tool"] for c in plan["calls"]] == [
        "seg_building_damage", "ras_area", "calc_volume", "logi_truck_trips"]
    assert [c["key"] for c in plan["prefill_calls"]] == ["seg", "area"]
    assert plan["fault_target_key"] == "area"
    assert plan["selection_rule_version"] == SELECTION_RULE_VERSION
    assert plan["calls"][2]["args"] == {"area_m2": "$ref:area.area_m2", "depth_m": "@public.height"}
    assert plan["calls"][3]["args"] == {"volume_m3": "$ref:volume.volume_m3", "capacity_m3": "@public.load"}
    assert {e["role"] for e in plan["constant_evidence"]} == {"depth_m", "capacity_m3"}
    assert context == before
    plan["prefill_calls"][1]["args"]["classes"].append(2)
    assert plan["calls"][1]["args"]["classes"] == [3]


@pytest.mark.parametrize("scenario", ["F01", "F02", "F03", "F06"])
def test_segmentation_fault_has_no_unnecessary_statistics_in_prefill(scenario):
    plan = build_public_dev_plan(truck_task(), scenario)
    assert len(plan["calls"]) == 4
    assert [c["key"] for c in plan["prefill_calls"]] == ["seg"]


def test_area_and_count_both_contribute_to_full_answer():
    plan = build_public_dev_plan(task(), "F07")
    assert [c["tool"] for c in plan["calls"]] == ["seg_building_damage", "ras_area", "ras_vectorize"]
    assert plan["answer_refs"] == {"destroyed_building_count": "$vector.count",
                                    "destroyed_building_area_m2": "$area.area_m2"}
    answer, evidence = answer_from_outputs(plan, {
        "area": {"status": "ok", "step": 6, "result": {"area_m2": 23.4}},
        "vector": {"status": "ok", "step": 8, "result": {"count": 7}}})
    assert answer == {"destroyed_building_count": 7, "destroyed_building_area_m2": 23.4}
    assert evidence == {"destroyed_building_count": "@s8.count", "destroyed_building_area_m2": "@s6.area_m2"}


def test_count_only_is_relevant_statistic_not_unrelated_area():
    plan = build_public_dev_plan(task(fields={"destroyed_building_count": "scalar_count"}), "F08")
    assert [c["tool"] for c in plan["calls"]] == ["seg_building_damage", "ras_vectorize"]
    assert plan["answer_refs"] == {"destroyed_building_count": "$area.count"}


def test_explicit_partial_and_destroyed_union_and_volume():
    context = task(fields={"damaged_debris_volume_m3": "scalar_continuous"},
                   question="Estimate debris volume of damaged buildings (partially damaged and destroyed), "
                            "assuming an average debris height of 4 meters.")
    context["metadata"]["scalar_constants"] = {"depth": {"role": "depth_m", "value": 4}}
    plan = build_public_dev_plan(context, "F04")
    assert plan["calls"][1]["args"]["classes"] == [2, 3]
    assert plan["answer_refs"] == {"damaged_debris_volume_m3": "$volume.volume_m3"}


def test_real_ratio_uses_two_distinct_statistics_and_every_dependency():
    plan = build_public_dev_plan(ratio_task(), "F10")
    assert [c["key"] for c in plan["prefill_calls"]] == ["seg", "area", "area_2", "div"]
    assert plan["calls"][1]["args"]["classes"] == [3]
    assert plan["calls"][2]["args"]["classes"] == [1]
    assert plan["calls"][3]["args"] == {"a": "$area.area_m2", "b": "$area_2.area_m2"}
    assert set(plan["answer_refs"].values()) == {"$div.ratio"}
    assert plan["answer_representation"] == "dimensionless_fraction"


@pytest.mark.parametrize("question", [
    "What is intact building area relative to destroyed building area?",
    "What is destroyed building count relative to intact building area?",
    "What is destroyed building area relative to intact building count?",
])
def test_ratio_direction_and_area_units_must_be_explicit(question):
    context = ratio_task()
    context["question"] = question
    unsupported(context, "F10", "unsupported_or_ambiguous_question_grammar")


def test_scalar_provenance_and_public_sources_are_preserved():
    args = build_public_dev_plan(truck_task(), "F04")["calls"][2]["args"]
    outputs = {"area": {"status": "ok", "step": 11, "result": {"area_m2": 144.}}}
    assert resolve_public_dev_args(args, outputs) == {"area_m2": "@s11.area_m2", "depth_m": "@public.height"}
    assert resolve_public_dev_args(["$area.area_m2", 2], outputs) == [144., 2]


@pytest.mark.parametrize("obs", [{"status": "failed", "step": 2, "result": {"area_m2": 3}},
                                  {"status": "ok", "step": None, "result": {"area_m2": 3}}])
def test_unsuccessful_or_unrecorded_result_cannot_be_evidence(obs):
    with pytest.raises(ValueError):
        resolve_public_dev_args("$ref:area.area_m2", {"area": obs})


def test_scripted_missing_outputs_fail_closed_or_explicitly_null():
    plan = build_public_dev_plan(truck_task(), "F04")
    with pytest.raises(KeyError):
        answer_from_outputs(plan, {})
    answer, evidence = answer_from_outputs(plan, {}, allow_missing=True)
    assert all(v is None for v in answer.values())
    assert all(v.startswith("reason:") for v in evidence.values())


@pytest.mark.parametrize("value", [True, float("nan"), -1, 1.2])
def test_invalid_count_receipt_is_not_a_scripted_answer(value):
    plan = build_public_dev_plan(task(fields={"destroyed_building_count": "scalar_count"}), "F07")
    with pytest.raises(ValueError):
        answer_from_outputs(plan, {"area": {"status": "ok", "step": 2, "result": {"count": value}}})


def test_actual_tools_are_required_including_ceiling_truck_tool():
    aliases = SCALAR19_ALIASES - {"logi_truck_trips"}
    with pytest.raises(PublicPlanUnsupported, match="required_tool_not_in_runtime_surface"):
        build_public_dev_plan(truck_task(), "F04", tool_aliases=aliases)


@pytest.mark.parametrize("scenario,reason", [
    ("F05", "f05_requires_sar_post_image"),
    ("F09", "f09_no_complete_supported_answer_chain"),
    ("F10", "scenario_not_in_answer_chain"),
    ("unknown", "unknown_scenario"),
])
def test_scenario_selection_does_not_add_unrelated_calls(scenario, reason):
    unsupported(task(), scenario, reason)


def test_sar_candidate_reaches_p2_but_role_swap_would_not_reach_p3():
    context = task(sar=True)
    plan = build_public_dev_plan(context, "F05")
    assert plan["calls"][0]["tool"] == "seg_building_damage_opt_sar"
    unsupported(context, "F06", "f06_swap_would_hit_modality_before_role")


@pytest.mark.parametrize("gsd", [0, -1, True, None, float("inf")])
def test_invalid_gsd_not_guessed(gsd):
    unsupported(task(gsd=gsd), "F04", "missing_or_invalid_declared_gsd")


def test_documented_point_eight_is_not_an_injection_for_point_eight_scene():
    unsupported(task(gsd=.8), "F04", "f04_injected_gsd_equals_declared_gsd")


def test_class_ids_are_checked_against_public_semantics():
    context = task()
    context["metadata"]["classes"]["building_damage"]["3"] = "intact"
    unsupported(context, "F04", "unsupported_building_damage_class_semantics")


def test_ambiguous_damage_word_is_not_a_class_union_guess():
    context = task(fields={"damaged_building_area_m2": "scalar_continuous"},
                   question="Calculate area of damaged buildings.")
    unsupported(context, "F04", "unsupported_or_ambiguous_question_grammar")


def test_destroyed_field_does_not_silently_drop_requested_partial_damage():
    context = task(question="Calculate the total area of damaged buildings (partially damaged and destroyed).")
    unsupported(context, "F04", "question_field_selection_mismatch")


@pytest.mark.parametrize("suffix", [" except one building", " not destroyed", " within 40 meters"])
def test_extra_question_selection_or_operation_fails_closed(suffix):
    context = task(question="Count totally destroyed buildings" + suffix)
    with pytest.raises(PublicPlanUnsupported):
        build_public_dev_plan(context, "F04")


@pytest.mark.parametrize("replacement", [None, {"depth": {"role": "depth_m", "value": 5}},
                                         {"depth": {"role": "depth_m", "value": True}}])
def test_constants_need_matching_exact_public_question_source(replacement):
    context = truck_task()
    context["metadata"]["scalar_constants"] = replacement
    with pytest.raises(PublicPlanUnsupported):
        build_public_dev_plan(context, "F04")


def test_approximate_question_does_not_validate_metadata_constant():
    context = truck_task()
    context["question"] = context["question"].replace("an average debris depth", "approximately an average debris depth")
    with pytest.raises(PublicPlanUnsupported, match="unsupported_or_ambiguous_question_grammar"):
        build_public_dev_plan(context, "F04")


def test_test_split_and_raw_image_paths_are_refused():
    context = task()
    context["split"] = "test"
    unsupported(context, "F04", "development_tasks_only")
    context = task()
    context["metadata"]["input_data"]["pre_image"]["image_path"] = "D:/images/arbitrary.tif"
    unsupported(context, "F04", "invalid_public_image_handle")


def test_task_identifiers_have_no_effect_on_selection_or_plan():
    context = truck_task()
    first = build_public_dev_plan(context, "F04")
    context.update(task_id="another-invented-id", sample_id="another-scene", event_id="another-event")
    assert build_public_dev_plan(context, "F04") == first


@pytest.mark.parametrize("question", [
    "Calculate the average footprint area of totally destroyed buildings.",
    "Calculate the median footprint area of totally destroyed buildings.",
    "Calculate the total roof area of totally destroyed buildings.",
    "Calculate the total footprint area of totally destroyed buildings near the river.",
    "Calculate the total footprint area of totally destroyed buildings in the northern quadrant.",
    "Calculate the total footprint area of totally destroyed buildings taller than 10 meters.",
    "Calculate the total footprint area of totally destroyed buildings unless they contain shelters.",
    "Calculate the total footprint area of totally destroyed buildings only if fire is visible.",
    "For each totally destroyed building, calculate its footprint area.",
    "Calculate the total footprint area of buildings that may be totally destroyed.",
    "Calculate the total footprint area of totally destroyed or intact buildings.",
    "Calculate the total footprint area of destroyed buildings and surviving buildings.",
    "Calculate the total footprint area of totally destroyed buildings. Then count intact buildings.",
])
def test_full_question_grammar_rejects_unimplemented_statistic_or_subset(question):
    context = task(fields={"destroyed_building_area_m2": "scalar_continuous"}, question=question)
    unsupported(context, "F04", "unsupported_or_ambiguous_question_grammar")


@pytest.mark.parametrize("question", [
    "What is the destroyed building area near the river relative to intact building area?",
    "What is the average destroyed building area relative to intact building area?",
    "What is destroyed building area relative to intact building area only if fire is visible?",
])
def test_ratio_also_requires_complete_implemented_question(question):
    context = ratio_task()
    context["question"] = question
    unsupported(context, "F10", "unsupported_or_ambiguous_question_grammar")


def test_total_footprint_area_is_a_positive_grammar_case():
    context = task(fields={"destroyed_building_area_m2": "scalar_continuous"},
                   question="Calculate the total footprint area of totally destroyed buildings.")
    plan = build_public_dev_plan(context, "F04")
    assert plan["question_grammar"] == {"rule": "total_area", "operation": "area", "scope": "destroyed"}
    assert plan["answer_refs"] == {"destroyed_building_area_m2": "$area.area_m2"}


@pytest.mark.parametrize("question,fields,operation", [
    ("Estimate the area and count of totally destroyed buildings.",
     {"destroyed_building_area_m2": "scalar_continuous", "destroyed_building_count": "scalar_count"},
     "area_count"),
    ("Estimate the area of totally destroyed buildings.",
     {"destroyed_building_area_m2": "scalar_continuous"}, "area"),
])
def test_estimate_area_clauses_have_explicit_collective_semantics(question, fields, operation):
    plan = build_public_dev_plan(task(fields=fields, question=question), "F07")
    assert plan["question_grammar"]["operation"] == operation
    assert set(plan["answer_refs"]) == set(fields)


def test_question_quantity_must_agree_with_answer_schema():
    context = task(fields={"destroyed_building_area_m2": "scalar_continuous"},
                   question="Estimate the total volume of debris generated by totally destroyed buildings, "
                            "assuming an average debris height of 4 meters.")
    unsupported(context, "F04", "question_field_operation_mismatch")


def test_count_only_gsd_does_not_inject_a_fault_affecting_the_answer():
    unsupported(task(fields={"destroyed_building_count": "scalar_count"}),
                "F04", "f04_gsd_cannot_affect_count_only_answer")


def test_permitted_intermediate_fields_do_not_drop_requested_final_quantity():
    context = truck_task()
    context["answer_fields"].pop("truck_trips_count")
    unsupported(context, "F04", "question_field_operation_mismatch")


def test_malformed_public_metadata_has_a_stable_selection_reason():
    context = task()
    context["metadata"]["input_data"] = None
    unsupported(context, "F04", "invalid_public_input_data")
    context = task()
    context["answer_fields"] = {None: "scalar_count"}
    unsupported(context, "F04", "invalid_public_context")
