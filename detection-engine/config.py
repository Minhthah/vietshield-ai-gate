"""Cấu hình qua biến môi trường."""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    log_level: str = Field("INFO", validation_alias="LOG_LEVEL")
    max_prompt_chars: int = Field(200_000, ge=1, validation_alias="MAX_PROMPT_CHARS")

    # Tầng 1
    entropy_threshold: float = Field(4.0, ge=0.0, le=8.0, validation_alias="ENTROPY_THRESHOLD")
    entropy_min_length: int = Field(24, ge=8, validation_alias="ENTROPY_MIN_LENGTH")
    code_score_threshold: int = Field(3, ge=1, validation_alias="CODE_SCORE_THRESHOLD")

    # Tầng 3
    tier3_enabled: bool = Field(True, validation_alias="TIER3_ENABLED")
    tier3_threshold: float = Field(6.0, gt=0, validation_alias="TIER3_THRESHOLD")

    # Tầng 2 (dùng ở bước 3)
    tier2_enabled: bool = Field(True, validation_alias="TIER2_ENABLED")
    tier2_mode: Literal["model", "lite"] = Field("model", validation_alias="TIER2_MODE")
    tier2_model_name: str = Field(
        "OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1", validation_alias="TIER2_MODEL_NAME"
    )
    # true: tải mô hình (nền) ngay lúc khởi động; false: tải ở request đầu tiên (trong lúc tải dùng lite).
    tier2_preload: bool = Field(True, validation_alias="TIER2_PRELOAD")
    tier2_warmup: bool = Field(True, validation_alias="TIER2_WARMUP")
    tier2_max_tokens: int = Field(450, ge=32, le=500, validation_alias="TIER2_MAX_TOKENS")
    tier2_overlap: int = Field(64, ge=0, validation_alias="TIER2_OVERLAP")
    tier2_min_score: float = Field(0.6, ge=0.0, le=1.0, validation_alias="TIER2_MIN_SCORE")
    # true: span Tầng 1 đã che được thay bằng dấu cách trước khi đưa vào Tầng 2 (đặc tả).
    # Đo thực tế: mô hình nhạy ngữ cảnh, che bằng dấu cách có thể làm mất thực thể bên cạnh
    # -> để cờ này cho benchmark (Bước 4) so sánh; merger vẫn ưu tiên Tầng 1 khi chồng lấn.
    tier2_mask_tier1: bool = Field(True, validation_alias="TIER2_MASK_TIER1")
    tier2_timeout_s: float = Field(8.0, gt=0, validation_alias="TIER2_TIMEOUT_S")
    tier2_max_concurrency: int = Field(1, ge=1, validation_alias="TIER2_MAX_CONCURRENCY")
    tier2_max_pending: int = Field(8, ge=0, validation_alias="TIER2_MAX_PENDING")
    # Đo trên i5-1334U (WSL): ~1 s/đoạn 450 token. 6 đoạn ~ 2700 token ~ 6-7 s < timeout 8 s.
    # Dài hơn -> dùng lite ngay (degraded=tier2_too_long_lite) thay vì chiếm mô hình rồi timeout.
    tier2_max_chunks: int = Field(6, ge=0, validation_alias="TIER2_MAX_CHUNKS")

    # Phân loại đích AI trong nước / nước ngoài (cho PDPL_91_2025_CROSS_BORDER).
    # Mặc định coi là NƯỚC NGOÀI trừ khi khớp danh sách nội địa dưới đây.
    domestic_ai_hosts: str = Field(
        "localhost,127.0.0.1,::1,ollama,host.docker.internal,local", validation_alias="DOMESTIC_AI_HOSTS"
    )
    domestic_ai_suffixes: str = Field(".vn,.local,.internal,.lan", validation_alias="DOMESTIC_AI_SUFFIXES")


@lru_cache
def get_settings() -> Settings:
    return Settings()
