"""Gộp kết quả 3 tầng -> InspectResponse.

Các bước:
1. Tách "tín hiệu cấp văn bản" (SOURCE_CODE, PROMPT_INJECTION) khỏi "thực thể che được".
   Tín hiệu không tham gia khử chồng lấn (một đoạn code có thể chứa CCCD bên trong).
2. Khử span chồng lấn của thực thể che được: ưu tiên Tầng 1 > Tầng 3 > Tầng 2,
   cùng tầng thì span dài hơn thắng, bằng nhau thì độ tin cậy cao hơn thắng.
3. Đánh token theo thứ tự xuất hiện, đếm riêng từng loại; cùng giá trị -> cùng token.
4. Quyết định action theo quy tắc + mode, tính risk_score, compliance_tags, reason.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from time import perf_counter

from findings import Finding
from schemas import DetectedEntity, InspectRequest, InspectResponse

SIGNAL_TYPES = frozenset({"SOURCE_CODE", "PROMPT_INJECTION"})
BLOCK_TYPES = frozenset({"PROMPT_INJECTION", "SECRET_KEY"})
# PII cá nhân -> MASK_AND_ALLOW
PII_TYPES = frozenset(
    {"VN_PERSON", "VN_ADDRESS", "ORG_NAME", "MEDICAL_INFO", "FINANCIAL_INFO", "VN_CCCD", "VN_PHONE", "VN_TAX_ID", "BANK_CARD",
     "EMAIL", "DATE_OF_BIRTH"}
)
# Dữ liệu cá nhân nhạy cảm (Luật 91/2025): CCCD, sức khỏe, tài chính.
SENSITIVE_TYPES = frozenset({"VN_CCCD", "MEDICAL_INFO", "FINANCIAL_INFO", "BANK_CARD"})
NUMERIC_TYPES = frozenset({"VN_CCCD", "VN_PHONE", "VN_TAX_ID", "BANK_CARD", "DATE_OF_BIRTH"})

TOKEN_PREFIX: dict[str, str] = {
    "VN_PERSON": "PERSON",
    "VN_CCCD": "VN_ID",
    "VN_PHONE": "PHONE",
    "VN_TAX_ID": "TAX_ID",
    "BANK_CARD": "BANK_CARD",
    "ORG_NAME": "ORG",
    "MEDICAL_INFO": "MEDICAL",
    "VN_ADDRESS": "ADDRESS",
    "FINANCIAL_INFO": "FINANCIAL",
    "EMAIL": "EMAIL",
    "DATE_OF_BIRTH": "DOB",
}
FIXED_TOKEN: dict[str, str] = {
    "SECRET_KEY": "[REDACTED_KEY]",
    "SOURCE_CODE": "[SOURCE_CODE]",
    "PROMPT_INJECTION": "[PROMPT_INJECTION]",
}

TIER_RANK: dict[str, int] = {"T1_REGEX": 0, "T1_ENTROPY": 1, "T3_OWASP": 2, "T2_NER": 3}

# Trọng số rủi ro cho MASK_AND_ALLOW (40-80).
MASK_WEIGHT: dict[str, int] = {
    "BANK_CARD": 65,
    "MEDICAL_INFO": 65,
    "VN_CCCD": 60,
    "FINANCIAL_INFO": 60,
    "VN_TAX_ID": 50,
    "VN_PHONE": 45,
    "VN_ADDRESS": 45,
    "VN_PERSON": 40,
    "ORG_NAME": 40,
    "EMAIL": 45,
    "DATE_OF_BIRTH": 45,
}

TYPE_LABEL_VI: dict[str, str] = {
    "VN_PERSON": "họ tên",
    "VN_ADDRESS": "địa chỉ",
    "ORG_NAME": "tên tổ chức",
    "MEDICAL_INFO": "thông tin y tế",
    "FINANCIAL_INFO": "thông tin tài chính",
    "VN_CCCD": "số CCCD",
    "VN_PHONE": "số điện thoại",
    "VN_TAX_ID": "mã số thuế",
    "BANK_CARD": "số thẻ ngân hàng",
    "SECRET_KEY": "khóa bí mật/mật khẩu",
    "SOURCE_CODE": "mã nguồn",
    "PROMPT_INJECTION": "prompt injection",
    "EMAIL": "email",
    "DATE_OF_BIRTH": "ngày sinh",
}


def resolve_overlaps(findings: Iterable[Finding]) -> list[Finding]:
    """Chọn tập span không chồng lấn theo thứ tự ưu tiên (tham lam).

    Sắp theo (hạng tầng, -độ dài, -độ tin cậy, vị trí) rồi lấy lần lượt; span nào đè lên
    span đã chọn thì bỏ. Kết quả sắp theo vị trí xuất hiện.
    """
    ordered = sorted(
        (f for f in findings if f.end > f.start),
        key=lambda f: (TIER_RANK.get(f.tier, 9), -f.length, -f.score, f.start),
    )
    chosen: list[Finding] = []
    for f in ordered:
        if all(f.end <= c.start or f.start >= c.end for c in chosen):
            chosen.append(f)
    return sorted(chosen, key=lambda f: f.start)


def _canonical(entity_type: str, value: str) -> str:
    """Khóa so sánh "cùng giá trị": số thì bỏ ngăn cách; chữ thì NFC + casefold + gộp khoảng trắng."""
    if entity_type in NUMERIC_TYPES:
        digits = re.sub(r"\D", "", value)
        if entity_type == "VN_PHONE" and digits.startswith("84"):
            digits = "0" + digits[2:]  # +84 90... và 090... là cùng một số
        return digits
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


@dataclass
class TokenAllocator:
    counters: dict[str, int] = field(default_factory=dict)
    assigned: dict[tuple[str, str], str] = field(default_factory=dict)

    def token_for(self, entity_type: str, value: str) -> str:
        if entity_type in FIXED_TOKEN:
            return FIXED_TOKEN[entity_type]
        key = (entity_type, _canonical(entity_type, value))
        if key not in self.assigned:
            n = self.counters.get(entity_type, 0) + 1
            self.counters[entity_type] = n
            self.assigned[key] = f"[{TOKEN_PREFIX.get(entity_type, entity_type)}_{n}]"
        return self.assigned[key]


def build_sanitized(text: str, spans: list[tuple[int, int, str]]) -> str:
    """Thay các span (không chồng lấn, đã sắp) bằng token, ghép lại theo đúng vị trí ký tự."""
    parts: list[str] = []
    cursor = 0
    for start, end, token in sorted(spans):
        parts.append(text[cursor:start])
        parts.append(token)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def is_foreign_target(target_ai: str, domestic_hosts: frozenset[str], domestic_suffixes: tuple[str, ...]) -> bool:
    host = target_ai.strip().lower()
    host = re.sub(r"^[a-z]+://", "", host).split("/")[0]
    if host.startswith("["):
        host = host[1:].split("]")[0]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    if not host:
        return True
    return not (host in domestic_hosts or any(host.endswith(s) for s in domestic_suffixes))


def decide_action(types: set[str], mode: str) -> str:
    if types & BLOCK_TYPES:
        return "BLOCK"
    if mode == "strict_block" and types:
        return "BLOCK"
    if "SOURCE_CODE" in types:
        return "REROUTE_LOCAL"
    if mode == "sovereign_route" and types & SENSITIVE_TYPES:
        return "REROUTE_LOCAL"
    if types & PII_TYPES:
        return "MASK_AND_ALLOW"
    return "ALLOW"


def compute_risk(action: str, entities: list[Finding]) -> int:
    types = {f.type for f in entities}
    if action == "BLOCK":
        if types & BLOCK_TYPES:
            return min(100, 90 + 5 * len(types & BLOCK_TYPES) + (1 if types & PII_TYPES else 0))
        return 90  # strict_block chặn PII thường
    if action == "REROUTE_LOCAL":
        return min(85, 70 + 5 * len(types & SENSITIVE_TYPES))
    if action == "MASK_AND_ALLOW":
        pii = [f for f in entities if f.type in PII_TYPES]
        base = max(MASK_WEIGHT.get(f.type, 40) for f in pii)
        return max(40, min(80, base + 4 * (len(pii) - 1)))
    return 0


def _labels(types: Iterable[str]) -> str:
    return ", ".join(TYPE_LABEL_VI.get(t, t) for t in sorted(set(types)))


OWASP_LABEL_VI: dict[str, str] = {
    "LLM01": "LLM01 Prompt Injection",
    "LLM07": "LLM07 lộ System Prompt",
    "LLM08": "LLM08 trích xuất dữ liệu Vector/RAG",
}


def owasp_groups(findings: Iterable[Finding]) -> list[str]:
    """Nhóm OWASP lấy từ tiền tố `rule` ("LLM01:override_strong_vi") của Tầng 3."""
    return sorted({f.rule.split(":", 1)[0] for f in findings if f.type == "PROMPT_INJECTION" and ":" in f.rule})


def build_reason(action: str, types: set[str], mode: str, n_masked: int, groups: list[str] | None = None) -> str:
    if action == "BLOCK":
        owasp = ", ".join(OWASP_LABEL_VI.get(g, g) for g in (groups or [])) or "OWASP LLM"
        if "PROMPT_INJECTION" in types and "SECRET_KEY" in types:
            return f"Chặn: vi phạm {owasp} và phát hiện khóa bí mật trong prompt."
        if "PROMPT_INJECTION" in types:
            return f"Chặn: vi phạm {owasp}."
        if "SECRET_KEY" in types:
            return "Chặn: phát hiện khóa bí mật/mật khẩu, không được gửi ra dịch vụ AI."
        return f"Chế độ strict_block: chặn do phát hiện {_labels(types)}."
    if action == "REROUTE_LOCAL":
        if "SOURCE_CODE" in types:
            return "Phát hiện mã nguồn nội bộ: định tuyến sang mô hình AI cục bộ."
        return f"Chế độ sovereign_route: dữ liệu nhạy cảm ({_labels(types & SENSITIVE_TYPES)}) xử lý tại mô hình cục bộ."
    if action == "MASK_AND_ALLOW":
        return f"Đã che {n_masked} thực thể dữ liệu cá nhân ({_labels(types & PII_TYPES)}) trước khi gửi."
    return "Không phát hiện dữ liệu nhạy cảm."


@dataclass(frozen=True)
class MergeConfig:
    domestic_hosts: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", "ollama", "host.docker.internal", "local"})
    domestic_suffixes: tuple[str, ...] = (".vn", ".local", ".internal", ".lan")


def build_response(
    req: InspectRequest,
    text: str,
    findings: Iterable[Finding],
    started: float,
    config: MergeConfig | None = None,
) -> InspectResponse:
    cfg = config or MergeConfig()
    findings = list(findings)
    maskable = resolve_overlaps(f for f in findings if f.type not in SIGNAL_TYPES)
    signals = resolve_overlaps(f for f in findings if f.type in SIGNAL_TYPES)
    kept = sorted(maskable + signals, key=lambda f: (f.start, f.end))

    types = {f.type for f in kept}
    action = decide_action(types, req.mode)

    allocator = TokenAllocator()
    entities: list[DetectedEntity] = []
    mask_spans: list[tuple[int, int, str]] = []
    for f in kept:
        original = text[f.start : f.end]
        token = allocator.token_for(f.type, original)
        entities.append(
            DetectedEntity(type=f.type, tier=f.tier, original=original, token=token, start=f.start, end=f.end)
        )
        if f.type not in SIGNAL_TYPES:
            mask_spans.append((f.start, f.end, token))

    # REROUTE_LOCAL: dữ liệu ở lại hạ tầng nội bộ, gateway KHÔNG lưu vault cho action này
    # nên giữ nguyên văn bản (nếu che thì mô hình cục bộ trả về token không khôi phục được).
    if action in ("ALLOW", "REROUTE_LOCAL"):
        sanitized = text
    else:
        sanitized = build_sanitized(text, mask_spans)

    tags: list[str] = []
    if types & SENSITIVE_TYPES:
        tags.append("PDPL_91_2025_SENSITIVE")
    if action != "ALLOW" and is_foreign_target(req.target_ai, cfg.domestic_hosts, cfg.domestic_suffixes):
        tags.append("PDPL_91_2025_CROSS_BORDER")
    if kept:
        tags.append("AI_LAW_134_2025_AUDIT")
    groups = owasp_groups(kept)
    tags.extend(f"OWASP_{g}" for g in groups)

    return InspectResponse(
        request_id=req.request_id,
        action=action,  # type: ignore[arg-type]
        risk_score=compute_risk(action, kept),
        latency_ms=round((perf_counter() - started) * 1000, 3),
        detected_entities=entities,
        sanitized_text=sanitized,
        compliance_tags=tags,
        reason=build_reason(action, types, req.mode, len(mask_spans), groups),
    )
