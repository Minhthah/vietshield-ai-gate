# Build:
#   Lite (~160 MB, không mô hình):  docker build -t vietshield-detection .
#   Có mô hình, tải trọng số lúc chạy: docker build --build-arg WITH_MODEL=true --build-arg TIER2_MODE=model -t vietshield-detection:model .
#   Có mô hình + tải sẵn trọng số (~1.8 GB, chạy offline):
#     docker build --build-arg WITH_MODEL=true --build-arg PRELOAD_MODEL=true --build-arg TIER2_MODE=model -t vietshield-detection:model .
FROM python:3.11-slim

ARG WITH_MODEL=false
ARG PRELOAD_MODEL=false
ARG TIER2_MODE=lite

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models TIER2_MODE=${TIER2_MODE} HF_HUB_OFFLINE=${PRELOAD_MODEL}

WORKDIR /app
COPY requirements.txt requirements-model.txt ./
RUN pip install -r requirements.txt \
 && if [ "$WITH_MODEL" = "true" ]; then pip install -r requirements-model.txt; fi

RUN useradd --create-home --uid 10001 app && mkdir -p /models && chown app /models
COPY --chown=app *.py ./
COPY --chown=app scripts/ ./scripts/
USER app

# Tải sẵn trọng số vào image (HF_HUB_OFFLINE phải tắt khi tải).
RUN if [ "$PRELOAD_MODEL" = "true" ]; then HF_HUB_OFFLINE=0 python scripts/download_model.py; fi

EXPOSE 8001
# start-period dài: chế độ model cần ~15-30 s để nạp + warm-up (trong lúc đó service vẫn trả lời bằng lite).
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/health').status==200 else 1)"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
