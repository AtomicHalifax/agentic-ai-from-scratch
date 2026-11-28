# syntax=docker/dockerfile:1
# Pin the base image by version (and, in your real build, by digest: python:3.12.8-slim@sha256:...).
FROM python:3.12.8-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# A non-root user with a fixed uid, so file permissions and policies are predictable.
RUN useradd --create-home --uid 10001 agent
WORKDIR /app

# Dependencies first (cached layer), then code. This service is stdlib-only, so there's nothing to install.
COPY --chown=agent:agent app.py ./

USER agent
EXPOSE 8080

# The platform also probes /readyz; this is for `docker ps` and plain Docker hosts.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"]

# Exec form: python is PID 1 and receives SIGTERM directly. No secrets here: they come from the platform at run time.
STOPSIGNAL SIGTERM
CMD ["python", "app.py"]
