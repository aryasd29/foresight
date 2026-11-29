# Foresight: one image that serves the API and the built web app on port 8000.
#   docker compose up --build        (recommended, see docker-compose.yml)
#   docker build -t foresight . && docker run -p 8000:8000 --env-file backend/.env foresight

# ---- 1. build the web app -------------------------------------------------------------
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. the Python server ---------------------------------------------------------------
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FORESIGHT_DATA_DIR=/data \
    FORESIGHT_FRONTEND_DIST=/app/web
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/app ./app
COPY backend/data/sample ./data/sample
COPY backend/scripts ./scripts
COPY --from=web /web/dist ./web

# run as a normal user; /data holds saved days, accounts and the audit log
RUN useradd --create-home --uid 10001 foresight && mkdir -p /data && chown foresight /data
USER foresight
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/health', timeout=4).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
