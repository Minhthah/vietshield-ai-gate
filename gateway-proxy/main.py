"""Production/demo FastAPI gateway for Zero-Trust AI traffic."""
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from audit import AuditLogger
from config import settings
from mock_inspector import fallback_inspect
from schemas import AuditEvent, ChatCompletionRequest, InspectRequest, InspectResponse, UnmaskRequest, UnmaskResponse
from vault import TokenVault

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))
    app.state.vault = TokenVault(app.state.redis, settings.encryption_key(), settings.vault_ttl_seconds)
    app.state.audit = AuditLogger(app.state.redis)
    yield
    await app.state.http.aclose()
    await app.state.redis.aclose()

app = FastAPI(title="VietShield AI-Gate", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], expose_headers=["X-VietShield-Action", "X-VietShield-Request-ID"])

async def inspect_request(req: InspectRequest) -> InspectResponse:
    started = time.perf_counter()
    result: InspectResponse
    if settings.mock_detection:
        result = await fallback_inspect(req)
    else:
        try:
            response = await app.state.http.post(settings.detection_url, json=req.model_dump())
            response.raise_for_status()
            result = InspectResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError):
            result = await fallback_inspect(req)
    result.latency_ms = round((time.perf_counter() - started) * 1000, 2)
    if result.action == "MASK_AND_ALLOW":
        await app.state.vault.store_mapping(req.request_id, result.detected_entities)
    await app.state.audit.log_event(AuditEvent(timestamp=datetime.now(timezone.utc).isoformat(), request_id=req.request_id, user_id=req.user_id, department=req.department, target_ai=req.target_ai, action=result.action, risk_score=result.risk_score, entity_types=[e.type for e in result.detected_entities], compliance_tags=result.compliance_tags, latency_ms=result.latency_ms))
    result.detected_entities = [e.model_copy(update={"original": None}) for e in result.detected_entities]
    return result

@app.get("/health")
async def health() -> dict[str, Any]:
    try:
        await app.state.redis.ping()
        return {"status": "ok", "redis": "ok"}
    except Exception:
        raise HTTPException(503, detail={"status": "degraded", "redis": "unavailable"})

@app.post("/v1/inspect", response_model=InspectResponse)
async def inspect_endpoint(req: InspectRequest) -> InspectResponse:
    return await inspect_request(req)

@app.post("/v1/unmask", response_model=UnmaskResponse)
async def unmask_endpoint(req: UnmaskRequest) -> UnmaskResponse:
    text, count = await app.state.vault.unmask_text(req.request_id, req.response_text)
    return UnmaskResponse(request_id=req.request_id, unmasked_text=text, restored_count=count)

def _last_user(messages: list[dict[str, Any]]) -> tuple[int, str]:
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get("role") == "user" and isinstance(messages[index].get("content"), str):
            return index, messages[index]["content"]
    raise HTTPException(400, "At least one text user message is required")

def _walk_unmask(value: Any, mapping: tuple[str, int]) -> Any:
    return value.replace(mapping[0], mapping[0]) if isinstance(value, str) else value

async def _mock_completion(payload: dict[str, Any], result: InspectResponse) -> dict[str, Any]:
    text = result.sanitized_text if result.action == "MASK_AND_ALLOW" else "Đã xử lý nội bộ an toàn."
    return {"id": "chatcmpl-" + uuid4().hex, "object": "chat.completion", "created": int(time.time()), "model": payload.get("model", settings.ollama_model), "choices": [{"index": 0, "message": {"role": "assistant", "content": "Mô phỏng offline: " + text}, "finish_reason": "stop"}]}

@app.post("/v1/chat/completions")
async def chat_completions(body: ChatCompletionRequest, request: Request) -> JSONResponse:
    payload = body.model_dump(exclude_none=True)
    index, original = _last_user(payload["messages"])
    req = InspectRequest(prompt_text=original, target_ai="chatgpt.com")
    result = await inspect_request(req)
    headers = {"X-VietShield-Action": result.action, "X-VietShield-Request-ID": req.request_id}
    if result.action == "BLOCK":
        return JSONResponse(status_code=403, content={"error": {"message": "VietShield AI-Gate Blocked: Vi phạm chính sách bảo mật dữ liệu (Luật 91/2025/QH15 / OWASP LLM).", "code": "VIETSHIELD_DLP_BLOCK", "reason": result.reason}}, headers=headers)
    payload["messages"][index]["content"] = result.sanitized_text
    if result.action == "REROUTE_LOCAL":
        payload["model"] = settings.ollama_model
        upstream = settings.ollama_url
    else:
        upstream = settings.openai_upstream_url
    if not settings.openai_api_key and result.action != "REROUTE_LOCAL":
        data = await _mock_completion(payload, result)
    else:
        upstream_headers = {"Content-Type": "application/json"}
        if settings.openai_api_key and result.action != "REROUTE_LOCAL":
            upstream_headers["Authorization"] = "Bearer " + settings.openai_api_key
        try:
            response = await app.state.http.post(upstream, json=payload, headers=upstream_headers)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            if result.action == "REROUTE_LOCAL":
                data = await _mock_completion(payload, result)
            else:
                raise HTTPException(502, "AI upstream unavailable or returned invalid JSON")
    if result.action == "MASK_AND_ALLOW":
        restored, _ = await app.state.vault.unmask_text(req.request_id, data.get("choices", [{}])[0].get("message", {}).get("content", ""))
        data["choices"][0]["message"]["content"] = restored
    return JSONResponse(content=data, headers=headers)

@app.get("/v1/audit/logs")
async def audit_logs(limit: int = 50) -> dict[str, Any]:
    return await app.state.audit.get_logs(limit)

