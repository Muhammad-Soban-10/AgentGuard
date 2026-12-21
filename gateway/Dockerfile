# AG-T090: hardened production image for the AgentGuard gateway.
# Same builder/runtime split, locked-dependency, non-root pattern as
# `backend/Dockerfile` - see that file's comments and
# `docs/evidence/ag_t090_hardened_containers_report.md` for the full
# rationale (not repeated here).
FROM python:3.12.7-slim-bookworm AS builder

WORKDIR /build
COPY requirements-lock.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements-lock.txt

FROM python:3.12.7-slim-bookworm AS runtime

RUN groupadd --gid 10001 agentguard \
    && useradd --uid 10001 --gid agentguard --no-create-home --shell /usr/sbin/nologin agentguard

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /gateway
COPY --from=builder /opt/venv /opt/venv
COPY app ./app

USER 10001:10001
EXPOSE 8010

# `/health/live` (`app/main.py`) - see `backend/Dockerfile`'s comment on
# why liveness (not readiness) and why stdlib `urllib` instead of `curl`.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8010/health/live', timeout=2).status == 200 else 1)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
