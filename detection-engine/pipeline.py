"""Điều phối các tầng phát hiện. Dùng chung cho API (async) và benchmark (sync)."""
from __future__ import annotations

from time import perf_counter

from starlette.concurrency import run_in_threadpool

import merger
import tier1_fast_filter as tier1
import tier3_owasp_guard as tier3
from config import Settings
from findings import Finding
from merger import SIGNAL_TYPES, MergeConfig
from schemas import InspectRequest, InspectResponse
from textnorm import sanitize_unicode
from tier2_vn_ner import Tier2Manager

TIER_KEYS = frozenset({"t1", "t2", "t3"})


def tier2_input(text: str, findings: list[Finding]) -> str:
    """Văn bản đưa vào Tầng 2: các span Tầng 1 đã che được thay bằng dấu cách CÙNG ĐỘ DÀI.

    Giữ nguyên độ dài => offset của Tầng 2 vẫn khớp văn bản gốc; mô hình không phải xử lý
    (và không thấy) CCCD/SĐT/thẻ mà Tầng 1 đã chắc chắn.
    """
    spans = sorted((f.start, f.end) for f in findings if f.tier.startswith("T1") and f.type not in SIGNAL_TYPES)
    if not spans:
        return text
    parts, cursor = [], 0
    for s, e in spans:
        if s < cursor:
            s = cursor
        if e <= s:
            continue
        parts.append(text[cursor:s])
        parts.append(" " * (e - s))
        cursor = e
    parts.append(text[cursor:])
    return "".join(parts)


class DetectionPipeline:
    def __init__(self, settings: Settings, tier2_manager: Tier2Manager | None = None) -> None:
        self.settings = settings
        self.tier1_config = tier1.Tier1Config(
            entropy_threshold=settings.entropy_threshold,
            entropy_min_length=settings.entropy_min_length,
            code_score_threshold=settings.code_score_threshold,
        )
        self.merge_config = MergeConfig(
            domestic_hosts=frozenset(h.strip().lower() for h in settings.domestic_ai_hosts.split(",") if h.strip()),
            domestic_suffixes=tuple(s.strip().lower() for s in settings.domestic_ai_suffixes.split(",") if s.strip()),
        )
        self.tier2 = tier2_manager or Tier2Manager(
            settings.tier2_enabled,
            settings.tier2_mode,
            settings.tier2_model_name,
            max_tokens=settings.tier2_max_tokens,
            overlap=settings.tier2_overlap,
            min_score=settings.tier2_min_score,
            max_concurrency=settings.tier2_max_concurrency,
            max_pending=settings.tier2_max_pending,
            max_chunks=settings.tier2_max_chunks,
            warmup=settings.tier2_warmup,
        )

    # ---- các bước dùng chung ----
    def _oversize(self, req: InspectRequest, text: str, started: float) -> InspectResponse | None:
        if len(text) <= self.settings.max_prompt_chars:
            return None
        # Không quét được trọn vẹn thì không thể khẳng định an toàn -> chặn (fail-closed).
        return InspectResponse(
            request_id=req.request_id,
            action="BLOCK",
            risk_score=90,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            detected_entities=[],
            sanitized_text="",
            compliance_tags=["AI_LAW_134_2025_AUDIT"],
            reason=f"Chặn: prompt dài {len(text)} ký tự, vượt giới hạn {self.settings.max_prompt_chars}.",
        )

    def _stage1(self, text: str, tiers: frozenset[str]) -> list[Finding]:
        findings: list[Finding] = []
        if "t1" in tiers:
            findings += tier1.scan(text, self.tier1_config)
        if "t3" in tiers and self.settings.tier3_enabled:
            findings += tier3.analyze(text, self.settings.tier3_threshold).findings()
        return findings

    def _t2_text(self, text: str, findings: list[Finding]) -> str:
        return tier2_input(text, findings) if self.settings.tier2_mask_tier1 else text

    @staticmethod
    def _needs_tier2(findings: list[Finding], mode: str, tiers: frozenset[str]) -> bool:
        # Tầng 1+3 đã dẫn tới BLOCK thì không cần tốn thời gian chạy mô hình.
        return "t2" in tiers and merger.decide_action({f.type for f in findings}, mode) != "BLOCK"

    # ---- sync (benchmark, test) ----
    def inspect(self, req: InspectRequest, tiers: frozenset[str] = TIER_KEYS) -> InspectResponse:
        started = perf_counter()
        text = sanitize_unicode(req.prompt_text)
        if (blocked := self._oversize(req, text, started)) is not None:
            return blocked
        findings: list[Finding] = []
        if text.strip():
            findings = self._stage1(text, tiers)
            if self._needs_tier2(findings, req.mode, tiers):
                findings += self.tier2.detect_sync(self._t2_text(text, findings))[0]
        return merger.build_response(req, text, findings, started, self.merge_config)

    # ---- async (API) ----
    async def inspect_async(self, req: InspectRequest) -> tuple[InspectResponse, str | None]:
        """Trả (response, degraded_reason). degraded_reason != None nghĩa là Tầng 2 bị bỏ qua
        (timeout/bận/đang tải mô hình) và kết quả chỉ dựa trên Tầng 1+3 (hoặc lite)."""
        started = perf_counter()
        text = sanitize_unicode(req.prompt_text)
        if (blocked := self._oversize(req, text, started)) is not None:
            return blocked, None
        findings: list[Finding] = []
        degraded: str | None = None
        if text.strip():
            findings = await run_in_threadpool(self._stage1, text, TIER_KEYS)
            if self._needs_tier2(findings, req.mode, TIER_KEYS):
                t2, degraded = await self.tier2.detect_async(self._t2_text(text, findings), self.settings.tier2_timeout_s)
                findings += t2
        return merger.build_response(req, text, findings, started, self.merge_config), degraded
