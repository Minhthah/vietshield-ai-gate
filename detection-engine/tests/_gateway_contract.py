"""Nạp gateway-proxy/schemas.py ở chế độ CHỈ ĐỌC để kiểm tra hợp đồng không bị lệch."""
import importlib.util
from pathlib import Path
from types import ModuleType

GATEWAY_SCHEMAS = Path(__file__).resolve().parents[2] / "gateway-proxy" / "schemas.py"


def load_gateway_schemas() -> ModuleType | None:
    if not GATEWAY_SCHEMAS.exists():
        return None
    spec = importlib.util.spec_from_file_location("gateway_schemas", GATEWAY_SCHEMAS)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
