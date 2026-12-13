"""Public API contract for the gateway."""
from typing import Any, Literal, Optional
from uuid import uuid4
from pydantic import BaseModel, Field, ConfigDict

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


class UnmaskRequest(BaseModel):
    request_id: str
    response_text: str

class InspectResponse(BaseModel):
    request_id: str
    action: Literal["ALLOW", "MASK_AND_ALLOW", "REROUTE_LOCAL", "BLOCK"]
    risk_score: int = Field(ge=0, le=100)
    latency_ms: float
    detected_entities: list[DetectedEntity]
    sanitized_text: str
    compliance_tags: list[str]
    reason: str = ""

class UnmaskResponse(BaseModel):
    request_id: str
    unmasked_text: str
    restored_count: int

class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timestamp: str
    request_id: str
    user_id: str
    department: str
    target_ai: str
    action: str
    risk_score: int
    entity_types: list[str]
    compliance_tags: list[str]
    latency_ms: float
    raw_pii_stored: bool = False

class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str
    messages: list[dict[str, Any]]


class AuditQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=1000)
