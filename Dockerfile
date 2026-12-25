# syntax=docker/dockerfile:1

# Stage 1: build the web app from source. The committed build in app/web/dist is ignored.
FROM node:26-slim AS web
WORKDIR /build/web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci
COPY app/web/ ./
RUN npm run build

# Stage 2: the API server, FFmpeg, Chromium, an OpenSSH client and timezone data, plus the built UI.
# The headless shell, not the full chromium package: that one crashes when the user has no writable home folder.
FROM python:3.14-slim AS runtime

ARG SHORT_EDITOR_IMAGE_SHA=dev
ARG SHORT_EDITOR_BUILD_NUMBER=
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/London \
    SHORT_EDITOR_UI=/app/ui \
    SHORT_EDITOR_SEED_DEMO=0 \
    SHORT_EDITOR_DB=/data/short_editor.db \
    SHORT_EDITOR_OUTPUT=/data/production_output \
    SHORT_EDITOR_CACHE=/data/cache \
    SHORT_EDITOR_BACKUPS=/data/backups \
    SHORT_EDITOR_IMAGE_SHA=${SHORT_EDITOR_IMAGE_SHA} \
    SHORT_EDITOR_BUILD_NUMBER=${SHORT_EDITOR_BUILD_NUMBER}

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg chromium-headless-shell openssh-client tzdata \
    && rm -rf /var/lib/apt/lists/*

# Fixed uid/gid so the NAS data folder can be owned by the same numbers.
RUN groupadd --system --gid 1000 app \
    && useradd --system --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app/server
COPY app/server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY app/server/ /app/server/
COPY --from=web /build/web/dist /app/ui

RUN mkdir -p /data && chown app:app /data
USER app

EXPOSE 8000
CMD ["uvicorn", "collector_server.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
