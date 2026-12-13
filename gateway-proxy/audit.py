"""Metadata-only audit logging. Raw prompts and PII are never persisted."""
import json
from redis.asyncio import Redis
from schemas import AuditEvent

class AuditLogger:
    KEY = "audit:events"
    MAX_EVENTS = 1000
    def __init__(self, redis: Redis) -> None: self.redis = redis
    async def log_event(self, event: AuditEvent) -> None:
        safe = event.model_dump(); safe["raw_pii_stored"] = False
        await self.redis.lpush(self.KEY, json.dumps(safe, ensure_ascii=False, separators=(",", ":")))
        await self.redis.ltrim(self.KEY, 0, self.MAX_EVENTS - 1)
    async def get_logs(self, limit: int = 50) -> dict:
        rows = await self.redis.lrange(self.KEY, 0, max(0, limit - 1))
        logs = [json.loads(row) if isinstance(row, str) else json.loads(row.decode()) for row in rows]
        return {"total_inspected": len(logs), "blocked_count": sum(x.get("action") == "BLOCK" for x in logs), "masked_count": sum(x.get("action") == "MASK_AND_ALLOW" for x in logs), "rerouted_local_count": sum(x.get("action") == "REROUTE_LOCAL" for x in logs), "avg_latency_ms": round(sum(float(x.get("latency_ms", 0)) for x in logs) / len(logs), 2) if logs else 0.0, "logs": logs}
