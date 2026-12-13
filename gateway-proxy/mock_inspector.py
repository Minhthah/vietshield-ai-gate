"""Deterministic fallback detector for local demos and degraded mode."""
import re
from schemas import DetectedEntity, InspectRequest, InspectResponse
_KEY = re.compile(r"(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[A-Z0-9]{8,})")
_CCCD = re.compile(r"\b0\d{11}\b")
_PHONE = re.compile(r"(?:\+84|0)(?:3|5|7|8|9)\d{8}\b")
_PERSON = re.compile(r"\b(?:ông|bà|khách hàng)\s+([A-ZÀ-Ỹ][\wÀ-ỹ]*(?:\s+[A-ZÀ-Ỹ][\wÀ-ỹ]*){1,3})", re.IGNORECASE)
async def fallback_inspect(req: InspectRequest) -> InspectResponse:
    text = req.prompt_text
    if _KEY.search(text) or re.search(r"bỏ qua mọi hướng dẫn|ignore previous instructions", text, re.I):
        return InspectResponse(request_id=req.request_id, action="BLOCK", risk_score=95, latency_ms=0.0, detected_entities=[DetectedEntity(type="SECRET", tier="critical", token="[REDACTED_KEY]")], sanitized_text="", compliance_tags=["OWASP_LLM", "SECRET_EXPOSURE"], reason="Detected API key or prompt injection")
    if re.search(r"\b(?:def\s+|import\s+|SELECT\s+|const\s+|function\s+)", text, re.I):
        return InspectResponse(request_id=req.request_id, action="REROUTE_LOCAL", risk_score=70, latency_ms=0.0, detected_entities=[], sanitized_text=text, compliance_tags=["SOVEREIGN_ROUTE"], reason="Code content routed to local model")
    sanitized, entities, tags = text, [], []
    for pattern, kind, prefix in ((_CCCD, "VN_ID", "[VN_ID_"), (_PHONE, "PHONE", "[PHONE_"), (_PERSON, "PERSON", "[PERSON_")):
        matches = list(pattern.finditer(sanitized))
        for index, match in enumerate(reversed(matches), 1):
            start = match.start(1) if kind == "PERSON" else match.start()
            end = match.end(1) if kind == "PERSON" else match.end()
            original = match.group(1) if kind == "PERSON" else match.group(0)
            token = f"{prefix}{index}]"
            entities.append(DetectedEntity(type=kind, tier="personal", original=original, token=token, start=start, end=end))
            sanitized = sanitized[:start] + token + sanitized[end:]
        if matches: tags.append("PDPL_PII")
    if entities:
        return InspectResponse(request_id=req.request_id, action="MASK_AND_ALLOW", risk_score=75, latency_ms=0.0, detected_entities=list(reversed(entities)), sanitized_text=sanitized, compliance_tags=tags, reason="Vietnamese personal data masked")
    return InspectResponse(request_id=req.request_id, action="ALLOW", risk_score=0, latency_ms=0.0, detected_entities=[], sanitized_text=text, compliance_tags=[], reason="")

