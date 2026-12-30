"""arq 后台任务：Word 解析 / 报告导出 / 渠道通知投递 / SLA 扫描 / 定期清理。

启动 worker: arq app.workers.main.WorkerSettings
"""
import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.data_scope import install_data_scope
from app.core.timeutil import now
from app.db import async_session_maker
from app.models import (
    AccountActionToken,
    ExportJob,
    ImportBatch,
    ImportRecord,
    NotifyDelivery,
    Report,
    ReportTemplate,
    User,
    UserSession,
)
from app.services import (
    idempotency,
    import_identity,
    mail_service,
    message_service,
    notify_service,
    report_meta,
    sla_service,
    task_dedup,
    task_lifecycle,
    template_service,
    vul_push_service,
)
from app.services.docx_parser import parse_any_docx
from app.services.report_builder import build_report_docx

logger = logging.getLogger(__name__)


async def _handle_task_failure(session, row, exc: Exception, ident: str) -> bool:
    """失败收尾（P0-3）：可重试 → 记退避重试并返回 True（由调用方抛出交给队列重试）；
    永久错误或超过最大尝试次数 → 进死信并返回 False（不重试，保留原因）。"""
    retryable = task_lifecycle.plan_retry(row, exc)
    await session.commit()
    if retryable:
        logger.warning("任务失败，已安排退避重试 %s attempts=%s: %s", ident, row.attempts, exc)
    else:
        logger.error("任务永久失败，已进死信 %s: %s", ident, exc)
    return retryable


def _persist_parsed_records(session, batch_id: int, records: list[dict]) -> tuple[int, int]:
    """解析结果落库（ImportRecord），返回 (成功数, 失败数)。"""
    success = failed = 0
    for seq, rec in enumerate(records, start=1):
        errors = rec.pop("errors", [])
        status = "error" if errors and not rec["title"] else "parsed"
        if status == "error":
            failed += 1
        else:
            success += 1
        session.add(ImportRecord(
            batch_id=batch_id, seq=seq, status=status,
            parse_error="；".join(errors), **rec,
        ))
    return success, failed


async def parse_import_task(ctx, batch_id: int) -> None:
    """Word 导入解析：CAS 抢占 + 租约 + 心跳 + 可重试/永久错误分流。

    通过 `claim_task_run` 数据库条件更新互斥抢占：已结束轮次或已被其它进程占有的批次
    直接短路，队列重复投递/重试扫描并发触发也不会重复插入 `import_records`。
    """
    from sqlalchemy import or_, update

    async with async_session_maker() as session:
        batch = await session.get(ImportBatch, batch_id)
        if batch is None:
            return
        claimed = await session.execute(
            update(ImportBatch)
            .where(
                ImportBatch.id == batch_id,
                ImportBatch.status.in_(("pending", "failed")),
                or_(ImportBatch.lease_until.is_(None), ImportBatch.lease_until < now()),
            )
            .values(
                status="parsing",
                attempts=ImportBatch.attempts + 1,
                last_heartbeat=now(),
                lease_until=now() + timedelta(seconds=settings.TASK_LEASE_SECONDS),
                next_retry_at=None,
            )
        )
        await session.commit()
        if not claimed.rowcount:
            return  # 已解析/已入库/正在解析/无租约可抢：幂等短路
        await session.refresh(batch)
        # 重试场景：清理此前可能残留的未确认解析记录，防止整批重解析重复累积
        if batch.attempts > 1:
            await session.execute(
                delete(ImportRecord).where(
                    ImportRecord.batch_id == batch_id,
                    ImportRecord.status.in_(("parsed", "error")),
                )
            )
            await session.commit()

        # 导入解析出的图片统一落到公开图片目录，避免暴露导入原始文档所在目录
        image_dir = settings.storage_sub("uploads", "images")
        from app.services.import_governance import resolve_import_source_file

        source_file = resolve_import_source_file(batch.file_path)
        if source_file is None:
            raise task_lifecycle.PermanentTaskError("导入原始文件不存在或路径非法")
        try:
            doc_kind, meta, records = await asyncio.to_thread(
                parse_any_docx,
                str(source_file),
                str(image_dir),
                "/storage/uploads/images",
                batch.filename,
            )
        except Exception as exc:  # 文件损坏 / 非 docx 等：按可重试性分流
            if await _handle_task_failure(session, batch, exc, f"batch_id={batch_id}"):
                raise
            return

        batch.doc_kind = doc_kind
        batch.meta_json = meta
        batch.report_fingerprint = import_identity.build_report_fingerprint(doc_kind, meta, records)
        batch.total = len(records)
        batch.success, batch.failed = _persist_parsed_records(session, batch_id, records)
        if not records:
            task_lifecycle.mark_dead_letter(
                batch,
                "未能从文档中解析出漏洞信息：支持标准导入模板或平台导出的渗透测试（复测）报告，"
                "请核对格式后重试",
            )
        else:
            batch.status = "parsed"
            task_lifecycle.finish(batch)
        await session.commit()
        logger.info(
            "导入解析完成 batch_id=%s records=%s status=%s", batch_id, len(records), batch.status,
        )


async def export_report_task(ctx, job_id: int) -> None:
    """报告导出：CAS 抢占 + 租约 + 心跳 + 可重试/永久错误分流。"""
    async with async_session_maker() as session:
        job = await session.get(ExportJob, job_id)
        if job is None:
            return
        # 执行级幂等 + 并发互斥：只允许未被执行中的任务进入 running；已 done 或已被其它
        # 进程抢占租约的任务直接短路，避免重复生成文件并把报告版本号多加一次。
        claimed = await task_lifecycle.claim_task_run(
            session, ExportJob, job_id, ("pending", "failed"), "running",
        )
        if not claimed:
            return
        await session.refresh(job)
        job.attempts = int(job.attempts or 0) + 1
        job.dead_letter_reason = ""
        await session.commit()

        try:
            # P2-1：导出任务按发起人重新安装数据范围。导出期间权限被撤销 / 组织调整后，
            # 任务不能再凭旧 job 记录读取越权报告。
            if job.creator_id is not None:
                creator = await session.get(User, job.creator_id)
                if creator is None or not creator.is_active:
                    raise task_lifecycle.PermanentTaskError("导出发起账号不存在或已禁用")
                await install_data_scope(session, creator)
            report = (
                await session.execute(select(Report).where(Report.id == job.report_id))
            ).scalar_one_or_none()
            if report is None:
                raise task_lifecycle.PermanentTaskError("报告不存在或发起人已无权访问")

            # 发起导出报告的账号：版本变更记录「修改人」列使用（而非报告作者）
            generator = None
            if job.creator_id is not None:
                gu = await session.get(User, job.creator_id)
                if gu is not None:
                    generator = gu.realname or gu.username or ""
            # 关联测试计划（参测人员 / 版本记录清单）与 meta / 章节 / 漏洞与资产构建
            # 统一走 services.report_meta（与导入后自动导出共用同一实现）。
            # 手动导出不注入 report_time，封面与版本记录的基准由 report_builder 取当前时间。
            plan = await report_meta.resolve_plan(session, report)
            meta = await report_meta.build_export_meta(
                session, report, plan=plan, generator=generator
            )
            sections, vulns, assets, _snap_is_retest = (
                await report_meta.collect_snapshot_vulns_for_export(session, report)
            )
            plan_urls = report_meta.collect_plan_urls(plan)

            export_dir = settings.storage_sub("exports")
            stamp = now().strftime("%Y%m%d%H%M%S")
            docx_path = str(export_dir / f"report_{report.id}_{stamp}.docx")
            # P1-4 模板中心：按导出任务记录的模板生成；无模板/文件缺失时回退包内默认模板，
            # 保证「不存在可用模板时系统仍可导出」并记录本次使用的模板版本。
            tpl_row = (
                await session.get(ReportTemplate, job.template_id)
                if job.template_id is not None else None
            )
            template_path = template_service.template_file(tpl_row)
            # 生成 DOCX 是长耗时步骤：先续租，避免被启动回收扫描判为孤儿任务
            task_lifecycle.heartbeat(job)
            await session.commit()
            await asyncio.to_thread(
                build_report_docx, meta, vulns, sections, docx_path, assets, plan_urls, template_path,
            )

            job.file_path = docx_path

            job.status = "done"
            # 导出成功后报告导出版本 +1（编辑保存不影响该版本号）
            report.version += 1
            # 版本号 +1 与 update_time 刷新（onupdate）会改变报告指纹，
            # 需 flush+refresh 后以最终状态更新导出任务指纹，供下次导出前重复判断
            await session.flush()
            await session.refresh(report)
            job.report_snapshot = report.fingerprint()
        except Exception as exc:
            # 先回滚失败事务：PostgreSQL 事务报错后进入 aborted 状态，
            # 不 rollback 直接 commit 会抛 InFailedSQLTransactionError，任务将永远卡在 running。
            await session.rollback()
            job = await session.get(ExportJob, job_id)
            if job is None:
                return
            if await _handle_task_failure(session, job, exc, f"job_id={job_id}"):
                raise
            return

        task_lifecycle.finish(job)
        await session.commit()
        logger.info("报告导出完成 job_id=%s report_id=%s fmt=%s", job_id, job.report_id, job.fmt)


async def send_notify_task(ctx, delivery_id: int) -> None:
    """渠道通知投递（F3 + P1-3）：按投递记录执行一次外发。

    - 投递记录是幂等的锚点：`job_id=f"notify:{id}"` 保证同一记录不会被重复入队；
    - 失败**不抛异常**：可重试错误写入 `next_retry_at`（`retry_deliveries_task` 会重投），
      永久错误或超过上限进死信；状态与错误均可查询。
    """
    async with async_session_maker() as session:
        row = await session.get(NotifyDelivery, delivery_id)
        if row is None or row.status in ("success", "dead"):
            return
        await notify_service.send_delivery(session, row)
        await session.commit()
        logger.info(
            "通知投递完成 delivery_id=%s status=%s attempts=%s",
            delivery_id, row.status, row.attempts,
        )


async def auto_export_import_report_task(
    ctx, report_id: int, batch_id: int, auto_time_iso: str = "",
) -> None:
    """导入确认后的报告自动 DOCX 生成（重型队列异步执行，避免拖慢确认接口导致前端超时）。

    通过 `task_dedup` 抢占 `auto-export:<batch_id>` 执行锁，并在生成前检查 `ExportJob.dedup_key`
    是否已完成，重复投递不会生成重复文件；失败不抛出阻塞队列，由确认后的导出列表展示/重试。
    """
    from app.services import import_service, task_dedup

    claim_key = f"auto-export-task:{batch_id}"
    async with async_session_maker() as session:
        if not await task_dedup.claim_dedup_key(session, claim_key):
            return
        report = await session.get(Report, report_id)
        if report is None:
            await task_dedup.release_dedup_key(session, claim_key)
            await session.commit()
            return
        plan = await report_meta.resolve_plan(session, report)
        user = await session.get(User, report.creator_id) if report.creator_id else None
        auto_time = None
        if auto_time_iso:
            try:
                auto_time = datetime.fromisoformat(auto_time_iso)
            except ValueError:
                auto_time = None
        try:
            await import_service.auto_export_report(
                session, report, plan, user, auto_time, dedup_key=f"auto:{batch_id}",
            )
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            await task_dedup.release_dedup_key(session, claim_key)
            await session.commit()
            logger.exception("导入报告异步自动导出失败 report_id=%s: %s", report_id, exc)


async def retry_deliveries_task(ctx) -> None:
    """重投到期的失败通知（P1-3）：进程重启后待重试记录仍在库中，由本任务继续投递。"""
    async with async_session_maker() as session:
        n = await notify_service.retry_due_deliveries(session)
        await session.commit()
    if n:
        logger.info("已重投到期通知 %s 条", n)


async def send_account_email_task(ctx, to: str, subject: str, body_html: str) -> None:
    """账户安全邮件发送：失败只告警，不向找回接口泄露邮箱是否存在。"""
    try:
        await mail_service.send_mail([to], subject, body_html)
    except Exception as exc:  # noqa: BLE001
        logger.warning("账户邮件发送失败 to_domain=%s: %s", to.rsplit("@", 1)[-1], exc)


async def sla_scan_task(ctx) -> None:
    """SLA 到期前提醒与逾期升级（P1-1）。

    同一漏洞同一到期时间的同一类提醒只产生一次（`task_dedup` 幂等键
    `sla:<kind>:<vul_id>:<due_at>`）；站内消息与渠道通知同源触发。
    """
    async with async_session_maker() as session:
        config = await sla_service.get_config(session)
        if not config.enabled:
            return
        reminders = await sla_service.collect_reminders(session, config)
        fired = 0
        for vul, kind in reminders:
            due_key = vul.due_at.strftime("%Y%m%d%H%M") if vul.due_at else ""
            key = f"sla:{kind}:{vul.id}:{due_key}"
            if not await task_dedup.claim_dedup_key(session, key):
                continue
            await session.flush()
            info = sla_service.evaluate(vul, config)
            label = "即将到期" if kind == "sla_due_soon" else "已逾期"
            due_text = vul.due_at.strftime("%Y-%m-%d %H:%M") if vul.due_at else ""
            await message_service.create_message(
                session, vul.submitter_id, "sla", f"SLA {label}：{vul.title}",
                content=(
                    f"修复截止时间 {due_text}，当前状态：{label}。"
                    + (f"已逾期 {info['sla_overdue_days']} 天。" if kind == "sla_overdue" else "")
                ),
                link=f"/vulns/{vul.id}",
            )
            await notify_service.notify_inline(
                session, kind, title=vul.title, due_at=due_text,
                overdue_days=info["sla_overdue_days"],
            )
            fired += 1
        await session.commit()
    if fired:
        logger.info("SLA 扫描：已发出 %s 条到期/逾期提醒", fired)


async def cleanup_task(ctx) -> None:
    """定期清理过期幂等键、超保留期消息、投递记录、API 幂等键与孤立图片。"""
    async with async_session_maker() as session:
        removed = await task_dedup.cleanup_dedup_keys(session)
        messages = await message_service.cleanup_messages(session)
        deliveries = await notify_service.cleanup_deliveries(session)
        api_keys = await idempotency.cleanup(session)
        orphan_images = await vul_push_service.cleanup_orphan_images(session)
        stale_account_tokens = (
            await session.execute(
                delete(AccountActionToken).where(AccountActionToken.expires_at < now())
            )
        ).rowcount or 0
        stale_sessions = (
            await session.execute(
                delete(UserSession).where(
                    (UserSession.expires_at < now()) | (UserSession.revoked_at.is_not(None))
                )
            )
        ).rowcount or 0
        await session.commit()
    if (
        removed or messages or deliveries or api_keys or orphan_images
        or stale_account_tokens or stale_sessions
    ):
        logger.info(
            "清理完成：幂等键=%s 消息=%s 投递记录=%s 接口幂等键=%s "
            "孤立图片=%s 账户令牌=%s 会话=%s",
            removed, messages, deliveries, api_keys, orphan_images,
            stale_account_tokens, stale_sessions,
        )


HEAVY_TASK_FUNCS = {
    "parse_import_task": parse_import_task,
    "export_report_task": export_report_task,
    "auto_export_import_report_task": auto_export_import_report_task,
}

LIGHT_TASK_FUNCS = {
    "send_notify_task": send_notify_task,
    "send_account_email_task": send_account_email_task,
}

TASK_FUNCS = {**HEAVY_TASK_FUNCS, **LIGHT_TASK_FUNCS}


async def recover_tasks_task(ctx) -> None:
    """兜底扫描（P0-3，cron）：回收超租约任务并执行到期的待重试任务。

    API 进程启动时已回收一次，但「失败→退避等待」的任务若没有后续扫描就会一直停在
    `pending`；worker 侧按 `SWEEP_INTERVAL_SECONDS` 同频兜底，保证重试一定被执行。
    """
    summary = await task_lifecycle.recover_stale_tasks()
    if summary["requeued"] or summary["dead"]:
        logger.warning(
            "周期任务回收：重新排队=%s 死信=%s", summary["requeued"], summary["dead"],
        )
    ran = await task_lifecycle.run_due_tasks(ctx)
    if ran:
        logger.info("周期兜底：已重新执行到期任务 %s 个", ran)


class WorkerSettings:
    """轻任务 Worker（默认 `arq:queue`）：通知投递、账户安全邮件与全部周期任务。

    与重任务 Worker 共用 Redis 但监听不同队列，慢外部 webhook / SMTP 不会阻塞解析与导出。
    """

    functions = list(LIGHT_TASK_FUNCS.values())
    queue_name = settings.QUEUE_NAME_LIGHT
    cron_jobs = [
        cron(cleanup_task, minute=set(range(0, 60, 10))),
        # 兜底扫描（P0-3）：与 SWEEP_INTERVAL_SECONDS=300 同频
        cron(recover_tasks_task, minute=set(range(0, 60, 5))),
        # 通知投递重试（P1-3）：待重试记录持久化在库，进程重启后由本任务继续投递
        cron(retry_deliveries_task, minute=set(range(0, 60, 5))),
        # SLA 到期前提醒与逾期升级（P1-1）：每 15 分钟扫一次，幂等键保证同一次变化只提醒一次
        cron(sla_scan_task, minute=set(range(0, 60, 15))),
    ]
    # 每次连接尝试的超时统一取 settings.REDIS_TIMEOUT（避免无超时挂起，见 G7）；
    # 重试次数保持 arq 默认（worker 需容忍 Redis 短暂不可用，属既有容错语义，不改）
    redis_settings = replace(
        RedisSettings.from_dsn(settings.REDIS_URL),
        conn_timeout=int(settings.REDIS_TIMEOUT),
    )
    max_jobs = 4
    job_timeout = 600
    # 存活心跳（P0-3）：arq 默认 3600s 太粗，ready 探针无法据此判断 worker 是否在跑；
    # 30s 续期 + TTL 61s，与 services/health_service.WORKER_HEALTH_KEY 对应
    health_check_interval = 30
    health_check_key = "arq:health-check"
    # 队列级重试次数（> tasks 的 TASK_MAX_ATTEMPTS=3，由任务自身先判定死信）
    # 重试统一由业务 DB 退避（plan_retry + cron 扫描）接管，arq 层不做二次重试，避免双轨并发。
    max_tries = 1
    retry_jobs = False


class HeavyWorkerSettings(WorkerSettings):
    """重任务 Worker（`arq:queue:heavy`）：Word 解析与 DOCX 导出，独立并发池与心跳键。

    注意：ARQ `get_kwargs` 只读 `cls.__dict__`（**不读继承属性**），因此 `redis_settings`
    等所有运行参数必须在本类中显式重复声明；若只继承不声明，ARQ 会回退到默认
    `localhost:6379` 导致容器内连不上 Redis 而退出码 1 不断重启（v3.1.0 生产实测事故）。
    """

    functions = list(HEAVY_TASK_FUNCS.values())
    queue_name = settings.QUEUE_NAME_HEAVY
    # 重任务 worker 不重复跑轻任务 cron（通知重投/清理/SLA 由轻任务 worker 负责）；
    # 重任务本身的退避重试由轻任务 worker 的 recover_tasks_task（run_due_tasks）统一兜底。
    cron_jobs = []
    redis_settings = replace(
        RedisSettings.from_dsn(settings.REDIS_URL),
        conn_timeout=int(settings.REDIS_TIMEOUT),
    )
    max_jobs = 3
    job_timeout = 600
    health_check_interval = 30
    health_check_key = "arq:health-check:heavy"
    max_tries = 1
    retry_jobs = False
