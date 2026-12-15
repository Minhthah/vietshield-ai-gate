"""Log an toàn: KHÔNG BAO GIỜ ghi prompt_text hay `original`.

Chỉ ghi độ dài, loại entity và SHA-256 rút gọn (đủ để đối chiếu hai request
giống nhau khi debug, không đủ để khôi phục nội dung).
"""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable

logger = logging.getLogger("detection_engine")


def short_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")


def log_inspection(
    request_id: str,
    text: str,
    entity_types: Iterable[str],
    action: str,
    latency_ms: float,
    degraded: str | None = None,
) -> None:
    level = logging.WARNING if degraded else logging.INFO
    logger.log(
        level,
        "inspect request_id=%s len=%d sha=%s action=%s types=%s latency_ms=%.2f degraded=%s",
        request_id,
        len(text),
        short_digest(text),
        action,
        ",".join(sorted(set(entity_types))) or "-",
        latency_ms,
        degraded or "no",
    )
