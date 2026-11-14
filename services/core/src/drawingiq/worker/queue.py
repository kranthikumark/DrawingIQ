"""Hand a job to Arq, or run it in-process when DIQ_JOBS_INLINE=true (local dev, tests)."""

import uuid

from fastapi import BackgroundTasks

from drawingiq.config import get_settings
from drawingiq.worker import tasks


def _ingest_inline(file_id: uuid.UUID) -> None:
    for sid in tasks.ingest_file(file_id):
        tasks.process_sheet(sid)


async def _arq_enqueue(job: str, arg: uuid.UUID, *extra) -> None:
    from arq import create_pool
    from arq.connections import RedisSettings

    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    try:
        await pool.enqueue_job(job, str(arg), *extra)
    finally:
        await pool.aclose()


async def enqueue_ingest(file_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(_ingest_inline, file_id)
    else:
        await _arq_enqueue("ingest_file", file_id)


async def enqueue_sheet(sheet_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.process_sheet, sheet_id)
    else:
        await _arq_enqueue("process_sheet", sheet_id)


async def enqueue_text_layer(project_id: uuid.UUID, rebuild: bool, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.build_text_layer, project_id, rebuild)
    else:
        await _arq_enqueue("build_text_layer", project_id, rebuild)


async def enqueue_legend(project_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.extract_legend, project_id)
    else:
        await _arq_enqueue("extract_legend", project_id)


async def enqueue_extract(project_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.extract_sheets, project_id)
    else:
        await _arq_enqueue("extract_sheets", project_id)


async def enqueue_graph(project_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.build_graph, project_id)
    else:
        await _arq_enqueue("build_graph", project_id)


async def enqueue_document(project_id: uuid.UUID, background: BackgroundTasks) -> None:
    if get_settings().jobs_inline:
        background.add_task(tasks.build_document, project_id)
    else:
        await _arq_enqueue("build_document", project_id)
