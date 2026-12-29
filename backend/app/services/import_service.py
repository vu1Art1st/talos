"""Word 导入确认入库：解析校验、报告批次编排、知识库回填、去重合并与收尾。

路由层（api/v1/imports.py::confirm_batch / batch_confirm）只做参数编排、消息汇总与审计，
本模块按「解析校验 → 报告编排 → 知识库回填 → 去重合并/建漏洞 → 收尾」承接全部业务逻辑。
单批次事务由本模块统一 commit（confirm_batch_internal），批量场景按批次独立提交/回滚。
"""
import asyncio
import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime as _dt, time as _dt_time
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.timeutil import mandays_between, now
from app.models import (
    Asset,
    ExportJob,
    ImportBatch,
    ImportRecord,
    KnowledgeEntry,
    Report,
    ReportSection,
    TestingPlan,
    User,
    Vul,
    VulLog,
)
from app.services import (
    import_identity,
    plan_service,
    report_meta,
    sla_service,
    stats_cache,
    template_service,
    vul_service,
)
from app.services.report_builder import build_report_docx
from app.services.report_html import vuln_section_html


async def load_parsed_records(
    session: AsyncSession, batch_id: int, record_ids: list[int] | None
) -> list[ImportRecord]:
    """加载本次待入库的解析成功记录，无可入库记录直接 400。

    record_ids 为 None 时取该批次全部解析成功记录（批量确认场景）。
    """
    stmt = select(ImportRecord).where(
        ImportRecord.batch_id == batch_id,
        ImportRecord.status == "parsed",
    ).order_by(ImportRecord.seq, ImportRecord.id)  # 按文档序号处理，保证章节/漏洞顺序与原报告一致（PG 无默认顺序）
    if record_ids:
        stmt = stmt.where(ImportRecord.id.in_(record_ids))
    records = (await session.execute(stmt)).scalars().all()
    if not records:
        raise HTTPException(400, "没有可入库的记录（仅解析成功且未入库的记录可确认）")
    return list(records)


# 批次确认入库的抢占状态（parsed → confirming → confirmed/parsed 回退）
CONFIRM_BUSY_MSG = "该批次正在确认中，请稍后刷新重试"


async def claim_batch_for_confirm(session: AsyncSession, batch: ImportBatch) -> str:
    """用**条件状态迁移**抢占批次（P0-2），返回 `claimed` / `already_confirmed` / `busy` / `invalid`。

    `UPDATE import_batches SET status='confirming' WHERE id=:id AND status='parsed'` 是
    「比较并交换」：并发确认时，后到者的 UPDATE 会阻塞在行锁上，前一个事务提交后重新判定
    条件不再成立（rowcount=0），于是这里看到 `confirmed`（重复调用，幂等返回）或
    `confirming`（仍在进行中，409）。仅靠「先查状态再写」无法互斥，会出现重复章节/漏洞/轮次。
    抢占不单独提交：中途失败由调用方 rollback，批次自动回到 `parsed` 可重试。
    """
    result = await session.execute(
        update(ImportBatch)
        .where(ImportBatch.id == batch.id, ImportBatch.status == "parsed")
        .values(status="confirming")
    )
    if result.rowcount == 1:
        return "claimed"
    await session.refresh(batch)
    if batch.status == "confirmed":
        return "already_confirmed"
    if batch.status == "confirming":
        return "busy"
    return "invalid"


@dataclass
class TesterPreviewCandidate:
    user: User
    batch_ids: list[int]


@dataclass
class TesterPreviewGroup:
    plan: TestingPlan | None
    system_name: str
    batch_ids: list[int]
    existing_testers: list[User]
    candidates: list[TesterPreviewCandidate]
    unmatched_names: list[str]


def _clean_tester_names(testers: list[str] | None) -> list[str]:
    names: list[str] = []
    for raw in testers or []:
        name = str(raw).strip()
        if name and name not in names:
            names.append(name)
    return names


async def match_document_testers(
    session: AsyncSession, testers: list[str] | None,
) -> tuple[list[User], list[str]]:
    """将文档参测人员姓名匹配为系统账号，返回 (匹配账号, 未匹配姓名)。"""
    names = _clean_tester_names(testers)
    if not names:
        return [], []
    users = (
        await session.execute(
            select(User).where(or_(User.realname.in_(names), User.username.in_(names)))
        )
    ).scalars().all()
    if not users:
        return [], names
    by_realname: dict[str, list[User]] = {}
    by_username: dict[str, list[User]] = {}
    for user in users:
        if user.realname:
            by_realname.setdefault(user.realname, []).append(user)
        if user.username:
            by_username.setdefault(user.username, []).append(user)
    matched: list[User] = []
    unmatched: list[str] = []
    seen: set[int] = set()
    for name in names:
        hits = [*by_realname.get(name, []), *by_username.get(name, [])]
        if not hits:
            unmatched.append(name)
            continue
        for user in hits:
            if user.id not in seen:
                seen.add(user.id)
                matched.append(user)
    return matched, unmatched


async def _find_plan_by_system_name(
    session: AsyncSession, system_name: str,
) -> TestingPlan | None:
    if not system_name:
        return None
    return (
        await session.execute(
            select(TestingPlan).where(TestingPlan.system_name == system_name)
        )
    ).scalars().first()


async def preview_plan_testers(
    session: AsyncSession,
    batches: list[ImportBatch],
    *,
    explicit_plan: TestingPlan | None = None,
) -> list[TesterPreviewGroup]:
    """只读预览各目标工单的现有认领者与文档候选认领者，不创建工单或写入数据。"""
    grouped: dict[tuple[str, int | str], dict] = {}
    for batch in batches:
        meta = batch.meta_json or {}
        system_name = (meta.get("system_name") or "").strip()
        plan = explicit_plan
        if plan is None:
            plan = await _find_plan_by_system_name(session, system_name)
            if plan is None and not system_name:
                continue
        key = ("plan", plan.id) if plan is not None else ("new", system_name)
        entry = grouped.get(key)
        if entry is None:
            existing = list(plan.testers) if plan is not None else []
            entry = {
                "plan": plan,
                "system_name": plan.system_name if plan is not None else system_name,
                "batch_ids": [],
                "existing_testers": existing,
                "candidates": {},
                "unmatched_names": [],
            }
            grouped[key] = entry
        entry["batch_ids"].append(batch.id)
        matched, unmatched = await match_document_testers(session, meta.get("testers") or [])
        existing_ids = {user.id for user in entry["existing_testers"]}
        for user in matched:
            if user.id in existing_ids:
                continue
            candidate = entry["candidates"].get(user.id)
            if candidate is None:
                candidate = TesterPreviewCandidate(user=user, batch_ids=[])
                entry["candidates"][user.id] = candidate
            if batch.id not in candidate.batch_ids:
                candidate.batch_ids.append(batch.id)
        for name in unmatched:
            if name not in entry["unmatched_names"]:
                entry["unmatched_names"].append(name)
    return [
        TesterPreviewGroup(
            plan=entry["plan"],
            system_name=entry["system_name"],
            batch_ids=entry["batch_ids"],
            existing_testers=entry["existing_testers"],
            candidates=list(entry["candidates"].values()),
            unmatched_names=entry["unmatched_names"],
        )
        for entry in grouped.values()
    ]


async def apply_selected_plan_testers(
    session: AsyncSession,
    plan: TestingPlan,
    tester_names: list[str] | None,
    selected_user_ids: list[int] | None,
) -> list[User]:
    """只追加用户在预览中勾选且属于本批文档候选的系统账号。"""
    selected_ids: list[int] = []
    for raw_id in selected_user_ids or []:
        user_id = int(raw_id)
        if user_id not in selected_ids:
            selected_ids.append(user_id)
    if not selected_ids:
        return []
    matched, _unmatched = await match_document_testers(session, tester_names)
    by_id = {user.id: user for user in matched}
    if any(user_id not in by_id for user_id in selected_ids):
        raise HTTPException(400, "所选工单认领者不在本次导入候选范围内")
    return await plan_service.add_plan_testers(
        session, plan, [by_id[user_id] for user_id in selected_ids],
    )


async def resolve_report_plan(
    session: AsyncSession, batch: ImportBatch, user: User,
    plan: TestingPlan | None, is_retest: bool,
) -> tuple[TestingPlan | None, object | None]:
    """报告格式批次的计划编排：未显式指定计划时按系统名自动匹配/创建，
    再按「初测 / 复测」置计划状态并维护复测轮次。

    复测批次统一先进入「复测中」并开启新一轮；本批漏洞入库后再由
    `vul_service.sync_plan_retest_state` 按**工单全部关联漏洞**是否闭环决定是否进入
    「复测完成」——单份报告全部修复不再直接判定整单完成（工单含其他未闭环漏洞时保持复测中）。

    返回 (计划, 本轮复测轮次)；无系统名且未指定计划时返回 (None, None)，
    此时后续的资产补建与自动报告均不执行（与既有行为一致）。
    """
    batch_meta = batch.meta_json or {}
    system_name = (batch_meta.get("system_name") or "").strip()
    if plan is None:
        # 未显式指定计划：按系统名自动匹配，不存在则创建
        if system_name:
            plan = await _find_plan_by_system_name(session, system_name)
            if plan is None:
                plan = TestingPlan(
                    system_name=system_name,
                    test_type="渗透测试",
                    origin="import_auto",
                    source_import_batch_id=batch.id,
                    creator_id=user.id,
                )
                session.add(plan)
    if plan is None:
        return None, None

    await session.flush()  # 确保 plan.id 可用于复测轮次与报告关联
    # 新建计划需显式加载关系，供后续复测编排与用户确认后的认领者追加读取
    await session.refresh(plan, attribute_names=["retest_rounds", "testers"])
    report_date = batch_meta.get("report_date") or ""
    round_row = None
    if is_retest:
        # 每份复测报告代表一轮复测：导入代表线下批次交付，先收口旧未闭环轮再开启新批次。
        existing_open = [r for r in plan.retest_rounds if r.done_time is None]
        for r in existing_open:
            r.done_time = now()
        round_row = plan_service.start_retest_round(session, plan, "报告导入复测", user.id, force=True)
        plan.status = 50  # 复测中：入库后按本批目标集合判定闭环
    else:
        plan.status = 30  # 初测完成（等待业务系统提交复测）
        plan.first_test_done_time = report_date or plan.first_test_done_time
    return plan, round_row


def _split_urls(raw: str) -> list[str]:
    """拆分被测系统URL字段：按换行 / 分号 / 逗号 / 空白分隔为多条 URL。"""
    parts = re.split(r"[\n\r;；,，\s]+", raw or "")
    return [p.strip() for p in parts if p.strip()]


def _is_internal_url(url: str) -> bool:
    """内网判定：主机为内网 / 回环 / 链路本地地址；域名（无法解析为 IP）视为公网。"""
    host = urlparse(url if "://" in url else f"http://{url}").hostname
    if not host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


async def resolve_report_asset(
    session: AsyncSession, batch: ImportBatch, plan: TestingPlan, asset: Asset | None,
) -> Asset | None:
    """报告格式批次的资产编排：按系统名匹配/自动创建（补被测 URL/IP），
    无系统名但计划已关联资产时默认入库到首个关联资产；
    所有路径都会把被测系统 URL 去重合并进资产 internal_urls；最后把资产关联到计划。"""
    batch_meta = batch.meta_json or {}
    system_name = (batch_meta.get("system_name") or "").strip()
    if asset is None:
        if system_name:
            asset = (
                await session.execute(select(Asset).where(Asset.name == system_name))
            ).scalars().first()
            target_ip = (batch_meta.get("target_ip") or "").strip()
            if asset is None:
                remark = "导入报告自动创建"
                if target_ip:
                    remark += f"；被测IP：{target_ip}"
                asset = Asset(name=system_name, remark=remark)
                session.add(asset)
            await session.flush()
        elif plan.asset_ids:
            # 无系统名但计划已关联资产时，默认入库到首个关联资产
            asset = await session.get(Asset, plan.asset_ids[0])
    # 被测系统 URL 自动更新到资产（拆分多条、按公网/内网分类去重）；显式指定资产时同样生效。
    # 公网域名/公网IP → public_urls（tag=10 互联网）；内网 IP → internal_urls
    if asset is not None:
        for u in _split_urls(batch_meta.get("target_url") or ""):
            if _is_internal_url(u):
                urls = list(asset.internal_urls or [])
                if u not in urls:
                    urls.append(u)
                    asset.internal_urls = urls
            else:
                publics = list(asset.public_urls or [])
                seen = {p.get("url") for p in publics if isinstance(p, dict)}
                if u not in seen:
                    publics.append({"url": u, "tag": 10})  # URL_TAG 10=互联网
                    asset.public_urls = publics
        # 本次入库的资产自动关联到计划，保持「资产关联前置至计划」的一致性
        plan_asset_ids = list(plan.asset_ids or [])
        if asset.id not in plan_asset_ids:
            plan_asset_ids.append(asset.id)
            plan.asset_ids = plan_asset_ids
    return asset


async def ensure_report_and_bind_round(
    session: AsyncSession, batch: ImportBatch, plan: TestingPlan, user: User,
    report: Report | None, round_row,
) -> tuple[Report | None, bool]:
    """报告格式批次的报告编排：未显式指定报告时自动创建报告（使导入报告显示在
    报告中心并支持复测信息编辑），并把本轮复测轮次关联到报告——删除报告时据此回退轮次，
    保持复测轮数与报告一致。返回 (报告, 是否自动创建)。"""
    batch_meta = batch.meta_json or {}
    auto_created = False
    if report is None:
        # 参测人员优先取 docx「时间与人员」表（meta.testers），无则回退工单测试人员姓名；
        # 与前端报告编辑多选逻辑「、」拼接一致
        meta_testers = [t for t in (batch_meta.get("testers") or []) if (t or "").strip()]
        author = "、".join(meta_testers) if meta_testers else (
            "、".join(t.realname or t.username for t in plan.testers) if plan.testers else ""
        )
        # 报告时间取报告标题日期（report_date），小时固定 14:00；无有效日期时由 DB default 落当前时间
        create_time = None
        report_date = (batch_meta.get("report_date") or "").strip()
        if report_date:
            try:
                create_time = _dt.combine(_dt.strptime(report_date, "%Y-%m-%d").date(), _dt_time(14, 0))
            except ValueError:
                create_time = None
        test_start = (batch_meta.get("test_start") or "").strip()
        test_end = (batch_meta.get("test_end") or "").strip()
        report_kwargs = {"create_time": create_time} if create_time is not None else {}
        report = Report(
            title=batch.filename.rsplit(".", 1)[0],
            project_name=(batch_meta.get("system_name") or "").strip() or plan.system_name,
            target_ip=(batch_meta.get("target_ip") or ""),
            test_account=(batch_meta.get("test_account") or "").strip(),
            testing_plan_id=plan.id,
            author=author,
            auto_testers=False,
            test_start=test_start,
            test_end=test_end,
            actual_mandays=mandays_between(test_start, test_end),
            creator_id=user.id,
            source_import_batch_id=batch.id,
            **report_kwargs,
        )
        session.add(report)
        await session.flush()
        await session.refresh(report, attribute_names=["sections"])
        auto_created = True
    if round_row is not None:
        round_row.report_id = report.id
    return report, auto_created


async def load_knowledge_map(session: AsyncSession, records: list[ImportRecord]) -> dict[int, KnowledgeEntry]:
    """知识库回填映射：按漏洞类型取等级最高、id 最小的一条（与 /knowledge/by-type 语义一致）。"""
    kb_types = {rec.vul_type for rec in records}
    kb_map: dict[int, KnowledgeEntry] = {}
    for e in (
        await session.execute(
            select(KnowledgeEntry)
            .where(KnowledgeEntry.vul_type.in_(kb_types))
            .order_by(KnowledgeEntry.severity_level.desc(), KnowledgeEntry.id.desc())
        )
    ).scalars().all():
        kb_map[e.vul_type] = e  # 降序遍历，最后覆盖的即为等级最高、id 最小的一条
    return kb_map


def apply_knowledge_backfill(rec: ImportRecord, kb: KnowledgeEntry | None) -> tuple[str, str]:
    """解析内容为空的描述/修复建议自动套用对应漏洞类型模板（含危害说明拼接）。"""
    description_html = rec.description_html
    solution_html = rec.solution_html
    if kb is not None:
        if not (description_html or "").strip() and kb.description_html:
            description_html = kb.description_html
            if kb.harm_html:
                description_html += f"<p><strong>危害说明：</strong></p>{kb.harm_html}"
        if not (solution_html or "").strip() and kb.solution_html:
            solution_html = kb.solution_html
    return description_html, solution_html


async def find_existing_report_vul(
    session: AsyncSession, plan: TestingPlan, doc_kind: str, title: str,
) -> Vul | None:
    """报告格式批次去重：同工单 + 同漏洞标题视为同一漏洞，返回既有记录（无则新建）。"""
    if doc_kind != "report":
        return None
    return (
        await session.execute(
            select(Vul)
            .where(Vul.testing_plan_id == plan.id, Vul.title == title)
            .order_by(Vul.id.desc()).limit(1)
        )
    ).scalar_one_or_none()


def update_vul_from_retest(
    vul: Vul, rec: ImportRecord,
    description_html: str, solution_html: str, is_retest: bool,
) -> Vul:
    """复测报告更新既有漏洞：仅覆盖本轮报告携带的信息，保留初测提交时间等不变。"""
    vul.level = rec.level
    vul.vul_type = rec.vul_type
    if rec.affected_url:
        vul.affected_url = rec.affected_url
    if description_html:
        vul.description_html = description_html
    if rec.reproduce_html:
        vul.reproduce_html = rec.reproduce_html
    if solution_html:
        vul.solution_html = solution_html
    if is_retest:
        vul.is_retest = True
        if rec.fixed:
            vul.status = 60
            vul.fix_time = now()
        else:
            vul.status = 50
    return vul


def create_vul_from_record(
    rec: ImportRecord, batch: ImportBatch, plan: TestingPlan | None, asset: Asset | None,
    user: User, description_html: str, solution_html: str, is_retest: bool,
    submit_time: _dt | None = None,
) -> Vul:
    """由解析记录新建漏洞：来源固定为「渗透测试工单」（source=0 展示层派生），
    关联计划/资产并按报告口径设置复测标记与状态。
    submit_time：报告格式导入时传报告时间（标题日期 14:00），
    使渗透工单按月漏洞统计与安全态势按报告月份归口，而非导入当天。"""
    batch_meta = batch.meta_json or {}
    vul = Vul(
        title=rec.title,
        vul_type=rec.vul_type,
        level=rec.level,
        affected_url=rec.affected_url,
        description_html=description_html,
        reproduce_html=rec.reproduce_html,
        solution_html=solution_html,
        source=0,  # 来源未选择（Word导入不再单列，关联工单时展示为「渗透测试工单」）
        submitter_id=user.id,
    )
    if submit_time is not None:
        vul.submit_time = submit_time
    # 显式指定或报告格式自动匹配的测试计划：任何文档格式均关联漏洞
    if plan is not None:
        vul.testing_plan_id = plan.id
    if batch.doc_kind == "report":
        vul.is_retest = bool(batch_meta.get("is_retest"))
        vul.retest_html = rec.retest_html
        if rec.fixed:
            vul.status = 60  # 报告中标记已修复
            vul.fix_time = now()
        elif is_retest:
            vul.status = 50  # 复测未修复：修复中 + is_retest，展示层为「复测未修复/复测未通过」
    if asset is not None:
        vul.assets = [asset]
    return vul


async def confirm_one_record(
    session: AsyncSession, batch: ImportBatch, rec: ImportRecord,
    plan: TestingPlan | None, asset: Asset | None, report: Report | None,
    user: User, kb_map: dict[int, KnowledgeEntry], is_retest: bool, created: int,
) -> tuple[Vul, bool, str]:
    """确认单条解析记录：知识库回填 → 去重合并 / 合并到指定漏洞 / 新建 → 写日志 → 关联章节。

    返回 (漏洞, 是否新建, 入库结果)；created 为已处理的记录条数，用于报告章节排序。
    入库结果（写入 `rec.outcome`，供结果报告使用）：created / updated / merged。

    P1-5：`rec.merge_vul_id` 非空表示用户在重复候选视图中显式选择「合并到已有漏洞」，
    此时不再按标题去重，直接更新该漏洞；目标漏洞已被删除时降级为常规去重/新建并记录原因。
    """
    description_html, solution_html = apply_knowledge_backfill(rec, kb_map.get(rec.vul_type))
    merged_target = None
    if rec.merge_vul_id:
        merged_target = await session.get(Vul, rec.merge_vul_id)
        if merged_target is None:
            rec.outcome_reason = "原合并目标漏洞已删除，已按常规去重规则处理"
    existing = merged_target or (
        await find_existing_report_vul(session, plan, batch.doc_kind, rec.title)
        if plan is not None else None
    )
    if existing is not None:
        vul = update_vul_from_retest(existing, rec, description_html, solution_html, is_retest)
        is_new = False
        outcome = "merged" if merged_target is not None else "updated"
    else:
        # 报告格式导入：漏洞提交时间取报告时间（标题日期 14:00），保证按月统计口径一致
        submit_time = report.create_time if report is not None else None
        vul = create_vul_from_record(
            rec, batch, plan, asset, user, description_html, solution_html, is_retest,
            submit_time=submit_time,
        )
        session.add(vul)
        await session.flush()
        is_new = True
        outcome = "created"
    log_content = f"来源批次 #{batch.id}（{batch.filename}）"
    if outcome == "merged":
        log_content += f"；按人工选择合并到已有漏洞 #{vul.id}"
    if rec.level_mismatch:
        # 汇总表与详情等级不一致时以详情为准，写入日志便于追溯误判修复过程
        log_content += (
            f"；风险问题详情等级「{rec.level_detail_text}」与汇总表「{rec.level_summary_text}」"
            f"不一致，已采用详情等级"
        )
    action = {
        "created": "Word导入创建",
        "merged": "Word导入合并",
        "updated": "Word导入复测更新",
    }[outcome]
    session.add(VulLog(
        vul_id=vul.id, user_id=user.id, username=user.username,
        action=action, content=log_content,
    ))
    rec.status = "confirmed"
    rec.vul_id = vul.id
    rec.outcome = outcome
    # 关联到指定报告：自动追加为漏洞章节
    if report is not None:
        session.add(ReportSection(
            report_id=report.id,
            order=len(report.sections) + created,
            title=vul.title,
            content_html=vuln_section_html(vul),
            vul_id=vul.id,
        ))
    return vul, is_new, outcome


async def finalize_confirm(
    session: AsyncSession, batch: ImportBatch, plan: TestingPlan | None,
    report: Report | None, report_auto_created: bool,
    new_vul_ids: list[int], user: User,
) -> None:
    """入库收尾：既有报告追加章节后自增编辑锁并把新漏洞推入修复中，
    重算计划统计，全部记录处理完则批次置为已确认。"""
    if report is not None and not report_auto_created:
        report.revision += 1  # 追加章节属编辑操作，仅自增编辑锁；导出版本号只在导出成功时 +1
        # 与报告编辑关联漏洞的行为一致：自动进入修复中
        await vul_service.auto_transition(
            session, new_vul_ids, 50, user, f"关联报告《{report.title}》，自动进入修复中",
        )
    if plan is not None:
        await plan_service.refresh_stats(session, plan.id)
    remaining = (
        await session.execute(
            select(func.count(ImportRecord.id)).where(
                ImportRecord.batch_id == batch.id,
                ImportRecord.status.in_(["parsed", "error"]),
            )
        )
    ).scalar_one()
    if remaining == 0:
        batch.status = "confirmed"


async def auto_export_report(
    session: AsyncSession, report: Report, plan: TestingPlan | None,
    user: User, auto_time: _dt | None, dedup_key: str | None = None,
) -> None:
    """导入报告确认入库后自动生成 docx 文件并记录导出任务（可下载）。

    meta 与后台导出任务共用 `services.report_meta` 的同一实现（版本变更记录 / 参测人员 /
    测试账号等），本函数只负责注入导入路径特有的 `report_time`（报告标题日期固定 14:00）；
    文件同步生成，不依赖 arq 队列（开发免队列也生效）。
    导入新报告无实际改动，导出成功不会改变报告指纹以外的内容，仅导出版本号 +1。

    `dedup_key` 为幂等键（P0-2）：同一批次重复走到这里时直接返回，不生成第二份文件与
    第二条导出记录（`export_jobs.dedup_key` 唯一索引是最终兜底）。
    """
    if dedup_key:
        existing = (
            await session.execute(
                select(ExportJob.id).where(ExportJob.dedup_key == dedup_key).limit(1)
            )
        ).first()
        if existing is not None:
            return
    # meta / 版本记录 / 章节 / 漏洞与资产构建统一由 services.report_meta 提供，
    # 与后台导出任务（workers/main.export_report_task）共用同一实现，禁止在此重复实现。
    meta = await report_meta.build_export_meta(
        session,
        report,
        plan=plan,
        generator=(user.realname or user.username or "") if user is not None else None,
        # 报告时间（导入报告=标题日期 14:00）：封面日期与版本变更记录均以它为基准，而非当前时间
        report_time=report.create_time,
    )
    plan_urls = report_meta.collect_plan_urls(plan)

    # 漏洞章节在新报告上为临时对象，flush 后重查确保导出内容完整
    await session.flush()
    await session.refresh(report, attribute_names=["sections"])
    sections, vulns, assets, _snap_is_retest = await report_meta.collect_snapshot_vulns_for_export(session, report)

    export_dir = settings.storage_sub("exports")
    stamp = now().strftime("%Y%m%d%H%M%S")
    docx_path = str(export_dir / f"report_{report.id}_{stamp}.docx")
    # P1-4：自动导出同样按报告类型选择启用模板（与手动导出同一口径），无模板时回退包内默认
    report_type = "retest" if plan_service.is_retest_report_title(report.title) else "penetration"
    tpl = await template_service.pick_template(session, report_type)
    template_path = template_service.template_file(tpl)
    await asyncio.to_thread(
        build_report_docx, meta, vulns, sections, docx_path, assets, plan_urls, template_path,
    )

    # 导出版本号 +1；flush+refresh 后以最终状态写指纹，供下次导出去重判断
    report.version += 1
    await session.flush()
    await session.refresh(report)
    job = ExportJob(
        report_id=report.id,
        title=report.title,
        fmt="docx",
        status="done",
        file_path=docx_path,
        creator_id=user.id,
        report_snapshot=report.fingerprint(),
        dedup_key=dedup_key,
        template_id=tpl.id if tpl else None,
        template_version=tpl.version if tpl else 0,
        template_name=tpl.name if tpl else "",
    )
    if auto_time is not None:
        job.create_time = auto_time
        job.finish_time = auto_time
    session.add(job)


@dataclass
class ConfirmResult:
    """单批次确认入库的结果（单批 / 批量端点共用）。

    - created: 本次入库的漏洞记录条数
    - report_id: 报告格式批次生成/关联的报告（未产生报告时为 None）
    - msg: 面向用户的摘要（含计划 / 报告关联信息）
    """

    batch_id: int
    created: int
    report_id: int | None
    msg: str
    replayed: bool = False  # 是否为幂等重放（重复提交已确认批次），调用方据此跳过审计


async def confirm_batch_internal(
    session: AsyncSession,
    batch: ImportBatch,
    user: User,
    record_ids: list[int] | None,
    asset_id: int | None,
    report_id: int | None,
    testing_plan_id: int | None,
    allow_duplicate: bool = False,
    tester_user_ids: list[int] | None = None,
) -> ConfirmResult:
    """单批次确认入库（单批 / 批量端点共用，逻辑与原 confirm_batch 完全一致）。

    承担：抢占批次（条件状态迁移）→ 记录校验 → 报告格式批次编排计划/资产/报告 →
    知识库回填与去重合并 → 收尾 → 自动导出报告 → 刷新工单人天 → 单批次 commit。
    审计由调用方在返回后记录（audit 独立提交，不影响业务事务）。
    校验失败抛 HTTPException；调用方（批量端点）负责捕获并按批次回滚隔离。
    **幂等（P0-2）**：已确认批次重复调用返回既有结果（created=0、replayed=True），
    不重复写入章节/漏洞/复测轮次；并发确认时后到者得到 409。
    """
    if batch.status == "confirmed":
        return ConfirmResult(
            batch_id=batch.id, created=0, report_id=None, replayed=True,
            msg="该批次已确认入库（重复提交已忽略，未产生重复数据）",
        )
    if (
        batch.status == "parsed"
        and batch.report_fingerprint
        and not batch.duplicate_acknowledged
        and not allow_duplicate
    ):
        duplicate = await import_identity.find_duplicate_batch(
            session,
            report_fingerprint=batch.report_fingerprint,
            exclude_id=batch.id,
        )
        if duplicate is not None:
            raise HTTPException(409, {
                "code": "duplicate_import_report",
                "message": "检测到历史上传过相同报告，请确认是否继续导入",
                "batch_id": duplicate.id,
                "filename": duplicate.filename,
                "create_time": duplicate.create_time.isoformat() if duplicate.create_time else "",
            })

    claim = await claim_batch_for_confirm(session, batch)
    if claim == "already_confirmed":
        return ConfirmResult(
            batch_id=batch.id, created=0, report_id=None, replayed=True,
            msg="该批次已确认入库（重复提交已忽略，未产生重复数据）",
        )
    if claim == "busy":
        raise HTTPException(409, CONFIRM_BUSY_MSG)
    if claim == "invalid":
        raise HTTPException(400, f"批次当前状态「{batch.status}」不允许确认入库")
    try:
        records = await load_parsed_records(session, batch.id, record_ids)
    except HTTPException:
        # 指定记录已全部入库（部分确认后的重复提交）：释放抢占并幂等返回
        await session.rollback()
        if record_ids:
            return ConfirmResult(
                batch_id=batch.id, created=0, report_id=None, replayed=True,
                msg="所选记录均已入库（重复提交已忽略，未产生重复数据）",
            )
        raise

    asset = None
    if asset_id is not None:
        asset = await session.get(Asset, asset_id)
        if asset is None:
            raise HTTPException(400, "指定的资产不存在")

    report = None
    if report_id is not None:
        report = await session.get(Report, report_id)
        if report is None:
            raise HTTPException(400, "指定的报告不存在")

    # 显式关联的测试计划（任何文档格式均可指定）
    plan = None
    if testing_plan_id is not None:
        plan = await session.get(TestingPlan, testing_plan_id)
        if plan is None:
            raise HTTPException(400, "指定的渗透测试工单不存在")

    batch_meta = batch.meta_json or {}
    is_retest = batch.doc_kind == "report" and bool(batch_meta.get("is_retest"))

    # 报告格式批次：确认入库时自动创建/关联测试计划、资产与报告
    report_auto_created = False
    round_row = None  # 本轮复测轮次（仅复测批次产生），入库收尾时补写源报告
    if batch.doc_kind == "report":
        plan, round_row = await resolve_report_plan(
            session, batch, user, plan, is_retest,
        )
        if plan is None and tester_user_ids:
            raise HTTPException(400, "未解析到可关联工单，无法追加工单认领者")
        if plan is not None:
            await apply_selected_plan_testers(
                session, plan, batch_meta.get("testers") or [], tester_user_ids,
            )
        if plan is not None:
            asset = await resolve_report_asset(session, batch, plan, asset)
            report, report_auto_created = await ensure_report_and_bind_round(
                session, batch, plan, user, report, round_row,
            )
    elif tester_user_ids:
        raise HTTPException(400, "仅报告格式批次支持追加工单认领者")

    kb_map = await load_knowledge_map(session, records)
    rec_ret_html_map: dict[int, str] = {}
    created = 0
    new_vul_ids: list[int] = []
    new_vuln_objs: list[Vul] = []
    for rec in records:
        vul, is_new, _outcome = await confirm_one_record(
            session, batch, rec, plan, asset, report, user, kb_map, is_retest, created,
        )
        if is_new:
            new_vul_ids.append(vul.id)
            new_vuln_objs.append(vul)
        if rec.retest_html:
            rec_ret_html_map[vul.id] = rec.retest_html
        created += 1
    # P1-1 SLA：新入库漏洞按当前策略计算修复截止时间（与站内录入同一实现）
    if new_vuln_objs:
        sla_config = await sla_service.get_config(session)
        policies = await sla_service.load_policies(session)
        for vul in new_vuln_objs:
            sla_service.apply_to_vul(vul, sla_config, policies)

    # 报告导入复测没有「发起复测」入口可携带源报告，本批章节已入库后按同一规则推断并补写
    # （轮次 src_report_id 是报告维度复测三态的唯一权威判据；推断不出时留空，读取侧另有覆盖代偿）
    imported_vul_ids = list(dict.fromkeys([r.vul_id for r in records if r.vul_id]))
    if is_retest and round_row is not None and report is not None:
        from app.models import VulRetestRecord
        from app.services import retest_batch_service

        await session.flush()
        round_row.src_report_id = await plan_service.infer_src_report_id(
            session, plan.id, report.id,
        )
        round_row.target_vul_ids = imported_vul_ids
        imported_vuls = list((
            await session.execute(select(Vul).where(Vul.id.in_(imported_vul_ids)))
        ).scalars().all()) if imported_vul_ids else []
        for iv in imported_vuls:
            conclusion = "fixed" if iv.status == 60 else "unfixed"
            content = rec_ret_html_map.get(iv.id) or (
                "<p>复测报告确认" + ("已修复" if conclusion == "fixed" else "未修复") + "</p>"
            )
            session.add(VulRetestRecord(
                vul_id=iv.id, round_id=round_row.id, conclusion=conclusion,
                title="复测报告导入", content_html=content,
                creator_id=user.id, username=user.username,
            ))
        await session.flush()
        for iv in imported_vuls:
            await retest_batch_service._sync_vul_retest_html(session, iv)
        await retest_batch_service.reconcile_active_round(session, plan.id)

    await finalize_confirm(
        session, batch, plan, report, report_auto_created, new_vul_ids, user,
    )
    # 部分确认（仍有 parsed/error 记录）时释放抢占：批次回到 parsed，可继续确认剩余记录
    if batch.status == "confirming":
        batch.status = "parsed"
    # 工单级复测状态重算：本批漏洞已入库，按工单**全部关联漏洞**是否闭环判定
    # 「复测完成 / 复测中」（复测批次沿用报告日期写复测完成时间）
    if plan is not None:
        await vul_service.sync_plan_retest_state(
            session, plan_ids=[plan.id],
            done_date=(batch_meta.get("report_date") or "").strip() or None,
        )
    # 导入自动生成的报告：同步生成 docx 文件并记录导出任务（可下载），
    # 时间取报告标题日期固定 14:00（无 report_date 则留 DB default 当前时间）。
    if report_auto_created and report is not None:
        auto_time = None
        report_date = (batch_meta.get("report_date") or "").strip()
        if report_date:
            try:
                auto_time = _dt.combine(_dt.strptime(report_date, "%Y-%m-%d").date(), _dt_time(14, 0))
            except ValueError:
                auto_time = None
        await auto_export_report(session, report, plan, user, auto_time, dedup_key=f"auto:{batch.id}")
    # 报告实际人天已按测试周期计算，同步刷新关联工单的实际人天（仅纳入初测报告）
    if plan is not None and not is_retest:
        await plan_service.refresh_mandays(session, plan.id)
    await session.commit()
    # 看板/统计缓存失效（P1-7）：导入确认会显著改变漏洞分布
    stats_cache.invalidate()
    msg = f"成功处理 {created} 条漏洞记录"
    if plan is not None:
        msg += f"，已关联测试计划「{plan.system_name}」"
    if report_auto_created and report is not None:
        msg += f"，已生成报告「{report.title}」"
    return ConfirmResult(
        batch_id=batch.id,
        created=created,
        report_id=report.id if report is not None else None,
        msg=msg,
    )