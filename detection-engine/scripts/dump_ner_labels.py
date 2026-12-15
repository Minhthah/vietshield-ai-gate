"""Đọc nhãn THẬT của mô hình (model.config.id2label) và sinh NER_LABELS.md kèm bảng ánh xạ.

    python scripts/dump_ner_labels.py
"""
import os
import sys
from collections import defaultdict
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from huggingface_hub import hf_hub_download  # noqa: E402
from transformers import AutoConfig, AutoTokenizer  # noqa: E402

from tier2_vn_ner import LABEL_TO_TYPE, UNMAPPED_LABELS  # noqa: E402

MODEL = os.environ.get("TIER2_MODEL_NAME", "OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1")


def main() -> None:
    cfg = AutoConfig.from_pretrained(MODEL)
    tok = AutoTokenizer.from_pretrained(MODEL, use_fast=True)
    id2label = {int(k): v for k, v in cfg.id2label.items()}
    by_entity: dict[str, list[str]] = defaultdict(list)
    for i in sorted(id2label):
        lab = id2label[i]
        ent = lab.split("-", 1)[1] if "-" in lab else lab
        by_entity[ent].append(f"{i}:{lab}")
    try:
        report = Path(hf_hub_download(MODEL, "classification_report.txt")).read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        report = f"(không tải được classification_report.txt: {type(exc).__name__})"

    lines = [
        "# Nhãn NER của mô hình Tầng 2",
        "",
        f"Mô hình: `{MODEL}` (kiến trúc `{cfg.model_type}`, {len(id2label)} nhãn BIO, "
        f"tokenizer `{type(tok).__name__}`, is_fast={tok.is_fast}).",
        "File này do `scripts/dump_ner_labels.py` sinh tự động từ `model.config.id2label`; bảng ánh xạ nằm trong "
        "`tier2_vn_ner.py` (`LABEL_TO_TYPE`, `UNMAPPED_LABELS`).",
        "",
        "**Lưu ý quan trọng:** mô hình KHÔNG có nhãn y tế/bệnh/thuốc. `MEDICAL_INFO` chỉ đến từ heuristic lite.",
        "",
        "## Đã ánh xạ",
        "",
        "| Nhãn mô hình | Type dự án | id (BIO) |",
        "|---|---|---|",
    ]
    for ent in sorted(by_entity):
        if ent in LABEL_TO_TYPE:
            lines.append(f"| `{ent}` | `{LABEL_TO_TYPE[ent]}` | {', '.join(by_entity[ent])} |")
    lines += [
        "",
        "`CITY`/`COUNTY`/`STATE` chỉ được giữ khi nằm trong một cụm địa chỉ có `STREET`/`BUILDINGNUMBER`/"
        "`SECONDARYADDRESS`/`ZIPCODE` hoặc có ≥ 2 phần khác nhau (\"Hà Nội\" đứng một mình không bị che).",
        "",
        "`PASSWORD`/`PIN`/`CVV` → `SECRET_KEY` (gây **BLOCK**) và `DATEOFBIRTH` → `DATE_OF_BIRTH` **chỉ được giữ khi có từ "
        "khóa ngay trước** (mật khẩu/password/pin/cvv...; ngày sinh/DOB...) trong 32 ký tự và không có chữ số khác chen giữa "
        "(`KEYWORD_REQUIRED` trong `tier2_vn_ner.py`). Quyết định nhóm: KHÔNG ánh xạ `AMOUNT`, `SSN`.",
        "",
        "## Chưa ánh xạ (cần nhóm quyết định)",
        "",
        "| Nhãn mô hình | Lý do chưa ánh xạ | id (BIO) |",
        "|---|---|---|",
    ]
    for ent in sorted(by_entity):
        if ent in LABEL_TO_TYPE or ent == "O":
            continue
        reason = UNMAPPED_LABELS.get(ent, "**MỚI — chưa có trong UNMAPPED_LABELS**")
        lines.append(f"| `{ent}` | {reason} | {', '.join(by_entity[ent])} |")
    lines += ["", "## Báo cáo đánh giá của tác giả mô hình (classification_report.txt)", "", "```", report.strip(), "```", ""]
    out = ENGINE / "NER_LABELS.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    missing = sorted(set(by_entity) - set(LABEL_TO_TYPE) - set(UNMAPPED_LABELS) - {"O"})
    stale = sorted((set(LABEL_TO_TYPE) | set(UNMAPPED_LABELS)) - set(by_entity))
    print(f"labels={len(id2label)} entities={len(by_entity) - 1} fast={tok.is_fast} tokenizer={type(tok).__name__}")
    print(f"mapped={sorted(set(by_entity) & set(LABEL_TO_TYPE))}")
    print(f"not_in_tables={missing} stale_in_tables={stale}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
