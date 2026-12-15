import secrets
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import DOCX_MIME, VulStatus
from app.core.config import settings
from app.core.deps import DownloadAccess, get_download_viewer, require_perm
from app.core.security import create_download_token, set_download_cookie
from app.core.storage import resolve_export_file_path
from app.core.timeutil import mandays_between, now
from app.core.query import get_or_404, paginate, apply_sort
from app.db import get_session
from app.models import ExportJob, Report, ReportSection, TestingPlan, User, Vul
from app.schemas import (
    BatchExportCheckIn,
    BatchExportIn,
    DownloadTicketIn,
    DownloadTicketOut,
    ExportCheckIn,
    ExportCheckOut,
    ExportJobOut,
    Page,
    ReportExportCheckOut,
    ReportListOut,
    ReportOut,
    ReportPlanBindIn,
    ReportSaveIn,
    ReportSimilarityIn,
    ReportSimilarityOut,
    ReportVulnStateOut,
)
from app.services import (
    plan_service,
    report_binding,
    report_personnel,
    stats_cache,
    template_service,
    vul_service,
)
from app.services.audit_service import audit
from app.services.notify_service import notify
from app.services.report_export import missing_export_fields, resolve_test_period
from app.services.report_html import vuln_section_html as _vuln_section_html
from app.services.report_retest import create_retest_report, snapshot_vul_edits
from app.workers.dispatch import dispatch

router = APIRouter(prefix="/reports", tags=["报告"])


def _download_headers(filename: str, *, inline: bool = False) -> dict[str, str]:
    disposition = "inline" if inline else "attachment"
    return {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
        # 报告属于敏感文件，禁止浏览器 HTTP 缓存；原生下载管理器仍会正常落盘。
        "Cache-Control": "private, no-store",
    }


def _export_filename(job: ExportJob, report: Report | None) -> str:
    return f"{job.title or (report.title if report else 'report')}.{job.fmt}"


async def _available_download_jobs(
    session: AsyncSession,
    job_ids: list[int],
) -> list[ExportJob]:
    """按请求顺序返回已完成且文件仍存在的导出任务。"""
    if not job_ids:
        return []
    rows = (
        await session.execute(
            select(ExportJob).where(ExportJob.id.in_(job_ids), ExportJob.status == "done")
        )
    ).scalars().all()
    by_id = {
        job.id: job
        for job in rows
        if resolve_export_file_path(job.file_path) is not None
    }
    return [by_id[job_id] for job_id in job_ids if job_id in by_id]


async def _batch_zip_response(
    session: AsyncSession,
    jobs: list[ExportJob],
) -> StreamingResponse:
    buf = BytesIO()
    with ZipFile(buf, "w") as zf:
        for job in jobs:
            report = await session.get(Report, job.report_id)
            path = resolve_export_file_path(job.file_path)
            if path is not None:
                zf.write(path, _export_filename(job, report))
    size = buf.getbuffer().nbytes
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            **_download_headers("测试报告批量下载.zip"),
            "Content-Length": str(size),
        },
    )


async def _get_report(session: AsyncSession, report_id: int) -> Report:
    return await get_or_404(session, Report, report_id, "报告不存在")


async def _lock_report(session: AsyncSession, report_id: int) -> Report:
    """加行锁读取报告（P0-2 并发加固）。

    `save_report` 必须先取锁再比对 `revision`：只做「读 revision → 比对 → 写」的三步
    在 READ COMMITTED 下无法互斥——两个并发请求都会读到同一个旧 revision 并双双通过校验，
    后提交者静默覆盖先提交者的内容。`SELECT ... FOR UPDATE` 让同一报告的保存串行化，
    后到者在锁释放后读到已自增的 revision，直接落 409。
    """
    report = (
        await session.execute(select(Report).where(Report.id == report_id).with_for_update())
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(404, "报告不存在")
    return report


async def _auto_mark_fixing(session: AsyncSession, vul_ids: list[int], user: User, report_title: str) -> None:
    """漏洞关联生成报告后自动流转为「修复中」（仅对处于未修复等可流转状态的漏洞生效）。"""
    await vul_service.auto_transition(
        session, vul_ids, 50, user, f"关联报告《{report_title}》，自动进入修复中",
    )


async def _infer_plan_id(session: AsyncSession, vul_ids: list[int]) -> int | None:
    """从章节关联漏洞推导归属测试计划：当且仅当这些漏洞归属唯一非空计划时返回该计划 ID。"""
    ids = [vid for vid in vul_ids if vid]
    if not ids:
        return None
    plan_ids = (
        await session.execute(
            select(Vul.testing_plan_id)
            .where(Vul.id.in_(ids), Vul.testing_plan_id.is_not(None))
            .distinct()
        )
    ).scalars().all()
    return plan_ids[0] if len(plan_ids) == 1 else None


def _vul_status_snapshot(vulns: list[Vul]) -> dict:
    """关联漏洞状态快照 {vul_id: {status, retest_html, retest_json}}，供复测更新判断。"""
    return {
        str(v.id): {
            "status": v.status,
            "retest_html": v.retest_html or "",
            "retest_json": v.retest_json,
        }
        for v in vulns
    }


def _same_vul_status(prev: dict, current: dict) -> bool:
    """两次复测间漏洞状态与内容是否完全一致（并集比较，任一漏洞新增/移除/状态或内容变化均视为有更新）。"""
    return all(prev.get(k) == v for k, v in current.items()) and all(k in current for k in prev)


async def _find_last_retest_report(session: AsyncSession, src: Report) -> Report | None:
    """定位「上一次复测」的报告：源报告自身为复测报告且有快照时优先；
    否则取同计划下最近生成的有状态快照的复测报告（用于判断本次是否重复发起复测）。"""
    if plan_service.is_retest_report_title(src.title) and src.retest_vul_snapshot is not None:
        return src
    if src.testing_plan_id is None:
        return None
    stmt = (
        select(Report)
        .where(
            Report.testing_plan_id == src.testing_plan_id,
            Report.id != src.id,
            Report.retest_vul_snapshot.is_not(None),
        )
        .order_by(Report.id.desc())
        .limit(20)
    )
    for r in (await session.execute(stmt)).scalars().all():
        if plan_service.is_retest_report_title(r.title):
            return r
    return None


@router.get("", response_model=Page[ReportListOut])
async def list_reports(
    search: str = "",
    sort: str = "",
    order: str = "desc",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    cond = []
    if search:
        cond.append(Report.title.ilike(f"%{search}%") | Report.project_name.ilike(f"%{search}%"))
    stmt = select(Report).where(*cond)
    stmt = apply_sort(
        stmt, Report, sort, order,
        {"id", "title", "project_name", "author", "version", "update_time", "create_time"},
        Report.update_time.desc(),
    )
    total, items = await paginate(session, stmt, page, size)
    # 批量取出关联渗透测试工单，用于列表展示「关联工单」信息（工单号 + 测试系统）
    plan_ids = {r.testing_plan_id for r in items if r.testing_plan_id}
    plan_map: dict[int, TestingPlan] = {}
    if plan_ids:
        plan_map = {
            p.id: p
            for p in (
                await session.execute(select(TestingPlan).where(TestingPlan.id.in_(plan_ids)))
            ).scalars().all()
        }
    retest_states = await plan_service.report_retest_state_map(
        session, [(r.id, r.title) for r in items]
    )
    result = []
    for r in items:
        plan = plan_map.get(r.testing_plan_id) if r.testing_plan_id else None
        result.append({
            "id": r.id,
            "title": r.title,
            "project_name": r.project_name,
            "customer": r.customer,
            "author": r.author,
            "test_start": r.test_start,
            "test_end": r.test_end,
            "target_ip": r.target_ip,
            "version": r.version,
            "revision": r.revision,
            "actual_mandays": r.actual_mandays,
            "testing_plan_id": r.testing_plan_id,
            "source_import_batch_id": r.source_import_batch_id,
            "ticket_id": plan.ticket_id if plan else "",
            "ticket_system_name": plan.system_name if plan else "",
            "plan_origin": plan.origin if plan else "",
            "retest_state": retest_states.get(r.id, "none"),
            "create_time": r.create_time,
            "update_time": r.update_time,
        })
    return Page(total=total, items=result)


@router.post("", response_model=ReportOut)
async def create_report(
    body: ReportSaveIn,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    report = Report(
        **body.model_dump(exclude={"sections", "revision", "author"}),
        creator_id=user.id,
        auto_testers=True,
    )
    for s in body.sections:
        report.sections.append(ReportSection(
            order=s.order, title=s.title,
            content_html=s.content_html, content_json=s.content_json, vul_id=s.vul_id,
        ))
    session.add(report)
    await session.flush()
    linked_ids = [s.vul_id for s in body.sections if s.vul_id]
    # 未显式关联计划时，若章节漏洞归属唯一计划则自动回写，保证计划页关联报告数量准确
    if report.testing_plan_id is None:
        report.testing_plan_id = await _infer_plan_id(session, linked_ids)
    plan = (
        await session.get(TestingPlan, report.testing_plan_id)
        if report.testing_plan_id is not None else None
    )
    report.author = report_personnel.build_auto_author(plan)
    await _auto_mark_fixing(session, linked_ids, user, report.title)
    # 漏洞流转（自动进入修复中）会刷新其最后编辑时间，故快照需在流转后采集
    report.vul_edit_snapshot = await snapshot_vul_edits(session, linked_ids)
    # 实际人天自动计算：测试结束日期 - 开始日期 + 1
    report.actual_mandays = mandays_between(report.test_start, report.test_end)
    # 同步刷新关联测试计划的实际人天（仅纳入初测报告，复测报告不计入）
    await plan_service.refresh_mandays(session, report.testing_plan_id)
    await session.commit()
    await session.refresh(report)
    return report


class FromVulnsIn(BaseModel):
    title: str
    vul_ids: list[int]
    testing_plan_id: int | None = None  # 关联测试计划，联动其状态
    project_name: str = ""  # 系统名称：未显式指定时由关联计划自动填充（导出模板封面第二行）


@router.post("/from-vulns", response_model=ReportOut)
async def create_report_from_vulns(
    body: FromVulnsIn,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """从已有漏洞记录一键生成报告，每个漏洞一个章节。"""
    plan = None
    plan_id = body.testing_plan_id
    if plan_id is None:
        # 未显式选择计划时，若所选漏洞归属唯一计划则自动推导
        plan_id = await _infer_plan_id(session, body.vul_ids)
    if plan_id is not None:
        plan = await plan_service.get_plan_or_400(session, plan_id)
    vulns = (await session.execute(select(Vul).where(Vul.id.in_(body.vul_ids)))).scalars().all()
    by_id = {v.id: v for v in vulns}
    # 需求8：标题为空时自动生成「yyyymmdd+测试系统名称+渗透测试报告」；
    # 系统名称未显式指定时取关联计划的测试系统名称（导出模板封面第二行展示）
    title = body.title.strip()
    if not title:
        sys_name = plan.system_name if plan is not None else ""
        title = f"{now().date().strftime('%Y%m%d')}{sys_name}渗透测试报告"
    report = Report(
        title=title,
        author=report_personnel.build_auto_author(plan),
        project_name=body.project_name.strip() or (plan.system_name if plan is not None else ""),
        testing_plan_id=plan_id, creator_id=user.id, auto_testers=True,
    )
    order = 0
    for vid in body.vul_ids:
        vul = by_id.get(vid)
        if vul is None:
            continue
        report.sections.append(ReportSection(
            order=order, title=vul.title,
            content_html=_vuln_section_html(vul), vul_id=vul.id,
        ))
        order += 1
    session.add(report)
    await session.flush()
    await _auto_mark_fixing(session, [v.id for v in vulns], user, report.title)
    # 漏洞流转（自动进入修复中）会刷新其最后编辑时间，故快照需在流转后采集
    report.vul_edit_snapshot = await snapshot_vul_edits(session, [v.id for v in vulns])
    if plan is not None:
        # 报告已生成，计划进入初测完成阶段
        if vul_service.can_plan_transition(plan.status, 30):
            plan.status = 30
        if not plan.first_test_done_time:
            plan.first_test_done_time = now().date().isoformat()
        # 工单级复测状态重算：已「复测完成」工单被关联未闭环漏洞（如新增漏洞生成的报告）时回退「复测中」
        await vul_service.sync_plan_retest_state(session, plan_ids=[plan.id])
    # 实际人天自动计算：测试结束日期 - 开始日期 + 1
    report.actual_mandays = mandays_between(report.test_start, report.test_end)
    # 同步刷新关联测试计划的实际人天（仅纳入初测报告，复测报告不计入）
    await plan_service.refresh_mandays(session, report.testing_plan_id)
    await session.commit()
    await session.refresh(report)
    return report


@router.post("/similarity-check", response_model=ReportSimilarityOut)
async def check_report_similarity(
    body: ReportSimilarityIn,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """再次生成报告前的高度相似性检查。

    对比历史报告的基础信息（标题 + 归属测试计划 + 所选漏洞集合）以及所选漏洞的
    最后编辑时间（生成时的快照），两者完全一致则判定为高度相似，供前端弹窗确认
    是否仍要继续生成。
    """
    vul_ids = sorted({v for v in body.vul_ids if v})
    if not vul_ids:
        return ReportSimilarityOut()
    plan_id = body.testing_plan_id
    if plan_id is None:
        plan_id = await _infer_plan_id(session, vul_ids)
    candidates = (
        await session.execute(
            select(Report)
            .where(Report.title == body.title, Report.testing_plan_id == plan_id)
            .order_by(Report.id.desc())
            .limit(20)
        )
    ).scalars().all()
    current = await snapshot_vul_edits(session, vul_ids)
    vul_set = set(vul_ids)
    matched: list[Report] = []
    for r in candidates:
        if r.vul_edit_snapshot is not None:
            if r.vul_edit_snapshot == current:
                matched.append(r)
            continue
        # 历史报告（快照缺失，如早于相似性功能上线的存量报告）：
        # 校验关联漏洞集合与当前一致后，回填当前编辑时间快照并判定相似（幂等）。
        # 漏洞的最后编辑时间是绝对值，若生成后未再编辑则回填值即生成时值。
        linked = {s.vul_id for s in r.sections if s.vul_id}
        if linked != vul_set:
            continue
        r.vul_edit_snapshot = current
        matched.append(r)
    if matched:
        await session.commit()
    return ReportSimilarityOut(similar=bool(matched), matched_reports=matched)


@router.post("/batch-export")
async def batch_export(
    body: BatchExportIn,
    request: Request,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量导出：复用最近一次成功导出的文件，否则创建导出任务并排队生成。

    返回 [{report_id, job_id, status, title}]，前端据此轮询批量状态后打包下载。"""
    if body.fmt != "docx":
        raise HTTPException(400, "仅支持导出 DOCX")
    fmt = body.fmt
    jobs: list[dict] = []
    pending: list[ExportJob] = []
    for rid in body.report_ids:
        report = await session.get(Report, rid)
        if report is None:
            continue
        done = (
            await session.execute(
                select(ExportJob)
                .where(ExportJob.report_id == rid, ExportJob.fmt == fmt, ExportJob.status == "done")
                .order_by(ExportJob.id.desc()).limit(1)
            )
        ).scalar_one_or_none()
        if done is not None and resolve_export_file_path(done.file_path) is not None:
            jobs.append({
                "report_id": rid, "job_id": done.id, "status": "done", "fmt": done.fmt, "title": report.title,
                "toc_auto_updated": done.toc_auto_updated,
            })
            continue
        job = ExportJob(
            report_id=rid, title=report.title, fmt=fmt,
            creator_id=user.id, report_snapshot=report.fingerprint(),
        )
        session.add(job)
        await session.flush()
        jobs.append({
            "report_id": rid, "job_id": job.id, "status": job.status, "fmt": job.fmt, "title": report.title,
            "toc_auto_updated": job.toc_auto_updated,
        })
        pending.append(job)
    await session.commit()
    for job in pending:
        await dispatch(request.app, "export_report_task", job.id, job_id=f"export:{job.id}")
    return jobs


@router.post("/batch-export-check", response_model=list[ReportExportCheckOut])
async def batch_export_check(
    body: BatchExportCheckIn,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量导出前汇总各报告的空字段，供一次确认后继续导出。"""
    results: list[ReportExportCheckOut] = []
    seen: set[int] = set()
    for report_id in body.report_ids:
        if report_id in seen:
            continue
        seen.add(report_id)
        report = await session.get(Report, report_id)
        if report is None:
            continue
        results.append(ReportExportCheckOut(
            report_id=report.id,
            title=report.title,
            missing_fields=await missing_export_fields(session, report),
        ))
    return results


@router.get("/export-jobs/status")
async def export_jobs_status(
    job_ids: str = "",
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量轮询导出任务状态（job_ids 逗号分隔）。"""
    ids = [int(x) for x in job_ids.split(",") if x.strip().isdigit()]
    if not ids:
        return []
    rows = (
        await session.execute(select(ExportJob).where(ExportJob.id.in_(ids)))
    ).scalars().all()
    return [
        {"job_id": j.id, "report_id": j.report_id, "status": j.status,
         "fmt": j.fmt, "error": j.error, "title": j.title, "toc_auto_updated": j.toc_auto_updated}
        for j in rows
    ]


@router.get("/batch-download")
async def batch_download(
    job_ids: str = "",
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """将勾选报告已完成的导出文件打包为 zip 下载。"""
    ids = [int(x) for x in job_ids.split(",") if x.strip().isdigit()]
    if not ids:
        raise HTTPException(400, "未选择导出任务")
    jobs = await _available_download_jobs(session, ids)
    if not jobs:
        raise HTTPException(404, "暂无可下载的导出文件，请等待导出完成后再试")
    return await _batch_zip_response(session, jobs)


@router.post("/download-tickets", response_model=DownloadTicketOut)
async def create_download_ticket(
    body: DownloadTicketIn,
    request: Request,
    response: Response,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """签发短时报告下载凭证；真正的凭证放在 HttpOnly Cookie，不进入 URL。"""
    job_ids = list(dict.fromkeys(body.job_ids))
    jobs = await _available_download_jobs(session, job_ids)
    if not jobs:
        raise HTTPException(404, "暂无可下载的导出文件，请等待导出完成后再试")
    if len(job_ids) == 1 and len(jobs) != 1:
        raise HTTPException(404, "导出文件不存在或尚未生成完成")

    sid = str(getattr(request.state, "session_id", "") or "")
    if not sid:
        raise HTTPException(401, "登录状态缺少会话标识，请重新登录")
    ticket = secrets.token_hex(16)
    kind = "export" if len(job_ids) == 1 else "batch"
    token = create_download_token(
        user.id,
        user.token_version,
        sid,
        ticket,
        kind,
        [job.id for job in jobs],
        expires_seconds=settings.DOWNLOAD_TOKEN_EXPIRE_SECONDS,
    )
    set_download_cookie(response, ticket, token)
    response.headers["Cache-Control"] = "no-store"
    if kind == "export":
        report = await session.get(Report, jobs[0].report_id)
        filename = _export_filename(jobs[0], report)
    else:
        filename = "测试报告批量下载.zip"
    return DownloadTicketOut(
        url=f"/api/v1/reports/downloads/{ticket}",
        filename=filename,
        expires_in=settings.DOWNLOAD_TOKEN_EXPIRE_SECONDS,
    )


@router.get("/downloads/{ticket_id}")
async def download_ticket(
    ticket_id: str,
    access: DownloadAccess = Depends(get_download_viewer),
    session: AsyncSession = Depends(get_session),
):
    """浏览器原生下载入口：仅接受与 ticket 路径绑定的短时 Cookie。"""
    jobs = await _available_download_jobs(session, access.job_ids)
    if not jobs:
        raise HTTPException(404, "导出文件已被清理")
    if access.kind == "export":
        if len(access.job_ids) != 1 or len(jobs) != 1:
            raise HTTPException(404, "导出文件不存在或尚未生成完成")
        report = await session.get(Report, jobs[0].report_id)
        path = resolve_export_file_path(jobs[0].file_path)
        if path is None:
            raise HTTPException(404, "导出文件已被清理")
        return FileResponse(
            path,
            headers=_download_headers(_export_filename(jobs[0], report)),
        )
    return await _batch_zip_response(session, jobs)


@router.get("/{report_id}", response_model=ReportOut)
async def get_report(
    report_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    return await _get_report(session, report_id)


@router.put("/{report_id}/testing-plan", response_model=ReportOut)
async def rebind_report_testing_plan(
    report_id: int,
    body: ReportPlanBindIn,
    request: Request,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """将导入自动创建的报告及其漏洞迁移到正确工单，旧自动工单无引用时清理。"""
    report = await report_binding.rebind_imported_report(
        session, report_id, body.testing_plan_id, body.revision, user,
    )
    stats_cache.invalidate()
    await audit(session, request, "report_rebind_plan", user, {
        "target": f"reports/{report_id}",
        "testing_plan_id": body.testing_plan_id,
    })
    return report


@router.put("/{report_id}", response_model=ReportOut)
async def save_report(
    report_id: int,
    body: ReportSaveIn,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """全量保存报告（元信息 + 章节），revision 乐观锁防止并发覆盖。"""
    report = await _lock_report(session, report_id)
    if body.revision != report.revision:
        raise HTTPException(409, "报告已被他人修改，请刷新后重试")

    old_plan_id = report.testing_plan_id  # 保存后可能换计划，需分别刷新新旧计划的人天
    old_linked = {s.vul_id for s in report.sections if s.vul_id}
    for k, v in body.model_dump(exclude={"sections", "revision", "author"}).items():
        setattr(report, k, v)
    report.sections.clear()
    await session.flush()
    for s in body.sections:
        report.sections.append(ReportSection(
            order=s.order, title=s.title,
            content_html=s.content_html, content_json=s.content_json, vul_id=s.vul_id,
        ))
    report.revision += 1
    # 编辑中新关联进来的漏洞同样自动进入修复中
    new_linked = [s.vul_id for s in body.sections if s.vul_id and s.vul_id not in old_linked]
    await _auto_mark_fixing(session, new_linked, user, report.title)
    # 快照反映最终状态（新关联漏洞流转会刷新其最后编辑时间），在流转后采集
    report.vul_edit_snapshot = await snapshot_vul_edits(
        session, [s.vul_id for s in body.sections if s.vul_id]
    )
    # 报告尚未关联计划时，若章节漏洞归属唯一计划则自动回写（不覆盖已有值）
    if report.testing_plan_id is None:
        report.testing_plan_id = await _infer_plan_id(
            session, [s.vul_id for s in body.sections if s.vul_id]
        )
    # 实际人天自动计算：测试结束日期 - 开始日期 + 1（用户手动修改时间后以修改后的时间为准）
    report.actual_mandays = mandays_between(report.test_start, report.test_end)
    # 同步刷新关联测试计划的实际人天（仅纳入初测报告，复测报告不计入）
    await plan_service.refresh_mandays(session, report.testing_plan_id)
    if old_plan_id and old_plan_id != report.testing_plan_id:
        await plan_service.refresh_mandays(session, old_plan_id)
    await session.commit()
    await session.refresh(report)
    return report


@router.post("/{report_id}/retest", response_model=ReportOut)
async def retest_report(
    report_id: int,
    request: Request,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """报告列表/测试计划点击「发起复测」：未修复关联漏洞自动流转为复测中，并自动生成复测报告。

    支持从以下状态进入复测：
    - 修复中(50) → 复测中(55)：标准链路
    - 未修复(10) → 复测中(55)：修复状态冗余兜底
    - 复测中(55) → 复测中(55)：已处于复测中则幂等跳过
    - 已修复(60) → 保持已修复不变：发起复测仅对未修复漏洞生效，已闭环漏洞不重新进入复测

    防重复发起复测：再次点击发起复测时对比上一次复测的漏洞状态快照，若漏洞状态与复测内容
    均未变化则阻止生成新报告（返回 400），且不新增复测轮次；有更新才生成新报告进入下一轮。

    复测报告规则：
    - 标题：当前发起复测日期（YYYYMMDD）为标题前八位，尾部将原「渗透测试报告」替换为「渗透测试复测报告」；
      同日多次复测标题重复时自动追加「-1」「-2」后缀；
    - 测试周期：开始时间 = 发起复测时间，结束时间 = 生成当天（导出日期默认值，用户可手动修改）；
    - 实际人天自动计算 = 结束日期 - 开始日期。
    """
    report = await _get_report(session, report_id)
    vul_ids = [s.vul_id for s in report.sections if s.vul_id]
    if not vul_ids:
        raise HTTPException(400, "该报告没有关联任何漏洞，无法发起复测")
    vulns = (await session.execute(select(Vul).where(Vul.id.in_(vul_ids)))).scalars().all()
    # 需求：再次发起复测时对比上一次复测的漏洞状态快照，状态/内容未更新则阻止（不生成新报告、不增加轮次）
    last_retest = await _find_last_retest_report(session, report)
    if last_retest is not None and last_retest.retest_vul_snapshot:
        if _same_vul_status(last_retest.retest_vul_snapshot, _vul_status_snapshot(vulns)):
            raise HTTPException(400, "复测结果未更新，无需生成新的复测报告")
    # 需求：发起复测仅对未修复漏洞生效，已修复(60)漏洞保持原状态，不重新进入复测中
    unfixed_vul_ids = [v.id for v in vulns if v.status != VulStatus.FIXED]
    changed = await vul_service.auto_transition(
        session, unfixed_vul_ids, 55, user, f"报告《{report.title}》发起复测，自动进入复测中",
    )
    # 对于已处于复测中(55)的漏洞，虽未在 changed 中但同样视为复测流程已发起
    already_retesting = [v for v in vulns if v.status == 55 and v.id not in {c.id for c in changed}]
    effective_changed = bool(changed) or bool(already_retesting)
    # 仅当确有漏洞进入复测时才联动测试计划进入复测中，避免全部漏洞已修复时误流转
    round_row = None
    if effective_changed and report.testing_plan_id is not None:
        plan = await session.get(TestingPlan, report.testing_plan_id)
        if plan is not None:
            if vul_service.can_plan_transition(plan.status, 50):
                plan.status = 50  # 初测完成/提请复测 → 复测中
            round_row = plan_service.start_retest_round(
                session, plan, f"报告《{report.title}》发起复测", user.id, force=True,
                src_report_id=report.id,
            )
    # 自动生成复测报告（记录本次发起复测后漏洞状态快照供下次对比；同日标题重复自动加 -1/-2 后缀）
    retest = await create_retest_report(
        session, report, user, vul_snapshot=_vul_status_snapshot(vulns),
    )
    # 本轮次关联到本次生成的复测报告：删除该报告时回退对应轮次，保证复测轮数一致
    if round_row is not None:
        round_row.report_id = retest.id
    # 同步刷新关联测试计划的实际人天（复测报告标题含「复测」不计入，值保持不变）
    await plan_service.refresh_mandays(session, report.testing_plan_id)
    await session.commit()
    await session.refresh(retest)
    await audit(session, request, "vuln_transition", user, {
        "op": "report_retest", "target": f"reports/{report_id}", "title": report.title,
        "to": "复测中", "retest_report": f"reports/{retest.id}",
    })
    if changed:
        await notify(request.app, session, "vuln_transition",
                     title=f"《{report.title}》关联漏洞（{len(changed)} 个）",
                     **{"from": "未修复/修复中", "to": "复测中"},
                     operator=user.realname or user.username)
    return retest


@router.get("/{report_id}/vuln-states", response_model=list[ReportVulnStateOut])
async def report_vuln_states(
    report_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """报告关联漏洞的状态与复测详情，供复测编辑面板渲染。"""
    report = await _get_report(session, report_id)
    vul_ids = [s.vul_id for s in report.sections if s.vul_id]
    if not vul_ids:
        return []
    vulns = (await session.execute(select(Vul).where(Vul.id.in_(vul_ids)))).scalars().all()
    by_id = {v.id: v for v in vulns}
    return [
        ReportVulnStateOut(
            vul_id=v.id, title=v.title, status=v.status, level=v.level,
            vul_type=v.vul_type, layer=v.layer,
            retest_html=v.retest_html, retest_json=v.retest_json,
        )
        for vid in vul_ids if (v := by_id.get(vid))
    ]


@router.delete("/{report_id}")
async def delete_report(
    report_id: int,
    request: Request,
    operator: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    report = await session.get(Report, report_id)
    if report:
        title = report.title
        # 删除由本次发起复测产生的复测报告时，回退对应复测轮次，保持复测轮数与报告一致
        if report.testing_plan_id is not None:
            plan = await session.get(TestingPlan, report.testing_plan_id)
            if plan is not None:
                await plan_service.rollback_retest_round_by_report(session, plan, report_id)
        await session.execute(
            ExportJob.__table__.delete().where(ExportJob.report_id == report_id)
        )
        await session.delete(report)
        await session.commit()
        await audit(session, request, "report_delete", operator, {"target": f"reports/{report_id}", "title": title})
    return {"msg": "删除成功"}


class ExportIn(BaseModel):
    fmt: str = "docx"


@router.post("/{report_id}/export-check", response_model=ExportCheckOut)
async def check_export_duplicate(
    report_id: int,
    body: ExportCheckIn,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """导出前重复判断：报告内容指纹与最近一次同格式成功导出完全一致则判定重复。

    指纹包含报告编辑版本、报告更新时间与关联漏洞编辑时间快照，任一变化即视为内容有变。
    """
    if body.fmt != "docx":
        raise HTTPException(400, "仅支持导出 DOCX")
    fmt = body.fmt
    report = await _get_report(session, report_id)
    missing_fields = await missing_export_fields(session, report)
    last = (
        await session.execute(
            select(ExportJob)
            .where(ExportJob.report_id == report_id, ExportJob.fmt == fmt, ExportJob.status == "done")
            .order_by(ExportJob.id.desc()).limit(1)
        )
    ).scalar_one_or_none()
    base = ExportCheckOut(
        report_id=report_id,
        report_title=report.title,
        fmt=fmt,
        missing_fields=missing_fields,
    )
    if last is None or last.report_snapshot is None:
        return base
    if last.report_snapshot == report.fingerprint():
        file_size: int | None = None
        file_name = ""
        if last.file_path:
            p = resolve_export_file_path(last.file_path)
            file_name = p.name if p is not None else Path(last.file_path).name
            if p is not None:
                try:
                    file_size = p.stat().st_size
                except OSError:
                    file_size = None
        return ExportCheckOut(
            duplicate=True,
            missing_fields=missing_fields,
            report_id=report_id,
            report_title=report.title,
            fmt=last.fmt,
            last_job_id=last.id,
            last_time=last.finish_time or last.create_time,
            last_status=last.status,
            last_version=report.version,
            last_file_name=file_name,
            last_file_size=file_size,
        )
    return base


@router.post("/{report_id}/export", response_model=ExportJobOut)
async def export_report(
    report_id: int,
    body: ExportIn,
    request: Request,
    user: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    if body.fmt != "docx":
        raise HTTPException(400, "仅支持导出 DOCX")
    report = await _get_report(session, report_id)
    # 测试周期自动预填（仅当字段为空，不覆盖用户已填写值）：
    # 开始日期 = 关联漏洞最早提交日期，结束日期 = 当天
    report.test_start, report.test_end = await resolve_test_period(session, report)
    # 实际人天自动计算：测试结束日期 - 开始日期 + 1（导出时预填周期同样会刷新该值）
    report.actual_mandays = mandays_between(report.test_start, report.test_end)
    # 同步刷新关联测试计划的实际人天（仅纳入初测报告，复测报告不计入）
    await plan_service.refresh_mandays(session, report.testing_plan_id)
    # 预填测试周期会触发报告 update_time（onupdate）刷新，且该值不会回写对象属性，
    # 需 flush + refresh 后采集指纹，确保与最终落库状态一致
    await session.flush()
    await session.refresh(report)
    # P1-4 模板中心：按报告类型选择启用模板，记录到导出任务（历史报告可追溯）。
    # 无启用模板时 template_id 为空，导出回退包内默认模板。
    report_type = "retest" if plan_service.is_retest_report_title(report.title) else "penetration"
    tpl = await template_service.pick_template(session, report_type)
    job = ExportJob(
        report_id=report_id, title=report.title, fmt=body.fmt,
        creator_id=user.id, report_snapshot=report.fingerprint(),
        template_id=tpl.id if tpl else None,
        template_version=tpl.version if tpl else 0,
        template_name=tpl.name if tpl else "",
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    await dispatch(request.app, "export_report_task", job.id, job_id=f"export:{job.id}")
    await audit(session, request, "report_export", user, {
        "target": f"reports/{report_id}", "title": report.title, "fmt": body.fmt,
        "template": job.template_name, "template_version": job.template_version,
    })
    return job


@router.get("/{report_id}/exports", response_model=list[ExportJobOut])
async def list_export_jobs(
    report_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    jobs = (
        await session.execute(
            select(ExportJob).where(ExportJob.report_id == report_id)
            .order_by(ExportJob.id.desc()).limit(20)
        )
    ).scalars().all()
    return jobs


@router.get("/exports/{job_id}/download")
async def download_export(
    job_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    job = await session.get(ExportJob, job_id)
    if job is None or job.status != "done":
        raise HTTPException(404, "导出文件不存在或尚未生成完成")
    path = resolve_export_file_path(job.file_path)
    if path is None:
        raise HTTPException(404, "导出文件已被清理")
    report = await session.get(Report, job.report_id)
    return FileResponse(
        path,
        headers=_download_headers(_export_filename(job, report)),
    )


@router.get("/exports/{job_id}/preview")
async def preview_export(
    job_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """在线预览导出文件：直接返回 DOCX，由前端 File Viewer 渲染。"""
    job = await session.get(ExportJob, job_id)
    if job is None or job.status != "done":
        raise HTTPException(404, "导出文件不存在或尚未生成完成")
    if job.fmt != "docx":
        raise HTTPException(404, "导出文件不是 DOCX")
    path = resolve_export_file_path(job.file_path)
    if path is None:
        raise HTTPException(404, "导出文件已被清理")
    report = await session.get(Report, job.report_id)
    return FileResponse(
        path,
        media_type=DOCX_MIME,
        headers=_download_headers(_export_filename(job, report), inline=True),
    )


@router.delete("/exports/{job_id}")
async def delete_export(
    job_id: int,
    _: User = Depends(require_perm("report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """删除导出记录及其生成的报告文件。"""
    job = await session.get(ExportJob, job_id)
    if job is None:
        raise HTTPException(404, "导出记录不存在")
    if job.status in ("pending", "running"):
        raise HTTPException(400, "导出任务进行中，请稍后再删除")
    if job.file_path:
        path = resolve_export_file_path(job.file_path)
        if path is not None:
            path.unlink(missing_ok=True)
    await session.delete(job)
    await session.commit()
    return {"msg": "删除成功"}
