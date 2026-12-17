"""Test cách ghi dataset_template.jsonl: escape tiền tố token Slack giả nhưng giữ nguyên nội dung và offset.

    python -m pytest benchmarks/test_build_dataset.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_dataset  # noqa: E402

DEFAULT_SEED = 20261215
DATASET = HERE / "dataset_template.jsonl"
RAW_SLACK_PREFIX = re.compile(r"xox[a-z]-")


def _assert_offsets(row: dict) -> None:
    for e in row["entities"]:
        if e.get("start") is not None and e.get("value") is not None:  # SOURCE_CODE/PROMPT_INJECTION: value=None
            assert row["text"][e["start"]:e["end"]] == e["value"], (row.get("id"), e)


@pytest.mark.parametrize("token", ["xoxb-1234-5678-abcDEF", "xoxp-9-9-z", "xoxa-2-x", "xoxB-1-y"])
def test_escaped_line_roundtrips_with_same_content_and_offsets(token):
    text = f"Token: {token} và chuỗi thường xo-xo, xox-1"
    start = text.index(token)
    row = {"id": "t", "text": text,
           "entities": [{"type": "SECRET_KEY", "start": start, "end": start + len(token), "value": token}],
           "action": "BLOCK"}
    line = build_dataset.dumps_jsonl_line(row)
    assert not re.search(r"xox[A-Za-z]-", line)
    assert "\\u002d" in line
    assert "xox-1" in line  # không phải "xox" + chữ cái thì giữ nguyên
    assert json.loads(line) == row
    _assert_offsets(json.loads(line))


@pytest.fixture(scope="module")
def generated_rows() -> list[dict]:
    rows, _ = build_dataset.build(DEFAULT_SEED)
    return rows


def test_generated_dataset_roundtrips(generated_rows):
    assert any(RAW_SLACK_PREFIX.search(r["text"]) for r in generated_rows), "dataset phải có token Slack giả để test có nghĩa"
    for r in generated_rows:
        line = build_dataset.dumps_jsonl_line(r)
        assert not RAW_SLACK_PREFIX.search(line), r["id"]
        loaded = json.loads(line)
        assert loaded == r, r["id"]
        _assert_offsets(loaded)


def test_committed_dataset_file_is_escaped_and_matches_generator(generated_rows):
    raw = DATASET.read_text(encoding="utf-8")
    assert not RAW_SLACK_PREFIX.search(raw)
    lines = [l for l in raw.splitlines() if l.strip()]
    assert lines == [build_dataset.dumps_jsonl_line(r) for r in generated_rows]
    for line in lines:
        _assert_offsets(json.loads(line))
