# Stage 1: Build frontend production bundle
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Python backend runtime serving built frontend
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend

WORKDIR /app

# Install minimal runtime system libraries (for shapely/geos), KiCad CLI, and curl for healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgeos-dev \
    curl \
    kicad \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Copy backend source, startup script, and built frontend
COPY backend/ /app/backend/
COPY run_backend.py /app/run_backend.py
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

# Retain verified licensed PCB samples with their original license notices
COPY sample_boards/ /app/sample_boards/
COPY data/samples/ /app/data/samples/

# Create non-root user and persistent data directories
RUN groupadd -g 10001 appuser && useradd -u 10001 -g appuser -m appuser \
    && mkdir -p /app/backend/data/uploads /app/backend/data/jobs /app/backend/data/projects /app/backend/data/solutions /app/data/uploads /app/data/jobs \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8010/api/health || exit 1

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8010"]
