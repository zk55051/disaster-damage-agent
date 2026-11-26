"""Frozen prompt rendering, including literal placeholders inside user data."""

import shutil
from pathlib import Path

from ddagent.agent.prompts import RUNTIME, prompt_templates_sha256, render_user_message, rendered_sha256
from ddagent.hashing import sha256_text

ROOT = Path(__file__).resolve().parents[2]


def test_render_snapshot_and_hashes():
    data = {"question": "Estimate synthetic area.", "metadata": {"input_data": {
        "pre_image": {"image_path": "@in.pre_image.image_path", "pixel_size_m": .3}}},
        "answer_fields": {"area": "scalar_continuous"}, "answer_format": {}}
    text = render_user_message(data, "s-0123456789abcdef")
    assert text == (ROOT / "tests/snapshots/agent_user_message.txt").read_text(encoding="utf-8")
    assert "{{" not in text and text.endswith("\n") and not text.endswith("\n\n")
    assert 'Format: <Answer>{"field_name_1": value1, "field_name_2": value2}</Answer>' in text
    assert rendered_sha256(text) == sha256_text(text)


def test_single_scan_and_group_independence():
    data = {"question": "{{SESSION}} {{RULES_BLOCK}} {{CONTEXT}}",
            "metadata": {"note": "{{QUESTION}} {{ANSWER_FIELDS}} 中文"},
            "answer_fields": {"{{SESSION}}": "scalar_count"}, "answer_format": {}}
    text = render_user_message(data, "s-0123456789abcdef")
    assert "Question: {{SESSION}} {{RULES_BLOCK}} {{CONTEXT}}" in text
    assert '"note": "{{QUESTION}} {{ANSWER_FIELDS}} 中文"' in text
    assert '  - "{{SESSION}}": integer' in text
    assert '"session": "s-0123456789abcdef"' in text
    assert len({render_user_message({**data, "group": group}, "same") for group in ("G1", "G2", "G3")}) == 1


def test_template_hash_changes_and_blank_line_contract(tmp_path):
    shutil.copytree(RUNTIME, tmp_path / "runtime")
    directory = tmp_path / "runtime"
    before = prompt_templates_sha256(template_dir=directory)
    rules = directory / "rules_block.md"
    rules.write_text("\n \t\n  keep indentation\n \n", encoding="utf-8")
    assert prompt_templates_sha256(template_dir=directory) != before
    data = {"question": "\n \n  indented question\n\t\n", "metadata": {}, "answer_fields": {}}
    text = render_user_message(data, "same", template_dir=directory)
    assert "RULES:\n  keep indentation\n\nANSWER FORMAT:" in text
    assert "Question:   indented question\n" in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    before = prompt_templates_sha256(template_dir=directory)
    template = directory / "agent_user_template.md"
    template.write_text(template.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert prompt_templates_sha256(template_dir=directory) != before


def test_demo_rules_match_exactly():
    rule_lines = (RUNTIME / "rules_block.md").read_text(encoding="utf-8").splitlines()
    demo_lines = (RUNTIME / "agentarts_demo_agent_system.md").read_text(encoding="utf-8").splitlines()
    for number in range(1, 9):
        assert [line for line in rule_lines if line.startswith(f"R{number}.")] == [
            line for line in demo_lines if line.startswith(f"R{number}.")]


def test_n05_rules_are_identical_in_each_rendered_group():
    context = {"question": "Count synthetic damage.", "metadata": {},
               "answer_fields": {"count": "scalar_count"}, "answer_format": {}}
    blocks = []
    for group in ("G1", "G2", "G3"):
        message = render_user_message({**context, "group": group}, "s-0123456789abcdef")
        blocks.append(message.split("\nRULES:\n", 1)[1].split("\nANSWER FORMAT:\n", 1)[0].strip())
    assert blocks == [(RUNTIME / "rules_block.md").read_text(encoding="utf-8").strip()] * 3
    rules = blocks[0]
    assert 'Report the count as "损毁连通区域（矢量要素）个数"' in rules
    assert "In vector mode, vec_connected_components returns the number of vector features." in rules
    assert "do not describe polygon merging, exact building counts, or algorithms beyond the tool output" in rules
    assert '{"<answer_field>": "@s2.count"}' in rules
    assert "must not be an object, list, or number" in rules
    assert 'never wrap a reference in {"value_ref": "..."}' in rules
    assert "For a scalar_dict answer, preserve its key structure" in rules
    assert 'For a field or leaf you leave null, write "reason:<short reason>".' in rules
    demo = (RUNTIME / "agentarts_demo_agent_system.md").read_text(encoding="utf-8")
    assert "数量为类别3矢量化后的连通区域（要素）个数，不是精确建筑栋数；面积为按像元估算的面积。" in demo
