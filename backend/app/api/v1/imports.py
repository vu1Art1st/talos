import logging
import uuid
import hashlib
import os
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import DOCX_MIME
from app.core.config import settings
from app.core.query import delete_by_id_if_exists, get_or_404, paginate, apply_sort
from app.core.deps import require_perm
from app.core.xlsx import xlsx_response
from app.db import get_session
from app.models import Asset, ImportBatch, ImportRecord, ImportRecordChange, Report, TestingPlan, User, Vul
from app.schemas import (
    BatchConfirmIn,
    BatchConfirmItemOut,
    BatchConfirmOut,
    ImportBatchOut,
    ImportConfirmIn,
    ImportDuplicateGroupOut,
    ImportDuplicateReportOut,
    ImportRecordChangeOut,
    ImportRecordMergeIn,
    ImportRecordOut,
    ImportRecordUpdateIn,
    ImportRetryOut,
    ImportTesterCandidateOut,
    ImportTesterPreviewGroupOut,
    ImportTesterPreviewIn,
    ImportTesterPreviewOut,
    Page,
    UserBrief,
)
from app.services import import_governance, import_identity, import_service
from app.services.audit_service import audit
from app.services.docx_parser import _map_level_report, build_import_template
from app.workers.dispatch import dispatch

router = APIRouter(prefix="/imports", tags=["Word导入"])

logger = logging.getLogger(__name__)


def _batch_chrono_key(batch: ImportBatch) -> tuple:
    """批量确认时序排序键：报告日期(旧→新) → 复测轮次 → 批次 id。

    同一工单下相同名称的漏洞会跨报告去重合并，必须按「旧报告 → 新报告」顺序处理，
    否则较新复测报告的「已修复」会被较旧报告（修复中/未修复）覆盖，
    导致最终漏洞状态与最新报告不一致（批量确认时序 bug）。
    """
    meta = batch.meta_json or {}
    date = (meta.get("report_date") or "").strip()
    seq = int(meta.get("retest_round_seq") or 0)
    return (date, seq, batch.id)


# .docx 本质是 ZIP 包，ZIP 文件头魔术字节为 PK\x03\x04
DOCX_MAGIC = b"PK\x03\x04"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@router.get("/template")
async def download_template(_: User = Depends(require_perm("import:manage"))):
    doc = build_import_template()
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    filename = quote("漏洞导入模板.docx")
    return StreamingResponse(
        buf,
        media_type=DOCX_MIME,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("", response_model=ImportBatchOut)
async def upload_docx(
    request: Request,
    file: UploadFile,
    allow_duplicate: bool = Query(False),
    user: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(400, "仅支持 .docx 格式的 Word 文档")
    # 流式落盘并计算 SHA-256（避免 50MB 大文件一次性读入内存）：临时文件直接建在目标 storage
    # 目录内（同卷原子 replace，避免系统 /tmp 与数据盘跨盘符 move 失败），确认非重复后原子改名。
    sha = hashlib.sha256()
    total = 0
    first_chunk = b""
    upload_dir = settings.storage_sub("uploads", "imports")
    staging_path = upload_dir / f".staging_{uuid.uuid4().hex}.docx.part"
    tmp_path = None
    try:
        with open(staging_path, "wb") as tmp:
            tmp_path = str(staging_path)
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(400, "文件大小不能超过 50MB")
                if not first_chunk:
                    first_chunk = chunk[:8]
                sha.update(chunk)
                tmp.write(chunk)
            tmp.flush()
            os.fsync(tmp.fileno())
        if total == 0 or not first_chunk.startswith(DOCX_MAGIC):
            raise HTTPException(400, "文件内容不是有效的 .docx（Word）文档")
    except Exception:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)
        raise

    file_hash = sha.hexdigest()
    duplicate = await import_identity.find_duplicate_batch(session, file_sha256=file_hash)
    if duplicate is not None and not allow_duplicate:
        Path(tmp_path).unlink(missing_ok=True)
        report = (
            await session.execute(
                select(Report).where(Report.source_import_batch_id == duplicate.id).limit(1)
            )
        ).scalar_one_or_none()
        detail = ImportDuplicateReportOut(
            duplicate=True,
            code="duplicate_import_file",
            batch_id=duplicate.id,
            filename=duplicate.filename,
            status=duplicate.status,
            create_time=duplicate.create_time,
            report_id=report.id if report is not None else None,
            report_deleted=report is None,
            message="检测到历史上传过相同文件，是否继续上传？",
        )
        raise HTTPException(409, detail.model_dump(mode="json"))

    rel_name = f"{uuid.uuid4().hex}.docx"
    path = upload_dir / rel_name
    Path(tmp_path).replace(path)

    batch = ImportBatch(
        filename=file.filename,
        file_path=f"uploads/imports/{rel_name}",
        file_sha256=file_hash,
        duplicate_acknowledged=allow_duplicate, creator_id=user.id,
    )
    session.add(batch)
    await session.commit()
    await session.refresh(batch)

    await dispatch(request.app, "parse_import_task", batch.id, job_id=f"parse:{batch.id}")
    return batch


async def _precheck_confirm_targets(
    session: AsyncSession, testing_plan_id: int | None, asset_id: int | None
) -> None:
    """前置校验统一工单/资产的存在性，避免逐批次重复查询。"""
    if testing_plan_id is not None and await session.get(TestingPlan, testing_plan_id) is None:
        raise HTTPException(400, "指定的渗透测试工单不存在")
    if asset_id is not None and await session.get(Asset, asset_id) is None:
        raise HTTPException(400, "指定的资产不存在")


async def _count_parsed_records(session: AsyncSession, batch_id: int) -> int:
    """批次内待入库（parsed）记录数，为 0 表示无可用数据。"""
    return (
        await session.execute(
            select(func.count(ImportRecord.id)).where(
                ImportRecord.batch_id == batch_id, ImportRecord.status == "parsed",
            )
        )
    ).scalar_one()


async def _confirm_one_batch(
    session: AsyncSession, request: Request, user: User, body: BatchConfirmIn,
    bid: int, batch: ImportBatch, tester_user_ids: list[int],
) -> tuple[BatchConfirmItemOut, int | None]:
    """确认单个批次（失败只回滚该批次，不影响其余批次）。

    返回 `(批次明细, 该批次生成的报告 id)`；无待入库记录时状态为 skipped。
    """
    if not await _count_parsed_records(session, bid):
        return BatchConfirmItemOut(
            batch_id=bid, filename=batch.filename, status="skipped",
            detail="没有可入库的记录（可能已全部确认）",
        ), None
    filename = batch.filename  # rollback 会过期 ORM 属性，先缓存本地字符串避免异步懒加载
    try:
        result = await import_service.confirm_batch_internal(
            session, batch, user,
            None, body.asset_id, None, body.testing_plan_id, body.allow_duplicate, tester_user_ids,
            app=request.app,
        )
        if not result.replayed:  # 幂等重放不写审计（未产生新的业务变更）
            await audit(session, request, "import_confirm", user, {
                "target": f"imports/{bid}", "created": result.created,
            })
        return BatchConfirmItemOut(
            batch_id=bid, filename=batch.filename,
            status="confirmed", detail=result.msg,
        ), result.report_id
    except HTTPException as exc:
        await session.rollback()
        # 并发确认中（409 且提示稍后重试）按 skipped 处理；查重拦截（409 duplicate_import_report）
        # 必须作为 failed 透出明确原因，让用户知道是重复报告而非「稍后刷新即可」。
        detail_msg = (
            str(exc.detail.get("message") or "请求冲突")
            if isinstance(exc.detail, dict)
            else str(exc.detail)
        )
        busy = exc.status_code == 409 and exc.detail == import_service.CONFIRM_BUSY_MSG
        status = "skipped" if busy else "failed"
        return BatchConfirmItemOut(
            batch_id=bid, filename=filename, status=status, detail=detail_msg,
        ), None
    except Exception:
        await session.rollback()
        logger.exception("批量确认批次 %s 失败", bid)
        return BatchConfirmItemOut(
            batch_id=bid, filename=filename, status="failed",
            detail="确认失败，请重试或进入预览逐批处理",
        ), None


@router.post("/batch-confirm", response_model=BatchConfirmOut)
async def batch_confirm_batches(
    body: BatchConfirmIn,
    request: Request,
    user: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量确认入库：勾选多个导入批次，统一指定工单/资产，逐批次复用单批确认逻辑。

    单批次失败只回滚该批次，不影响其余批次；无待入库记录（已确认/解析失败等）计入 skipped；
    返回各批次明细与本次生成/关联的报告 id 列表，前端据此调用批量导出。
    """
    batch_ids = list(dict.fromkeys(body.batch_ids))  # 去重保序
    if not batch_ids:
        raise HTTPException(400, "未选择任何导入批次")
    await _precheck_confirm_targets(session, body.testing_plan_id, body.asset_id)

    details: list[BatchConfirmItemOut] = []
    confirmed = skipped = failed = 0
    report_ids: list[int] = []
    # 预加载全部批次并按报告时序排序（旧→新）：同一工单下相同名称漏洞会跨报告去重合并，
    # 必须从旧到新处理，确保最新报告的「已修复」最终生效而非被较旧报告覆盖
    batches: list[tuple[int, ImportBatch | None]] = [
        (bid, await session.get(ImportBatch, bid)) for bid in batch_ids
    ]
    batches.sort(key=lambda item: _batch_chrono_key(item[1]) if item[1] is not None else ("", 0, 0))
    tester_selection_map: dict[int, list[int]] = {}
    for selection in body.tester_selections:
        selected = tester_selection_map.setdefault(selection.batch_id, [])
        for user_id in selection.user_ids:
            if user_id not in selected:
                selected.append(user_id)
    for bid, batch in batches:
        if batch is None:
            failed += 1
            details.append(BatchConfirmItemOut(
                batch_id=bid, filename="", status="failed", detail="导入批次不存在",
            ))
            continue
        item, report_id = await _confirm_one_batch(
            session, request, user, body, bid, batch,
            tester_selection_map.get(bid, []),
        )
        details.append(item)
        if item.status == "confirmed":
            confirmed += 1
        elif item.status == "skipped":
            skipped += 1
        else:
            failed += 1
        if report_id is not None:
            report_ids.append(report_id)
    return BatchConfirmOut(
        confirmed=confirmed, skipped=skipped, failed=failed,
        report_ids=report_ids, details=details,
    )


@router.get("", response_model=Page[ImportBatchOut])
async def list_batches(
    sort: str = "",
    order: str = "desc",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(ImportBatch)
    stmt = apply_sort(
        stmt, ImportBatch, sort, order,
        {"id", "filename", "status", "total", "success", "failed", "create_time"},
        ImportBatch.id.desc(),
    )
    total, items = await paginate(session, stmt, page, size)
    return Page(total=total, items=items)


@router.get("/level-mismatches")
async def level_mismatches(
    batch_ids: str = Query("", description="逗号分隔的批次ID；为空表示全部待入库批次"),
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """待入库批次中「风险问题汇总」与「风险问题详情」等级不一致的记录。

    入库以详情等级为准，此处供导入预览页与批量确认弹窗在落库前统一提醒用户。
    必须声明在 /{batch_id} 之前，否则会被路径参数路由抢先匹配。
    """
    stmt = (
        select(ImportRecord, ImportBatch.filename)
        .join(ImportBatch, ImportRecord.batch_id == ImportBatch.id)
        .where(
            ImportRecord.status == "parsed",
            ImportRecord.level_mismatch.is_(True),
        )
        .order_by(ImportRecord.batch_id, ImportRecord.seq)
    )
    ids = [int(x) for x in batch_ids.replace(",", " ").split() if x.isdigit()]
    if ids:
        stmt = stmt.where(ImportRecord.batch_id.in_(ids))
    rows = (await session.execute(stmt)).all()
    return [
        {
            "batch_id": rec.batch_id,
            "filename": filename,
            "record_id": rec.id,
            "title": rec.title,
            "level": rec.level,  # 实际入库等级（详情优先）
            "level_summary": _map_level_report(rec.level_summary_text or ""),
            "level_summary_text": rec.level_summary_text,
            "level_detail_text": rec.level_detail_text,
        }
        for rec, filename in rows
    ]


@router.post("/tester-preview", response_model=ImportTesterPreviewOut)
async def preview_import_testers(
    body: ImportTesterPreviewIn,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """只读预览导入报告将关联工单的现有认领者与可追加候选。"""
    batch_ids = list(dict.fromkeys(body.batch_ids))
    if not batch_ids:
        raise HTTPException(400, "未选择任何导入批次")
    explicit_plan = None
    if body.testing_plan_id is not None:
        explicit_plan = await session.get(TestingPlan, body.testing_plan_id)
        if explicit_plan is None:
            raise HTTPException(400, "指定的渗透测试工单不存在")
        await session.refresh(explicit_plan, attribute_names=["testers"])
    batches: list[ImportBatch] = []
    for bid in batch_ids:
        batch = await session.get(ImportBatch, bid)
        if batch is not None and batch.doc_kind == "report" and batch.status == "parsed":
            batches.append(batch)
    batches.sort(key=_batch_chrono_key)
    groups = await import_service.preview_plan_testers(
        session, batches, explicit_plan=explicit_plan,
    )
    return ImportTesterPreviewOut(groups=[
        ImportTesterPreviewGroupOut(
            plan_id=group.plan.id if group.plan is not None else None,
            ticket_id=group.plan.ticket_id if group.plan is not None else "",
            system_name=group.system_name,
            will_create_plan=group.plan is None,
            batch_ids=group.batch_ids,
            existing_testers=[UserBrief.model_validate(user) for user in group.existing_testers],
            candidates=[
                ImportTesterCandidateOut(
                    id=candidate.user.id,
                    username=candidate.user.username,
                    realname=candidate.user.realname or "",
                    batch_ids=candidate.batch_ids,
                )
                for candidate in group.candidates
            ],
            unmatched_names=group.unmatched_names,
        )
        for group in groups
    ])


@router.get("/{batch_id}/duplicate-report", response_model=ImportDuplicateReportOut)
async def duplicate_report(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """解析完成后按业务指纹检查历史报告，供确认入库前提示用户。"""
    batch = await get_or_404(session, ImportBatch, batch_id, "导入批次不存在")
    if not batch.report_fingerprint:
        return ImportDuplicateReportOut()
    duplicate = await import_identity.find_duplicate_batch(
        session, report_fingerprint=batch.report_fingerprint, exclude_id=batch.id,
    )
    if duplicate is None:
        return ImportDuplicateReportOut()
    report = (
        await session.execute(
            select(Report).where(Report.source_import_batch_id == duplicate.id).limit(1)
        )
    ).scalar_one_or_none()
    return ImportDuplicateReportOut(
        duplicate=True,
        code="duplicate_import_report",
        batch_id=duplicate.id,
        filename=duplicate.filename,
        status=duplicate.status,
        create_time=duplicate.create_time,
        report_id=report.id if report is not None else None,
        report_deleted=report is None,
        message="检测到历史上传过相同报告，是否继续导入？",
    )


@router.get("/{batch_id}")
async def batch_detail(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    batch = (
        await session.execute(
            select(ImportBatch).options(selectinload(ImportBatch.records))
            .where(ImportBatch.id == batch_id)
        )
    ).scalar_one_or_none()
    if batch is None:
        raise HTTPException(404, "导入批次不存在")
    return {
        "batch": ImportBatchOut.model_validate(batch),
        "records": [ImportRecordOut.model_validate(r) for r in batch.records],
    }


@router.put("/records/{record_id}", response_model=ImportRecordOut)
async def update_record(
    record_id: int,
    body: ImportRecordUpdateIn,
    user: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """人工修正解析字段：逐字段留痕（修正前后值 + 修正人），形成可追溯数据链。"""
    record = await get_or_404(session, ImportRecord, record_id, "记录不存在")
    if record.status == "confirmed":
        raise HTTPException(400, "已确认入库的记录不能修改")
    batch = await session.get(ImportBatch, record.batch_id)
    if batch is not None and batch.status == "confirming":
        raise HTTPException(409, "该批次正在确认中，请稍后刷新重试")
    if record.status not in ("parsed", "error"):
        raise HTTPException(400, "仅待确认或解析异常状态的记录支持修改")
    changes: list[tuple[str, str, str]] = []
    for k, v in body.model_dump(exclude_none=True).items():
        changes.append((k, str(getattr(record, k, "") or ""), str(v)))
        setattr(record, k, v)
    # 等级被人工修正后，若与汇总表已一致则同步消除不一致提示
    if "level" in body.model_dump(exclude_none=True):
        rec_level_summary = _map_level_report(record.level_summary_text or "")
        record.level_mismatch = bool(
            record.level_summary_text and rec_level_summary is not None
            and rec_level_summary != record.level
        )
    await import_governance.record_changes(session, record, changes, user)
    if record.title and record.status == "error":
        record.status = "parsed"
        record.parse_error = ""
    await session.commit()
    if batch is not None:
        await session.refresh(batch, attribute_names=["records"])
        import_governance.refresh_batch_counts(batch)
        await session.commit()
    await session.refresh(record)
    return record


@router.get("/records/{record_id}/changes", response_model=list[ImportRecordChangeOut])
async def list_record_changes(
    record_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """单条记录的字段修正流水（可追溯数据链）。"""
    await get_or_404(session, ImportRecord, record_id, "记录不存在")
    return (
        await session.execute(
            select(ImportRecordChange)
            .where(ImportRecordChange.record_id == record_id)
            .order_by(ImportRecordChange.id.desc())
            .limit(200)
        )
    ).scalars().all()


@router.post("/records/{record_id}/merge", response_model=ImportRecordOut)
async def merge_record(
    record_id: int,
    body: ImportRecordMergeIn,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """重复候选处理：合并到已有漏洞（传 vul_id）或保留为独立记录（vul_id=None）。"""
    record = await get_or_404(session, ImportRecord, record_id, "记录不存在")
    if record.status == "confirmed":
        raise HTTPException(400, "已确认入库的记录不能调整合并目标")
    if record.status not in ("parsed", "error"):
        raise HTTPException(400, "仅待确认状态的记录可调整合并目标")
    if body.vul_id is not None:
        target_vul = await session.get(Vul, body.vul_id)
        if target_vul is None:
            raise HTTPException(400, "目标漏洞不存在")
    record.merge_vul_id = body.vul_id
    await session.commit()
    await session.refresh(record)
    return record


@router.get("/{batch_id}/duplicates", response_model=list[ImportDuplicateGroupOut])
async def list_duplicates(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """重复漏洞候选视图：标题 / URL / 等级 / 关联工单 / 相似度并列展示。"""
    batch = await get_or_404(session, ImportBatch, batch_id, "导入批次不存在")
    return await import_governance.find_duplicate_candidates(session, batch)


@router.post("/{batch_id}/retry-failed", response_model=ImportRetryOut)
async def retry_failed(
    batch_id: int,
    request: Request,
    user: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """只重试失败记录（整批解析失败时整批重建）；保留原批次审计链。"""
    batch = await get_or_404(session, ImportBatch, batch_id, "导入批次不存在")
    if batch.status == "confirmed":
        raise HTTPException(400, "已确认入库的批次无需重试")
    result = await import_governance.retry_failed_records(session, batch)
    await session.commit()
    await audit(session, request, "import_confirm", user, {
        "target": f"imports/{batch_id}", "op": "retry_failed",
        "retried": result["retried"], "resolved": result["resolved"],
    })
    return ImportRetryOut(**result)


@router.get("/{batch_id}/result-report")
async def download_result_report(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量确认结果报告（xlsx）：新增 / 更新 / 合并 / 跳过 / 失败及原因。"""
    batch = (
        await session.execute(
            select(ImportBatch).options(selectinload(ImportBatch.records))
            .where(ImportBatch.id == batch_id)
        )
    ).scalar_one_or_none()
    if batch is None:
        raise HTTPException(404, "导入批次不存在")
    wb = import_governance.build_result_report(batch, batch.records)
    name = f"导入结果_{batch.filename.rsplit('.', 1)[0]}.xlsx"
    return xlsx_response(wb, name)


@router.post("/records/{record_id}/discard", response_model=ImportRecordOut)
async def discard_record(
    record_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    record = await get_or_404(session, ImportRecord, record_id, "记录不存在")
    if record.status == "confirmed":
        raise HTTPException(400, "已确认入库的记录不能丢弃")
    record.status = "discarded"
    batch = await session.get(ImportBatch, record.batch_id)
    if batch is not None:
        if batch.status == "confirming":
            raise HTTPException(409, "该批次正在确认中，请稍后刷新重试")
        await session.refresh(batch, attribute_names=["records"])
        # 剩余无 parsed 记录且批次已确认过部分记录或仅剩 discarded 时，保持状态准确
        if batch.status == "failed":
            import_governance.refresh_batch_counts(batch)
    await session.commit()
    return record


@router.post("/{batch_id}/confirm")
async def confirm_batch(
    batch_id: int,
    body: ImportConfirmIn,
    request: Request,
    user: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """确认入库：解析记录经知识库回填后建漏洞并去重合并，报告格式批次自动编排计划/资产/报告。

    幂等（P0-2）：已确认批次或已入库记录的重复提交返回既有结果（created=0），不重复写入；
    并发确认时后到者返回 409。
    """
    batch = await get_or_404(session, ImportBatch, batch_id, "导入批次不存在")
    result = await import_service.confirm_batch_internal(
        session, batch, user,
        body.record_ids, body.asset_id, body.report_id, body.testing_plan_id,
        body.allow_duplicate, body.tester_user_ids,
        app=request.app,
    )
    if not result.replayed:
        await audit(session, request, "import_confirm", user, {
            "target": f"imports/{batch_id}", "created": result.created,
        })
    return {"msg": result.msg, "created": result.created}


@router.get("/{batch_id}/preview")
async def preview_batch(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    """在线预览导入原文件：直接返回原始 DOCX，由前端 File Viewer 渲染。"""
    batch = await get_or_404(session, ImportBatch, batch_id, "导入批次不存在")
    path = import_governance.resolve_import_source_file(batch.file_path)
    if path is None:
        raise HTTPException(404, "导入文件已被清理")
    filename = quote(batch.filename or path.name)
    return FileResponse(
        path,
        media_type=DOCX_MIME,
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"},
    )


@router.delete("/{batch_id}")
async def delete_batch(
    batch_id: int,
    _: User = Depends(require_perm("import:manage")),
    session: AsyncSession = Depends(get_session),
):
    batch = await session.get(ImportBatch, batch_id)
    if batch is not None and batch.status in ("parsing", "confirming"):
        raise HTTPException(409, "批次正在处理中，请等待完成后再删除")
    await delete_by_id_if_exists(session, ImportBatch, batch_id)
    await session.commit()
    if batch is not None:
        import_governance.cleanup_batch_source_file(batch.file_path)
    return {"msg": "删除成功"}
