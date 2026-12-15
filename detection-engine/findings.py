"""Kiểu dữ liệu nội bộ cho một phát hiện (chưa đánh token)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

EntityType = Literal[
    "VN_PERSON",
    "VN_ADDRESS",
    "ORG_NAME",
    "MEDICAL_INFO",
    "FINANCIAL_INFO",
    "VN_CCCD",
    "VN_PHONE",
    "VN_TAX_ID",
    "BANK_CARD",
    "SECRET_KEY",
    "SOURCE_CODE",
    "PROMPT_INJECTION",
    "EMAIL",
    "DATE_OF_BIRTH",
]
TierName = Literal["T1_REGEX", "T1_ENTROPY", "T2_NER", "T3_OWASP"]

ALL_ENTITY_TYPES: frozenset[str] = frozenset(EntityType.__args__)  # type: ignore[attr-defined]
ALL_TIERS: frozenset[str] = frozenset(TierName.__args__)  # type: ignore[attr-defined]


@dataclass(frozen=True, slots=True)
class Finding:
    """Một span phát hiện trong văn bản gốc. `original` luôn lấy lại bằng text[start:end]."""

    type: EntityType
    tier: TierName
    start: int
    end: int
    score: float = 1.0  # độ tin cậy 0..1
    rule: str = ""  # tên luật khớp (để giải thích; không chứa dữ liệu thô)

    @property
    def length(self) -> int:
        return self.end - self.start
