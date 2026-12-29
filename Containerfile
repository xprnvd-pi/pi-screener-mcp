# pi-screener-mcp container image (stripped fork, core tools only).
# Runs the MCP server over streamable-http inside the container network
# namespace; on the host it is published on loopback only and exposed
# tailnet-only via Tailscale Serve (see the podman-fleet workspace).
# No Screener login is configured by default (login-free tools only);
# credentials, if ever added, come from a host-side env file, never baked in.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    PORT=8000 \
    SCREENER_PRICE_CACHE_DIR=/data/price_cache

WORKDIR /app

# Core dependencies only — this fork has no [ai] extras.
COPY pyproject.toml uv.lock requirements.txt requirements-core.txt ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && mkdir -p /data/price_cache

EXPOSE 8000

# Liveness is probed externally (Uptime Kuma GET /health); podman/OCI
# images ignore HEALTHCHECK, so none is declared here.

CMD ["screener-mcp"]
