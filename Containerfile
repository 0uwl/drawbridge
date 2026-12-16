# Build the Vue SPA (frontend/) into static assets. Built here rather than
# on the host so the image doesn't depend on a local Node install — see
# docs/frontend.md. --platform=$BUILDPLATFORM pins this stage to the build
# host's own architecture rather than the target one: the output is
# arch-independent JS/CSS, so a linux/arm64 image build doesn't need to run
# this stage under QEMU emulation.
FROM --platform=$BUILDPLATFORM node:22-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# Multi-arch (linux/amd64, linux/arm64 — e.g. Raspberry Pi 64-bit OS):
#   docker buildx build --platform linux/amd64,linux/arm64 -t <tag> --push .
# python:3.12-slim publishes both arches natively; this stage is left
# unpinned so buildx targets whichever platform is being built.
FROM python:3.12-slim AS final

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN useradd --no-log-init --uid 1000 --create-home drawbridge

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend-build /drawbridge/static ./drawbridge/static
RUN chown -R drawbridge:drawbridge /app

USER drawbridge

ENV FLASK_ENV=production

# Informational only. Gunicorn binds DRAWBRIDGE_PORT (default 8080) for the
# web UI, the API and everything devices fetch. The built-in syslog
# receiver listens on SYSLOG_LISTEN_PORT (default 10514/udp); the host
# publishes the standard port 514 to it (see quadlet/drawbridge.container),
# since 514 is privileged and this image never runs as root.
EXPOSE 8080
EXPOSE 10514/udp

# /app/data (SQLite database) and /app/files (images/configs/scripts) are
# mount points: bind-mount them at runtime, don't bake content in.
CMD ["gunicorn", "drawbridge:create_app()", "-c", "drawbridge/gunicorn.conf.py"]
