"""Hợp đồng API — BẢN SAO của gateway-proxy/schemas.py (InspectRequest/InspectResponse/DetectedEntity).

KHÔNG tự ý đổi field. tests/test_contract.py so sánh với file của gateway để phát hiện lệch.
"""
from typing import Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class DetectedEntity(BaseModel):
    type: str
    tier: str
    original: Optional[str] = None
    token: str
    start: Optional[int] = None
    end: Optional[int] = None


class InspectRequest(BaseModel):
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = "anonymous"
    department: str = "General"
    target_ai: str = "chatgpt.com"
    prompt_text: str
    mode: Literal["reversible_mask", "sovereign_route", "strict_block"] = "reversible_mask"


class InspectResponse(BaseModel):
    request_id: str
    action: Literal["ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK"]
    risk_score: int = Field(ge=0, le=100)
    latency_ms: float
    detected_entities: list[DetectedEntity]
    sanitized_text: str
    compliance_tags: list[str]
    reason: str = ""
