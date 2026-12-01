FROM node:22-alpine AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src/ ./src/
RUN npm run build

FROM python:3.13-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STILL_DATABASE=/app/data/journal.sqlite3 \
    STILL_MODEL_STORAGE=/app/StorageS3 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
COPY requirements.txt requirements-inference.txt ./
RUN useradd --create-home --uid 10001 still
RUN mkdir -p /app/data /app/StorageS3 && chown -R still:still /app/data

FROM base AS web
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY --from=frontend /web/dist ./frontend/dist/
USER still
CMD ["python", "-m", "uvicorn", "backend.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM base AS inference
RUN pip install --no-cache-dir torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements-inference.txt
COPY backend/ ./backend/
USER still
CMD ["python", "-m", "uvicorn", "backend.inference:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]

# Local Compose uses the default combined image.
FROM inference AS journal
COPY --from=frontend /web/dist ./frontend/dist/
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/status', timeout=3)"
CMD ["python", "-m", "uvicorn", "backend.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
