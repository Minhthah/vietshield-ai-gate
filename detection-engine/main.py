"""VietShield Detection Engine — FastAPI, cổng 8001."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from config import get_settings
from pipeline import DetectionPipeline
from safe_log import configure_logging, log_inspection, logger
from schemas import InspectRequest, InspectResponse

settings = get_settings()
configure_logging(settings.log_level)
pipeline = DetectionPipeline(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # preload=true: tải mô hình ở thread nền (service nhận request ngay, trong lúc tải dùng lite).
    if settings.tier2_preload:
        pipeline.tier2.start(background=True)
    logger.info("detection-engine started max_prompt_chars=%d tier2=%s", settings.max_prompt_chars, pipeline.tier2.health())
    yield
    pipeline.tier2.shutdown()


app = FastAPI(title="VietShield Detection Engine", version="0.2.0", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Mặc định FastAPI trả lại `input` (có thể là prompt_text) trong lỗi 422 -> bỏ đi.
    errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "detection-engine",
        "tiers": {
            "t1": "ok",
            "t3": "ok" if settings.tier3_enabled else "disabled",
            "t2": pipeline.tier2.health(),
        },
    }


@app.post("/v1/inspect", response_model=InspectResponse)
async def inspect(req: InspectRequest) -> InspectResponse | JSONResponse:
    try:
        result, degraded = await pipeline.inspect_async(req)
    except Exception as exc:  # noqa: BLE001
        # Chỉ log tên lớp lỗi: thông điệp/traceback có thể chứa dữ liệu thô.
        logger.error("inspect failed request_id=%s error=%s", req.request_id, type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "internal detection error"})
    log_inspection(
        req.request_id, req.prompt_text, (e.type for e in result.detected_entities), result.action, result.latency_ms, degraded
    )
    return result


if __name__ == "__main__":
    import uvicorn

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    uvicorn.run(app, host="0.0.0.0", port=8001)
