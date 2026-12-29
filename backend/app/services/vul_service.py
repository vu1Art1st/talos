"""漏洞生命周期状态机（简化版：未修复 → 修复中 → 复测中 → 已修复/已忽略/暂不处理）。"""
import html as html_mod

from app.core.timeutil import now

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import (
    BATCH_ONLY_TARGETS,
    PLAN_TRANSITIONS,
    STATUS_TIMESTAMP,
    VUL_STATUS,
    VUL_TRANSITIONS,
    PlanStatus,
    VulStatus,
)
from app.models import TestingPlan, User, Vul, VulLog, VulRetestRecord


def can_transition(current: int, target: int) -> bool:
    if target in BATCH_ONLY_TARGETS:
        return False
    return target in VUL_TRANSITIONS.get(current, set())


def can_plan_transition(current: int, target: int) -> bool:
    """测试计划状态流转校验。"""
    return target in PLAN_TRANSITIONS.get(current, set())


async def ensure_plan_retest_entry(
    session: AsyncSession,
    vul: Vul,
    target: int,
    *,
    allow_retest_restart: bool = False,
) -> None:
    """工单「复测未通过」后，只允许报告级发起复测开启新一轮。"""
    if (
        allow_retest_restart
        or target != VulStatus.RETESTING
        or vul.testing_plan_id is None
    ):
        return
    plan = await session.get(TestingPlan, vul.testing_plan_id)
    if plan is not None and plan.status == PlanStatus.RETEST_FAILED:
        raise HTTPException(400, "工单本轮复测未通过，请先点击「发起复测」开启新一轮")


async def load_vulns_or_400(session: AsyncSession, vul_ids: list[int]) -> list[Vul]:
    """按 ID 列表加载漏洞，任一不存在即 400（测试计划/春耕行动关联漏洞共用）。"""
    if not vul_ids:
        return []
    vulns = (await session.execute(select(Vul).where(Vul.id.in_(vul_ids)))).scalars().all()
    if len(vulns) != len(set(vul_ids)):
        raise HTTPException(400, "部分漏洞不存在")
    return list(vulns)


async def create_draft_vulns(
    session: AsyncSession, drafts: list, user: User, source: int,
) -> list[Vul]:
    """按草稿批量创建漏洞（春耕行动原始报告导入/快捷录入共用）。

    草稿不关联资产与测试工单，来源固定为调用方给定的专项口径；富文本
    消毒由草稿 schema 的 HtmlStr 类型完成。返回持久化后的漏洞列表。
    """
    vulns: list[Vul] = []
    for d in drafts:
        vul = Vul(
            title=d.title,
            level=d.level,
            vul_type=d.vul_type,
            source=source,
            affected_url=d.affected_url,
            description_html=d.description_html,
            reproduce_html=d.reproduce_html,
            solution_html=d.solution_html,
            submitter_id=user.id,
        )
        session.add(vul)
        vulns.append(vul)
    if vulns:
        await session.flush()
        for vul in vulns:
            add_log(session, vul, user, "创建漏洞")
    return vulns


async def _has_current_round_retest(session: AsyncSession, vul: Vul) -> bool:
    """本轮复测是否已有未撤销的有效复测结论记录（按进行中轮次 ID 判定）。"""
    from app.models import TestingPlanRetestRound

    if vul.testing_plan_id is not None:
        active_round_id = await session.scalar(
            select(TestingPlanRetestRound.id).where(
                TestingPlanRetestRound.plan_id == vul.testing_plan_id,
                TestingPlanRetestRound.done_time.is_(None),
            ).limit(1)
        )
        if active_round_id is None:
            return False
        return (await session.execute(
            select(VulRetestRecord.id).where(
                VulRetestRecord.vul_id == vul.id,
                VulRetestRecord.round_id == active_round_id,
                VulRetestRecord.content_html != "",
                VulRetestRecord.revoked_at.is_(None),
            ).limit(1)
        )).scalar_one_or_none() is not None

    stmt = (
        select(VulRetestRecord.id)
        .where(
            VulRetestRecord.vul_id == vul.id,
            VulRetestRecord.content_html != "",
            VulRetestRecord.revoked_at.is_(None),
        )
        .limit(1)
    )
    if vul.notice_time:
        stmt = stmt.where(VulRetestRecord.create_time >= vul.notice_time)
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def ensure_retest_conclusion(
    session: AsyncSession,
    vul: Vul,
    target: int,
    retest_submitted: bool = False,
) -> None:
    """复测结论校验（漏洞状态机补充规则）：

    - 变更为「已修复」：必须先经过「复测中」，且本轮复测必须已填写复测结论，
      不允许从「修复中」等状态直接跳过复测闭环；
    - 从「复测中」离开的其余结论方向——复测未通过回「修复中」、复测后回到「未修复」：
      同样强制要求填写本轮复测结论；
    - 从「已修复」重新打开为「未修复」：无特殊校验。

    复测结论判定口径（防止多轮复测时误用历史记录放行）：
    - retest_submitted=True：本次流转随请求直接提交了复测内容（报告编辑页直接填写），
      校验当前 vul.retest_html 非空即可；
    - 否则：查询是否存在「本轮复测中新增」的复测记录（create_time 不早于最近一次
      进入复测中的 notice_time），历史轮次记录不视为本轮复测结论。
    """
    if target == VulStatus.FIXED:
        if vul.status != VulStatus.RETESTING:
            raise HTTPException(
                400,
                f"不允许从「{VUL_STATUS.get(vul.status, vul.status)}」直接变更为「已修复」，"
                "必须先经过「复测中」并填写本轮复测结论",
            )
        if not await _conclusion_filled(session, vul, retest_submitted):
            raise HTTPException(400, "本轮复测尚未填写复测结论，请先新增复测记录或填写复测内容")
    elif vul.status == VulStatus.RETESTING and target in (
        VulStatus.FIXING, VulStatus.UNFIXED,
    ):
        # 复测未通过（回修复中重新整改 / 回未修复重新处理）：同样要求本轮复测结论
        if not await _conclusion_filled(session, vul, retest_submitted):
            raise HTTPException(400, "本轮复测未通过需填写复测结论，请先新增复测记录或填写复测内容")


async def _conclusion_filled(
    session: AsyncSession, vul: Vul, retest_submitted: bool,
) -> bool:
    """复测结论是否已填写：随流转直接提交的复测内容，或本轮复测新增的复测记录。"""
    if retest_submitted:
        return bool((vul.retest_html or "").strip())
    return await _has_current_round_retest(session, vul)


async def transition(
    session: AsyncSession,
    vul: Vul,
    target: int,
    operator: User,
    comment: str = "",
    retest_submitted: bool = False,
    skip_conclusion: bool = False,
    allow_retest_restart: bool = False,
    allow_batch_entry: bool = False,
) -> Vul:
    """执行状态流转：校验合法性、打时间戳、写日志、通知提交人。

    - retest_submitted：本次流转是否已随请求提交复测内容（报告编辑页直接填写 retest_html），
      用于复测结论校验时跳过「本轮复测新增记录」查询；
    - skip_conclusion：跳过复测结论校验（报告联动等系统自动流转使用，
      非人工确认复测结论，不受「本轮复测需填写结论」约束）。
    - allow_retest_restart：允许从工单「复测未通过」直接进入复测中，
      仅供报告级「发起复测」使用。
    """
    if target not in VUL_STATUS:
        raise HTTPException(400, f"非法状态: {target}")
    if target in BATCH_ONLY_TARGETS and not allow_batch_entry:
        raise HTTPException(400, "进入「复测中」需通过报告或工单的批次动作开启新一轮，请先点击「发起复测」")
    if not (allow_batch_entry and target in BATCH_ONLY_TARGETS) and not can_transition(vul.status, target):
        raise HTTPException(
            400,
            f"不允许从「{VUL_STATUS.get(vul.status, vul.status)}」流转到「{VUL_STATUS[target]}」",
        )
    await ensure_plan_retest_entry(
        session, vul, target, allow_retest_restart=allow_retest_restart,
    )
    if not skip_conclusion:
        await ensure_retest_conclusion(session, vul, target, retest_submitted)

    old_status = vul.status
    vul.status = target
    ts_field = STATUS_TIMESTAMP.get(target)
    if ts_field:
        setattr(vul, ts_field, now())
    if target == VulStatus.RETESTING:
        vul.is_retest = True
    if old_status == VulStatus.FIXED and target != VulStatus.FIXED:
        vul.fix_time = None

    action = f"{VUL_STATUS[old_status]} → {VUL_STATUS[target]}"
    session.add(VulLog(
        vul_id=vul.id,
        user_id=operator.id,
        username=operator.username,
        action=action,
        content=comment,
    ))

    # 站内信通知提交人（P1-2：统一经 message_service，带站内深链）
    if vul.submitter_id and vul.submitter_id != operator.id:
        from app.services import message_service

        await message_service.create_message(
            session, vul.submitter_id, "vuln", f"漏洞「{vul.title}」状态更新",
            content=f"{operator.username} 将状态 {action}。{comment}",
            link=f"/vulns/{vul.id}",
        )
    return vul


def add_log(session: AsyncSession, vul: Vul, operator: User, action: str, content: str = "") -> None:
    session.add(VulLog(
        vul_id=vul.id,
        user_id=operator.id,
        username=operator.username,
        action=action,
        content=content,
    ))


async def auto_transition(
    session: AsyncSession,
    vul_ids: list[int],
    target: int,
    operator: User,
    comment: str,
    *,
    allow_retest_restart: bool = False,
    allow_batch_entry: bool = False,
) -> list[Vul]:
    """批量自动流转（报告联动触发）：仅对当前状态允许流转到 target 的漏洞生效，静默跳过其余。"""
    if not vul_ids:
        return []
    vulns = (
        await session.execute(select(Vul).where(Vul.id.in_(vul_ids)))
    ).scalars().all()
    changed = []
    for vul in vulns:
        if target in BATCH_ONLY_TARGETS or can_transition(vul.status, target):
            # 系统自动流转（报告联动）跳过复测结论校验，避免「复测中自动回修复中」被误拦
            await transition(
                session, vul, target, operator, comment,
                skip_conclusion=True, allow_retest_restart=allow_retest_restart,
                allow_batch_entry=allow_batch_entry,
            )
            changed.append(vul)
    return changed


async def sync_plan_retest_state(
    session: AsyncSession,
    vul_ids: list[int] | None = None,
    *,
    plan_ids: list[int] | None = None,
    done_date: str | None = None,
) -> list:
    """漏洞复测结论与工单复测状态双向联动（报告状态由导出 Word 与内容变更管理）。

    判定口径为**工单级**：以工单全部关联漏洞（`Vul.testing_plan_id`）的复测结论为准，
    不按单份报告的章节聚合：
    - 全部漏洞均为「已修复/已忽略」且工单处于「提请复测/复测中/复测未通过」→ 进入「复测完成」，
      打复测完成时间并给当前复测轮次打完成点；
    - 当前轮次已有复测报告、全部漏洞均已形成复测结论且仍有未闭环漏洞 →
      进入「复测未通过」，结束本轮但不写复测完成时间；
    - 存在未闭环漏洞且工单已是「复测完成」→ 回退「复测中」，清完成时间并重开最近一轮复测；
    - 其余情况不动（幂等，如工单无关联漏洞、状态本已一致）。

    入参：
    - vul_ids：发生状态变化的漏洞（按漏洞反查其工单与所属报告的工单）；
    - plan_ids：显式指定需重算的工单（新增/关联漏洞、报告导入等入口使用）；
    - done_date：写入 `retest_done_time` 的日期（报告导入沿用报告日期，缺省取当天）。

    返回本次新进入「复测完成」的工单对象列表（供路由层在提交后发渠道通知）。"""
    from app.models import Report, ReportSection, TestingPlan
    from app.services import plan_service

    completed: list[TestingPlan] = []
    targets: set[int] = {pid for pid in (plan_ids or []) if pid is not None}
    ids = [vid for vid in (vul_ids or []) if vid]
    if ids:
        targets.update(
            (
                await session.execute(
                    select(Vul.testing_plan_id).where(
                        Vul.id.in_(ids), Vul.testing_plan_id.is_not(None)
                    )
                )
            ).scalars().all()
        )
        targets.update(
            (
                await session.execute(
                    select(Report.testing_plan_id)
                    .join(ReportSection, ReportSection.report_id == Report.id)
                    .where(
                        ReportSection.vul_id.in_(ids),
                        Report.testing_plan_id.is_not(None),
                    )
                )
            ).scalars().all()
        )
    for plan_id in sorted(targets):
        plan = await session.get(TestingPlan, plan_id)
        if plan is None:
            continue
        # 导入链路先建轮次再关联报告，关系集合可能仍是旧快照；统一刷新后再按当前轮次判定
        await session.refresh(plan, attribute_names=["retest_rounds"])
        # 工单级闭环判定：统计工单全部关联漏洞（含未纳入任何报告章节的漏洞）
        rows = (
            await session.execute(
                select(Vul.status, Vul.is_retest).where(Vul.testing_plan_id == plan_id)
            )
        ).all()
        if not rows:
            continue
        all_closed = all(s in (VulStatus.IGNORED, VulStatus.FIXED) for s, _ in rows)
        all_retested = (
            all(s != VulStatus.RETESTING for s, _ in rows)
            and all(s in (VulStatus.IGNORED, VulStatus.FIXED) or is_retest for s, is_retest in rows)
        )
        current_round_has_report = any(
            r.done_time is None and r.report_id is not None for r in plan.retest_rounds
        )
        if all_closed and plan.status in (
            PlanStatus.RETEST_APPLY,
            PlanStatus.RETESTING,
            PlanStatus.RETEST_FAILED,
        ):
            plan.status = PlanStatus.RETEST_DONE  # 复测完成
            plan.retest_done_time = done_date or now().date().isoformat()
            # 当前复测轮次闭环，打完成点
            plan_service.finish_retest_round(plan)
            completed.append(plan)
        elif (
            plan.status == PlanStatus.RETESTING
            and all_retested
            and current_round_has_report
            and not all_closed
        ):
            plan.status = PlanStatus.RETEST_FAILED
            plan.retest_done_time = ""
            # 本轮复测处理已结束，但结论未通过；再次发起复测时开启新一轮
            plan_service.finish_retest_round(plan)
        elif not all_closed and plan.status == PlanStatus.RETEST_DONE:
            # 已闭环工单出现未闭环漏洞：交由统一重算按复测历史判定 65/30
            from app.services.retest_batch_service import reconcile_active_round

            await session.flush()
            await reconcile_active_round(session, plan_id)
        elif plan.status == PlanStatus.RETEST_FAILED and not all_closed:
            has_retesting = any(s == VulStatus.RETESTING for s, _ in rows)
            if has_retesting:
                plan.status = PlanStatus.RETESTING
                plan.retest_done_time = ""
                plan_service.reopen_retest_round(plan)
    return completed


async def sync_vul_retest_html(session: AsyncSession, vul: Vul) -> None:
    """将该漏洞全部复测记录聚合写入 `Vul.retest_html`，保持详情页/报告读取口径一致。

    标题优先取记录自定义 title；为空时按创建日期自动生成「复测记录yymmdd」：
    同日新增的第一条不带后缀，同一天内新增的多条依次追加 -1、-2 后缀
    （如复测记录250813、复测记录250813-1）。

    安全（审计 TALOS-2026-005）：`title` 是**纯文本**字段（`VulRetestRecordIn.title` 为普通 str，
    不受 `HtmlStr` 消毒覆盖），拼接进 HTML 前必须 `html.escape`；否则可把任意标签注入
    `vul.retest_html`——该字段既下发给前端渲染，又被报告导出链路当作 HTML 解析
    （实测可经其构造服务端出站请求，见审计报告 TALOS-2026-004 路径 b）。
    自产标题（复测记录+日期）仅含数字与中文，无需转义。

    本函数由 `api/v1/vulns.py` 的复测记录增删改调用，同时供存量清理脚本复用（唯一实现）。
    """
    records = (
        await session.execute(
            select(VulRetestRecord).where(VulRetestRecord.vul_id == vul.id)
            .where(VulRetestRecord.revoked_at.is_(None))
            .order_by(VulRetestRecord.create_time, VulRetestRecord.id)
        )
    ).scalars().all()
    parts: list[str] = []
    day_counts: dict[str, int] = {}
    for r in records:
        if not r.content_html:
            continue
        if (r.title or "").strip():
            title = html_mod.escape(r.title.strip())
        else:
            date_key = r.create_time.strftime("%y%m%d") if r.create_time else ""
            n = day_counts.get(date_key, 0)
            day_counts[date_key] = n + 1
            title = f"复测记录{date_key}" if n == 0 else f"复测记录{date_key}-{n}"
        parts.append(f"<p><strong>{title}：</strong></p>{r.content_html}")
    vul.retest_html = "".join(parts)
    vul.retest_json = None