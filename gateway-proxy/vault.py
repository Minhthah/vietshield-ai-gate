"""AES-256-GCM encrypted, short-lived reversible token vault."""
import base64
import json
import secrets
from typing import List, Tuple
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from redis.asyncio import Redis
from schemas import DetectedEntity

class TokenVault:
    def __init__(self, redis: Redis, key: bytes, ttl_seconds: int = 600) -> None:
        if len(key) != 32: raise ValueError("TokenVault requires a 32-byte AES-256 key")
        self.redis, self.key, self.ttl_seconds = redis, key, ttl_seconds
    @staticmethod
    def _redis_key(request_id: str) -> str: return f"vault:{request_id}"
    async def store_mapping(self, request_id: str, entities: List[DetectedEntity]) -> int:
        mapping = {e.token: e.original for e in entities if e.original and e.token != "[REDACTED_KEY]"}
        if not mapping: return 0
        nonce = secrets.token_bytes(12); aad = self._redis_key(request_id).encode()
        plaintext = json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).encode()
        blob = nonce + AESGCM(self.key).encrypt(nonce, plaintext, aad)
        await self.redis.set(aad.decode(), base64.b64encode(blob).decode(), ex=self.ttl_seconds)
        return len(mapping)
    async def unmask_text(self, request_id: str, text: str) -> Tuple[str, int]:
        encoded = await self.redis.get(self._redis_key(request_id))
        if encoded is None: return text, 0
        try:
            blob = base64.b64decode(encoded)
            mapping = json.loads(AESGCM(self.key).decrypt(blob[:12], blob[12:], self._redis_key(request_id).encode()))
        except Exception as exc: raise ValueError("vault entry failed authentication") from exc
        restored = 0; result = text
        for token, original in sorted(mapping.items(), key=lambda item: len(item[0]), reverse=True):
            count = result.count(token)
            if count: result = result.replace(token, original); restored += count
        return result, restored
