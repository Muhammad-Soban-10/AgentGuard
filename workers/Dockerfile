# AG-T090: hardened production image for the AgentGuard worker.
# Same builder/runtime split, locked-dependency, non-root pattern as
# `backend/Dockerfile` (see that file's comments). Also fixes a real,
# pre-existing bug: the previous single-stage Dockerfile only
# `COPY worker.py .`, but `worker.py` imports three sibling modules
# (`observability`, `evidence`, `metrics`, `settings`) that were never
# copied into the image - the old image could not actually start.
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

WORKDIR /worker
COPY --from=builder /opt/venv /opt/venv
COPY queue_jobs.py worker.py evidence.py metrics.py observability.py settings.py healthcheck.py ./

USER 10001:10001

# No HTTP server to poll - `healthcheck.py` reads the same real Redis
# heartbeat key the running worker loop writes on every successful
# iteration; see that file's docstring for why it reads rather than probes.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "healthcheck.py"]

CMD ["arq", "queue_jobs.WorkerSettings"]
