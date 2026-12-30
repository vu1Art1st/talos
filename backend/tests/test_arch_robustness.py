"""架构健壮化回归测试：队列轻重分离、CAS 执行互斥、Redis 会话 fail-closed、部署编排守卫。"""
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.ratelimit import SharedStateUnavailable
from app.db import async_session_maker
from app.models import ExportJob, ImportBatch, ImportRecord, Report
from app.services import task_lifecycle
from app.workers.dispatch import queue_for_task

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_queue_routing_light_vs_heavy():
    assert queue_for_task("parse_import_task") == settings.QUEUE_NAME_HEAVY
    assert queue_for_task("export_report_task") == settings.QUEUE_NAME_HEAVY
    assert queue_for_task("auto_export_import_report_task") == settings.QUEUE_NAME_HEAVY
    assert queue_for_task("send_notify_task") == settings.QUEUE_NAME_LIGHT
    assert queue_for_task("send_account_email_task") == settings.QUEUE_NAME_LIGHT

    from app.workers.main import HeavyWorkerSettings, WorkerSettings

    assert WorkerSettings.queue_name == settings.QUEUE_NAME_LIGHT
    assert HeavyWorkerSettings.queue_name == settings.QUEUE_NAME_HEAVY
    assert WorkerSettings.health_check_key != HeavyWorkerSettings.health_check_key
    assert WorkerSettings.max_tries == 1 and HeavyWorkerSettings.max_tries == 1
    assert HeavyWorkerSettings.retry_jobs is False


def test_arq_get_kwargs_reads_explicit_class_attributes_not_inheritance():
    """守卫 ARQ `get_kwargs(cls)` 只读 `cls.__dict__` 的行为：

    Worker 配置类中所有 ARQ 运行参数（尤其 redis_settings）必须直接声明在类体中，
    不得仅通过继承传递 —— 否则生产容器会回退连 `localhost:6379` 并退出码 1 重启循环。
    """
    from arq.worker import get_kwargs

    from app.workers.main import HeavyWorkerSettings, WorkerSettings

    for cls in (WorkerSettings, HeavyWorkerSettings):
        kwargs = get_kwargs(cls)
        assert "redis_settings" in kwargs, f"{cls.__name__} 缺少直接声明的 redis_settings"
        rs = kwargs["redis_settings"]
        expected = settings.REDIS_URL
        from urllib.parse import urlparse

        u = urlparse(expected)
        assert rs.host == (u.hostname or "localhost") and rs.port == (u.port or 6379), (
            f"{cls.__name__} redis_settings 指向 {rs.host}:{rs.port}，与配置的 {expected} 不一致"
        )
        assert rs.conn_timeout > 0
        assert kwargs["max_jobs"] > 0 and kwargs["job_timeout"] > 0
        assert kwargs["health_check_interval"] > 0 and kwargs["health_check_key"]
        assert kwargs.get("retry_jobs") is False


@pytest.mark.asyncio
async def test_parse_import_concurrent_claim_only_one_wins(client):
    """同一批次并发触发两次 parse_import_task，CAS 互斥保证只解析一次、不重复插入 ImportRecord。"""
    import asyncio

    from app.workers.main import parse_import_task

    async with async_session_maker() as session:
        b = ImportBatch(filename="cas-test.docx", file_path="uploads/imports/nonexistent.docx")
        session.add(b)
        await session.commit()
        bid = b.id

    results = await asyncio.gather(
        parse_import_task({}, bid),
        parse_import_task({}, bid),
        return_exceptions=True,
    )
    _ = results
    async with async_session_maker() as session:
        b = await session.get(ImportBatch, bid)
        assert b.attempts <= 1, f"并发抢占失效：attempts={b.attempts}（应为 <=1）"
        rec_count = len(list((await session.execute(
            select(ImportRecord.id).where(ImportRecord.batch_id == bid)
        )).scalars().all()))
        assert rec_count == 0
        await session.delete(b)
        await session.commit()


@pytest.mark.asyncio
async def test_claim_task_run_lease_mutex(client):
    """claim_task_run 在租约有效期间拒绝第二个执行者。"""
    async with async_session_maker() as session:
        rep = Report(title=f"CAS-{uuid4().hex[:6]}")
        session.add(rep)
        await session.flush()
        job = ExportJob(report_id=rep.id, title=rep.title, status="pending")
        session.add(job)
        await session.commit()
        jid, rid = job.id, rep.id

    async with async_session_maker() as s1, async_session_maker() as s2:
        first = await task_lifecycle.claim_task_run(s1, ExportJob, jid, ("pending", "failed"), "running")
        second = await task_lifecycle.claim_task_run(s2, ExportJob, jid, ("pending", "failed"), "running")
    assert first is True and second is False

    async with async_session_maker() as session:
        job = await session.get(ExportJob, jid)
        rep = await session.get(Report, rid)
        await session.delete(job)
        await session.delete(rep)
        await session.commit()


@pytest.mark.asyncio
async def test_global_handler_turns_shared_state_unavailable_into_503_with_request_id():
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    app = create_app()

    @app.get("/_test_shared_state")
    async def _boom():
        raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/_test_shared_state", headers={"X-Request-ID": "abc12345-dead-beef"})
    assert resp.status_code == 503
    assert resp.json()["request_id"] == "abc12345-dead-beef"
    assert resp.headers.get("x-request-id") == "abc12345-dead-beef"


def test_deployment_topology_guards():
    """编排与 Nginx 守卫：migrate 先行、双 worker 分离、frontend 只读挂载 storage、internal 图片路径。"""
    import yaml

    compose = yaml.safe_load((_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert "migrate" in services and "worker-light" in services and "worker" in services
    assert services["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert services["worker-light"]["command"][1].endswith("WorkerSettings")
    assert services["worker"]["command"][1].endswith("HeavyWorkerSettings")
    assert any("storage_data:/app/storage:ro" in v for v in services["frontend"]["volumes"])
    assert "VP_IMAGE_DELIVERY" in services["api"]["environment"]
    for name in ("api", "worker", "worker-light", "frontend"):
        assert "healthcheck" in services[name], f"{name} 缺少容器健康检查"

    nginx = (_REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "location /_talos_storage/ {" in nginx and "internal;" in nginx
    assert 'proxy_set_header X-Talos-Accel "1";' in nginx
    assert "alias /app/storage/;" in nginx
