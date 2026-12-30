"""任务分发：按轻重分流投递 arq 队列；显式无队列（开发/测试）时在进程内后台执行。

`job_id` 为**投递级幂等**（P0-2）：arq 以 `_job_id` 作 Redis 键，同一 `job_id` 重复投递会被
拒绝（返回 None）。注意：arq 在结果保留期内仍会保留 `_job_id` 键，若 `enqueue_job` 返回 None
说明本次**未成功入队**，这里必须识别并落到进程内执行（或交由状态兜底），不能静默丢失任务。

队列路由：重任务（Word 解析、DOCX 导出）投递 `QUEUE_NAME_HEAVY` 由重任务 worker 消费；
轻任务（通知投递、安全邮件）投递 `QUEUE_NAME_LIGHT` 由轻任务 worker 消费，慢外部通知不会
挤占报告解析/导出并发。
"""
import logging
import asyncio

from fastapi import FastAPI

from app.core.config import settings

logger = logging.getLogger(__name__)

# 进程内降级执行的全局并发信号量：限制同时运行的解析/导出任务数，避免突发上传打爆 API 进程
_inline_semaphore: asyncio.Semaphore | None = None
_inline_tasks: set[asyncio.Task] = set()


def queue_for_task(func_name: str) -> str:
    """任务对应的 arq 队列名。"""
    if func_name in ("parse_import_task", "export_report_task", "auto_export_import_report_task"):
        return settings.QUEUE_NAME_HEAVY
    return settings.QUEUE_NAME_LIGHT


def _get_inline_semaphore() -> asyncio.Semaphore:
    global _inline_semaphore
    if _inline_semaphore is None:
        _inline_semaphore = asyncio.Semaphore(max(int(settings.INLINE_TASK_CONCURRENCY), 1))
    return _inline_semaphore


async def _run_inline(func, args) -> None:
    async with _get_inline_semaphore():
        try:
            await func({}, *args)
        except Exception:  # noqa: BLE001  后台任务异常由生命周期模块自行记录
            logger.exception("进程内后台任务执行异常: %s", getattr(func, "__name__", func))


async def dispatch(app: FastAPI, func_name: str, *args, job_id: str | None = None) -> None:
    pool = getattr(app.state, "arq", None) if not settings.DISABLE_QUEUE else None
    queued = False
    if pool is not None:
        try:
            job = await pool.enqueue_job(
                func_name, *args, _job_id=job_id, _queue_name=queue_for_task(func_name),
            )
            queued = job is not None
            if not queued:
                logger.warning(
                    "arq 拒绝入队（job_id 重复或已过期保留）func=%s job_id=%s，改为进程内执行",
                    func_name, job_id,
                )
        except Exception as exc:
            logger.warning("arq 投递失败，转为进程内执行: %s", exc)

    if not queued:
        from app.workers.main import TASK_FUNCS

        func = TASK_FUNCS[func_name]
        task = asyncio.create_task(_run_inline(func, args))
        _inline_tasks.add(task)
        task.add_done_callback(_inline_tasks.discard)
