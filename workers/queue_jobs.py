"""Arq queue for local telemetry jobs and scheduled worker liveness."""

import asyncio
import json
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from settings import settings
from worker import heartbeat_once, run_gateway_event_job, run_traced_job


async def heartbeat(ctx: dict[str, Any]) -> None:
    await asyncio.to_thread(heartbeat_once)


async def process_gateway_event(ctx: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    return await asyncio.to_thread(run_gateway_event_job, payload)


async def process_trace(ctx: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    return await asyncio.to_thread(run_traced_job, payload)


def encode(value: Any) -> bytes:
    return json.dumps(value).encode()


class WorkerSettings:
    functions = [process_gateway_event, process_trace]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    redis_settings.conn_timeout = 10
    max_jobs = settings.worker_concurrency
    on_startup = heartbeat
    cron_jobs = [cron(heartbeat, second={0, 15, 30, 45})]
    job_serializer = staticmethod(encode)
    job_deserializer = staticmethod(json.loads)
