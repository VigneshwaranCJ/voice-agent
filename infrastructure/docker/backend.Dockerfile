# Build with the local IndicBERT sentiment model: docker compose build --build-arg SENTIMENT=true backend
# (then set SENTIMENT_PROVIDER=indicbert). Off by default: it adds the 240 MB int8 model and onnxruntime to the image.
ARG SENTIMENT=false

# One-time ONNX export. PyTorch lives only in this stage, never in the final image.
FROM python:3.12-slim AS sentiment-export
ARG SENTIMENT
WORKDIR /work
COPY backend/scripts/export_sentiment_onnx.py scripts/
RUN mkdir -p models/indicbert-sentiment && if [ "$SENTIMENT" = "true" ]; then \
      pip install --no-cache-dir -q torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu && \
      pip install --no-cache-dir -q transformers==4.46.3 onnx==1.17.0 onnxruntime==1.20.1 "numpy<2.2" && \
      python scripts/export_sentiment_onnx.py && rm -f models/indicbert-sentiment/model.onnx; \
    fi

FROM python:3.12-slim
ARG SENTIMENT
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN if [ "$SENTIMENT" = "true" ]; then uv sync --frozen --no-dev --extra sentiment; else uv sync --frozen --no-dev; fi
COPY backend/ ./
COPY --from=sentiment-export /work/models/ ./models/
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
