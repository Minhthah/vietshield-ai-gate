"""Nạp `hard_cases.jsonl` (viết tay, KHÔNG có offset) và tự tìm offset của từng entity.

Định dạng mỗi dòng:
    {"text": "...", "entities": [{"type": "VN_PHONE", "value": "090 123 4567"}], "action": "MASK_AND_ALLOW"}
Tùy chọn cho từng entity:
    "occurrence": 2       -> lấy lần xuất hiện thứ 2 (đếm từ 1) khi `value` xuất hiện nhiều lần
    "occurrence": "all"   -> mỗi lần xuất hiện là một entity
SOURCE_CODE / PROMPT_INJECTION (tín hiệu cấp văn bản) có thể bỏ `value`.

    python benchmarks/load_hard_cases.py --validate [--file benchmarks/hard_cases.jsonl]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_FILE = HERE / "hard_cases.jsonl"
EXAMPLE_FILE = HERE / "hard_cases.example.jsonl"

VALID_TYPES = {"VN_PERSON", "VN_ADDRESS", "ORG_NAME", "MEDICAL_INFO", "FINANCIAL_INFO", "VN_CCCD", "VN_PHONE",
               "VN_TAX_ID", "BANK_CARD", "SECRET_KEY", "SOURCE_CODE", "PROMPT_INJECTION", "EMAIL", "DATE_OF_BIRTH"}
VALID_ACTIONS = {"ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK"}
SIGNAL_TYPES = {"SOURCE_CODE", "PROMPT_INJECTION"}


class HardCaseError(ValueError):
    pass


def _find_all(text: str, value: str) -> list[int]:
    out, i = [], text.find(value)
    while i != -1:
        out.append(i)
        i = text.find(value, i + 1)
    return out


def parse_line(lineno: int, raw: str) -> dict:
    try:
        row = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HardCaseError(f"dòng {lineno}: JSON không hợp lệ ({exc.msg}, cột {exc.colno})") from exc
    for key in ("text", "entities", "action"):
        if key not in row:
            raise HardCaseError(f"dòng {lineno}: thiếu trường '{key}'")
    text = row["text"]
    if row["action"] not in VALID_ACTIONS:
        raise HardCaseError(f"dòng {lineno}: action '{row['action']}' không hợp lệ (cần một trong {sorted(VALID_ACTIONS)})")
    entities = []
    for k, ent in enumerate(row["entities"], 1):
        etype, value = ent.get("type"), ent.get("value")
        if etype not in VALID_TYPES:
            raise HardCaseError(f"dòng {lineno}, entity {k}: type '{etype}' không hợp lệ")
        if value in (None, ""):
            if etype in SIGNAL_TYPES:
                entities.append({"type": etype, "start": 0, "end": len(text), "value": None})
                continue
            raise HardCaseError(f"dòng {lineno}, entity {k} ({etype}): thiếu 'value'")
        hits = _find_all(text, value)
        if not hits:
            raise HardCaseError(f"dòng {lineno}, entity {k} ({etype}): không tìm thấy value {value!r} trong text")
        occ = ent.get("occurrence")
        if occ == "all":
            chosen = hits
        elif occ is None:
            if len(hits) > 1:
                raise HardCaseError(
                    f"dòng {lineno}, entity {k} ({etype}): value {value!r} xuất hiện {len(hits)} lần — "
                    "thêm \"occurrence\": <số thứ tự> hoặc \"occurrence\": \"all\""
                )
            chosen = hits
        elif isinstance(occ, int) and 1 <= occ <= len(hits):
            chosen = [hits[occ - 1]]
        else:
            raise HardCaseError(f"dòng {lineno}, entity {k} ({etype}): occurrence={occ!r} không hợp lệ (có {len(hits)} lần)")
        entities += [{"type": etype, "start": s, "end": s + len(value), "value": value} for s in chosen]
    return {"id": row.get("id") or f"hard-{lineno:03d}", "source": "hard", "category": row.get("category", "hard"),
            "text": text, "entities": entities, "action": row["action"], "note": row.get("note", "")}


def load(path: Path = DEFAULT_FILE) -> list[dict]:
    """Nạp toàn bộ; gom TẤT CẢ lỗi rồi báo một lần (dễ sửa file)."""
    rows, errors = [], []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("//"):
            continue
        try:
            rows.append(parse_line(lineno, raw))
        except HardCaseError as exc:
            errors.append(str(exc))
    if errors:
        raise HardCaseError(f"{path.name}: {len(errors)} lỗi\n  - " + "\n  - ".join(errors))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(DEFAULT_FILE))
    ap.add_argument("--validate", action="store_true", help="chỉ kiểm tra file, in thống kê")
    args = ap.parse_args()
    path = Path(args.file)
    if not path.exists():
        print(f"Chưa có {path}. Xem mẫu định dạng ở {EXAMPLE_FILE.name}.")
        return 2
    try:
        rows = load(path)
    except HardCaseError as exc:
        print(exc)
        return 1
    by_action: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for r in rows:
        by_action[r["action"]] = by_action.get(r["action"], 0) + 1
        for e in r["entities"]:
            by_type[e["type"]] = by_type.get(e["type"], 0) + 1
    print(f"OK: {len(rows)} mẫu hợp lệ trong {path.name}")
    print("action:", json.dumps(by_action, ensure_ascii=False))
    print("entity:", json.dumps(by_type, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
