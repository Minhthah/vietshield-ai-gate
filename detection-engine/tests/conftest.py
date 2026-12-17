import os
import sys
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

# Bộ test thường chạy Tầng 2 ở chế độ lite: nhanh, không cần mạng, kết quả xác định.
os.environ.setdefault("TIER2_MODE", "lite")
os.environ.setdefault("TIER2_PRELOAD", "false")

MODEL_NAME = "OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1"


def model_available() -> bool:
    """Chỉ chạy test @pytest.mark.model khi đã cài transformers VÀ mô hình có sẵn trong cache."""
    try:
        from huggingface_hub import try_to_load_from_cache
        import transformers  # noqa: F401
    except ImportError:
        return False
    path = try_to_load_from_cache(MODEL_NAME, "model.safetensors")
    return isinstance(path, str) and os.path.exists(path)


def pytest_collection_modifyitems(config, items):
    if model_available():
        return
    skip = pytest.mark.skip(reason="mô hình chưa tải (xem README: download_model.py)")
    for item in items:
        if "model" in item.keywords:
            item.add_marker(skip)
