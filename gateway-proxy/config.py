"""Environment-backed settings for VietShield AI-Gate."""
import base64, binascii, logging, os
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
logger = logging.getLogger(__name__)
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)
    redis_url: str = Field("redis://localhost:6379/0", validation_alias="REDIS_URL")
    detection_url: str = Field("http://detection-engine:8001/v1/inspect", validation_alias="DETECTION_URL")
    mock_detection: bool = Field(True, validation_alias="MOCK_DETECTION")
    vault_aes_key: str = Field("", validation_alias="VAULT_AES_KEY")
    vault_ttl_seconds: int = Field(600, validation_alias="VAULT_TTL_SECONDS", ge=1)
    openai_upstream_url: str = Field("https://api.openai.com/v1/chat/completions", validation_alias="OPENAI_UPSTREAM_URL")
    openai_api_key: str = Field("", validation_alias="OPENAI_API_KEY")
    ollama_url: str = Field("http://host.docker.internal:11434/v1/chat/completions", validation_alias="OLLAMA_URL")
    ollama_model: str = Field("qwen2.5-coder:7b", validation_alias="OLLAMA_MODEL")
    def encryption_key(self) -> bytes:
        if not self.vault_aes_key.strip():
            logger.warning("VAULT_AES_KEY is empty; using an ephemeral key.")
            return os.urandom(32)
        value = self.vault_aes_key.strip()
        try: decoded = bytes.fromhex(value) if len(value) == 64 else base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as exc: raise ValueError("VAULT_AES_KEY must be base64 or hex for 32 bytes") from exc
        if len(decoded) != 32: raise ValueError("VAULT_AES_KEY must decode to exactly 32 bytes")
        return decoded
@lru_cache
def get_settings() -> Settings: return Settings()
settings = get_settings()

