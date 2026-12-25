FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 METER_DATA_DIR=/data/workbench
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Isolate ESPHome's Python dependencies from the web application.
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential libffi-dev libssl-dev tzdata ca-certificates unzip \
    && python -m venv /opt/compiler \
    && /opt/compiler/bin/pip install --no-cache-dir esphome==2026.11.3 \
    && ln -s /opt/compiler/bin/esphome /usr/local/bin/esphome \
    && rm -rf /var/lib/apt/lists/*
COPY firmware/ ./firmware/
COPY backend/ ./backend/
COPY scripts/server.py ./scripts/server.py
COPY VERSION LICENSE THIRD_PARTY_NOTICES.md ./
COPY --from=frontend /build/frontend/dist ./frontend/dist
EXPOSE 8099
CMD ["python", "scripts/server.py", "--host", "0.0.0.0"]
