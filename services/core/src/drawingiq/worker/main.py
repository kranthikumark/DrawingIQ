"""Arq worker: `arq drawingiq.worker.main.WorkerSettings`."""

import asyncio
import uuid

from arq.connections import RedisSettings

from drawingiq.config import get_settings
from drawingiq.worker import tasks


async def ingest_file(ctx, file_id: str) -> None:
    sheet_ids = await asyncio.to_thread(tasks.ingest_file, uuid.UUID(file_id))
    for sid in sheet_ids:
        await ctx["redis"].enqueue_job("process_sheet", str(sid))


async def process_sheet(ctx, sheet_id: str) -> None:
    await asyncio.to_thread(tasks.process_sheet, uuid.UUID(sheet_id))


async def build_text_layer(ctx, project_id: str, rebuild: bool = True) -> None:
    await asyncio.to_thread(tasks.build_text_layer, uuid.UUID(project_id), rebuild)


async def extract_legend(ctx, project_id: str) -> None:
    await asyncio.to_thread(tasks.extract_legend, uuid.UUID(project_id))


async def extract_sheets(ctx, project_id: str) -> None:
    await asyncio.to_thread(tasks.extract_sheets, uuid.UUID(project_id))


async def build_graph(ctx, project_id: str) -> None:
    await asyncio.to_thread(tasks.build_graph, uuid.UUID(project_id))


async def build_document(ctx, project_id: str) -> None:
    await asyncio.to_thread(tasks.build_document, uuid.UUID(project_id))


class WorkerSettings:
    functions = (ingest_file, process_sheet, build_text_layer, extract_legend, extract_sheets, build_graph, build_document)
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 8
    max_tries = 3
    job_timeout = 3600   # the project text layer reads every sheet
