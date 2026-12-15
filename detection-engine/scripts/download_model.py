"""Tải trước mô hình Tầng 2 vào cache Hugging Face (dùng khi build Docker hoặc chuẩn bị máy demo).

    python scripts/download_model.py            # tải vào $HF_HOME (mặc định ~/.cache/huggingface)
    HF_HOME=/models python scripts/download_model.py
"""
import os
import sys
import time

from huggingface_hub import snapshot_download

MODEL = os.environ.get("TIER2_MODEL_NAME", "OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1")
# Chỉ những file cần cho suy luận (bỏ README, kết quả train...).
ALLOW = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
         "classification_report.txt"]


def main() -> int:
    t0 = time.perf_counter()
    path = snapshot_download(MODEL, allow_patterns=ALLOW)
    size = sum(os.path.getsize(os.path.join(root, f)) for root, _, files in os.walk(path) for f in files)
    print(f"model={MODEL}\npath={path}\nsize_mb={size / 1e6:.1f}\nseconds={time.perf_counter() - t0:.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
