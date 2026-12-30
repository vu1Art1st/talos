"""严格批次化复测：发起批次、提交结论、撤销结论与作废空批次的唯一业务实现。



口径：

- 进入「复测中(55)」只能由 `start_retest_batch` 触发；同一工单最多一个进行中轮次。

- 复测结论绑定 `round_id`，提交与撤销都在同一事务内完成状态与工单/轮次联动。

- 撤销采用软撤销（保留记录与原因），不删除历史痕迹；仅允许撤销最新一轮的结论。

"""

from sqlalchemy import func, select

from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import HTTPException


from app.constants import RETEST_CONCLUSIONS, PlanStatus, VulStatus

from app.core.deps import user_permissions

from app.core.timeutil import now

from app.models import Report, TestingPlan, TestingPlanRetestRound, User, Vul, VulRetestRecord

from app.services import plan_service, report_snapshot, vul_service


def _has_audit_perm(user: User) -> bool:

    perms = user_permissions(user)

    return "*" in perms or "vuln:audit" in perms


def _is_concluded_status(status: int) -> bool:

    return status in (VulStatus.FIXED, VulStatus.IGNORED, VulStatus.DEFERRED)


async def get_active_round(

    session: AsyncSession, plan_id: int, *, for_update: bool = False,

) -> TestingPlanRetestRound | None:

    stmt = select(TestingPlanRetestRound).where(

        TestingPlanRetestRound.plan_id == plan_id,

        TestingPlanRetestRound.done_time.is_(None),

    )

    if for_update:

        stmt = stmt.with_for_update().execution_options(populate_existing=True)

    return (await session.execute(stmt)).scalars().first()


async def get_latest_round(

    session: AsyncSession, plan_id: int, *, for_update: bool = False,

) -> TestingPlanRetestRound | None:

    stmt = (

        select(TestingPlanRetestRound)

        .where(TestingPlanRetestRound.plan_id == plan_id)

        .order_by(TestingPlanRetestRound.round_no.desc(), TestingPlanRetestRound.id.desc())

        .limit(1)

    )

    if for_update:

        stmt = stmt.with_for_update().execution_options(populate_existing=True)

    return (await session.execute(stmt)).scalars().first()


def _capability_for(

    vul: Vul, round_: TestingPlanRetestRound | None,

    latest_round_id: int | None, has_active_conclusion: bool, record_status: int | None,

) -> tuple[bool, str | None]:

    if round_ is None or vul.id not in (round_.target_vul_ids or []):

        return False, None

    if vul.status == VulStatus.RETESTING and not has_active_conclusion:

        return True, "submit"

    if (

        has_active_conclusion

        and round_.id == latest_round_id

        and record_status == vul.status

    ):

        return True, "revoke"

    return False, None


async def compute_retest_capabilities(

    session: AsyncSession, vuls: list[Vul], user: User,

) -> dict[int, dict]:

    """批量计算 `can_retest` / `retest_action` / `active_round_id`，避免列表逐行查库。"""

    result = {

        v.id: {"can_retest": False, "retest_action": None, "active_round_id": None}

        for v in vuls

    }

    if not vuls or not _has_audit_perm(user):

        return result

    plan_ids = {v.testing_plan_id for v in vuls if v.testing_plan_id is not None}

    if not plan_ids:

        return result

    rounds = (

        await session.execute(

            select(TestingPlanRetestRound)

            .where(TestingPlanRetestRound.plan_id.in_(plan_ids))

            .order_by(TestingPlanRetestRound.round_no.desc(), TestingPlanRetestRound.id.desc())

        )

    ).scalars().all()

    active_by_plan: dict[int, TestingPlanRetestRound] = {}

    latest_by_plan: dict[int, int] = {}

    for r in rounds:

        if r.plan_id not in latest_by_plan:

            latest_by_plan[r.plan_id] = r.id

        if r.done_time is None and r.plan_id not in active_by_plan:

            active_by_plan[r.plan_id] = r

    round_ids = list({r.id for r in active_by_plan.values()})

    active_records: list[VulRetestRecord] = []

    if round_ids:

        active_records = list((

            await session.execute(

                select(VulRetestRecord).where(

                    VulRetestRecord.round_id.in_(round_ids),

                    VulRetestRecord.conclusion.is_not(None),

                    VulRetestRecord.revoked_at.is_(None),

                )

            )

        ).scalars().all())

    record_map = {(rec.vul_id, rec.round_id): rec for rec in active_records}

    for vul in vuls:

        round_ = active_by_plan.get(vul.testing_plan_id) if vul.testing_plan_id else None

        if round_ is None or vul.id not in (round_.target_vul_ids or []):

            continue

        rec = record_map.get((vul.id, round_.id))

        can_retest, action = _capability_for(

            vul, round_, latest_by_plan.get(round_.plan_id),

            rec is not None, RETEST_CONCLUSIONS.get(rec.conclusion or "") if rec else None,

        )

        result[vul.id] = {

            "can_retest": can_retest, "retest_action": action, "active_round_id": round_.id,

        }

    return result


async def _lock_plan_and_check_access(

    session: AsyncSession, plan_id: int, user: User, *, claimant_only: bool,

) -> TestingPlan:

    plan = await plan_service.get_plan_for_update(session, plan_id)

    if plan is None:

        raise HTTPException(404, "渗透测试工单不存在")

    allowed = plan_service.is_plan_claimant(user, plan) if claimant_only else plan_service.can_operate(user, plan)

    if not allowed:

        raise HTTPException(403, "仅已认领该渗透测试工单的账号可执行此操作")

    return plan


def _report_status_snapshot(vulns: list[Vul]) -> dict:

    return {

        str(v.id): {"status": v.status, "retest_html": v.retest_html or "", "retest_json": v.retest_json}

        for v in vulns

    }


async def find_latest_retest_report(

    session: AsyncSession, src: Report,

) -> Report | None:

    """定位上一次复测报告，用于报告维度防重复发起检查。"""

    if plan_service.is_retest_report_title(src.title) and src.retest_vul_snapshot is not None:

        return src

    if src.testing_plan_id is None:

        return None

    rows = (

        await session.execute(

            select(Report)

            .where(

                Report.testing_plan_id == src.testing_plan_id,

                Report.id != src.id,

                Report.retest_vul_snapshot.is_not(None),

            )

            .order_by(Report.id.desc())

            .limit(20)

        )

    ).scalars().all()

    for r in rows:

        if plan_service.is_retest_report_title(r.title):

            return r

    return None


async def start_retest_batch(

    session: AsyncSession,

    plan_id: int,

    *,

    user: User,

    target_vul_ids: list[int] | None = None,

    src_report: Report | None = None,

    source_label: str = "",

) -> tuple[TestingPlanRetestRound, Report | None, list[Vul]]:

    """发起一轮复测批次；调用方负责 commit、审计与通知。



    分叉语义：当显式传入源报告（`src_report`）且它不是最新主线报告时，或调用方传入 `fork_from_report=True`，

    目标预选基准以源报告快照为准（可重测源报告中未闭环、但后续主线已被改动的漏洞）。

    新报告始终是新生成的后续轮次，不改动源报告快照。

    """

    plan = await _lock_plan_and_check_access(session, plan_id, user, claimant_only=False)

    existing_open = await get_active_round(session, plan.id, for_update=True)

    if existing_open is not None:

        raise HTTPException(409, f"当前已有进行中的第 {existing_open.round_no} 轮复测，请直接处理本轮结论")

    all_vuls = list((

        await session.execute(

            select(Vul).where(Vul.testing_plan_id == plan.id).with_for_update()

        )

    ).scalars().all())

    by_id = {v.id: v for v in all_vuls}

    # 最新主线轮次产出的报告（用于判断当前是否从旧报告分叉）
    latest_mainline_rep = (
        await session.execute(
            select(TestingPlanRetestRound.report_id)
            .where(
                TestingPlanRetestRound.plan_id == plan.id,
                TestingPlanRetestRound.is_branch.is_(False),
                TestingPlanRetestRound.report_id.is_not(None),
            )
            .order_by(TestingPlanRetestRound.round_no.desc()).limit(1)
        )
    ).scalar_one_or_none()
    is_branch = bool(
        src_report is not None
        and plan_service.is_retest_report_title(src_report.title)
        and latest_mainline_rep is not None
        and latest_mainline_rep != src_report.id
    )

    if target_vul_ids is not None:

        requested = list(dict.fromkeys(target_vul_ids))

        foreign = [vid for vid in requested if vid not in by_id]

        if foreign:

            raise HTTPException(400, f"所选漏洞不属于当前工单：{foreign[:5]}")

        allowed_statuses = (
            (VulStatus.UNFIXED, VulStatus.FIXING, VulStatus.RETESTING, VulStatus.FIXED)
            if is_branch
            else (VulStatus.UNFIXED, VulStatus.FIXING, VulStatus.RETESTING)
        )
        targets = [by_id[vid] for vid in requested if by_id[vid].status in allowed_statuses]

    else:

        if src_report is not None:

            # 按源报告快照预选：快照中未闭环的进入复测

            base_view, _ = await report_snapshot.build_report_vuln_view(session, src_report)

            base_open = {r["vul_id"] for r in base_view if r["status"] not in (VulStatus.FIXED, VulStatus.IGNORED)}

            targets = [

                v for v in all_vuls if v.id in base_open

            ]

        else:

            targets = [

                v for v in all_vuls

                if v.status in (VulStatus.UNFIXED, VulStatus.FIXING, VulStatus.RETESTING)

            ]

    if not targets:

        raise HTTPException(400, "当前工单没有可进入复测的漏洞（未闭环），无需发起复测")

    prev_status_map = {str(v.id): v.status for v in targets}

    round_row = plan_service.start_retest_round(

        session, plan, source_label or "发起复测批次", user.id, force=False,

        src_report_id=src_report.id if src_report else None,

    )

    round_row.target_vul_ids = [v.id for v in targets]

    round_row.prev_status_map = prev_status_map

    round_row.is_branch = is_branch

    for vul in targets:

        if vul.status == VulStatus.FIXED:

            # 从快照分叉显式勾选已修复漏洞重测：记录原状态供作废/回退精确恢复

            vul.status = VulStatus.FIXING

            vul.fix_time = None

        await vul_service.transition(

            session, vul, VulStatus.RETESTING, user,

            f"工单复测批次 #{round_row.round_no} 发起",

            skip_conclusion=True, allow_batch_entry=True, allow_retest_restart=True,

        )

    plan.status = PlanStatus.RETESTING

    plan.retest_done_time = ""

    retest_report = None

    if src_report is not None:

        from sqlalchemy.orm import selectinload

        from app.services.report_retest import create_retest_report

        src_report = (

            await session.execute(

                select(Report).where(Report.id == src_report.id)

                .options(selectinload(Report.sections))

                .execution_options(populate_existing=True)

            )

        ).scalar_one()

        retest_report = await create_retest_report(

            session, src_report, user,

            # 章节快照记录源报告全部漏洞；报告章节也完整保留（已修复/已忽略保留供核对，不重测）

            vul_snapshot=_report_status_snapshot(

                [v for v in all_vuls if v.id in {s.vul_id for s in src_report.sections if s.vul_id}]

            ),

        )

        round_row.report_id = retest_report.id

        retest_report.round_id = round_row.id

        retest_report.snapshot_frozen = False

    await session.flush()

    await session.refresh(plan, attribute_names=["retest_rounds"])

    return round_row, retest_report, targets


async def _sync_round_completion(

    session: AsyncSession, plan: TestingPlan, round_row: TestingPlanRetestRound,

) -> None:

    target_ids = list(round_row.target_vul_ids or [])

    if not target_ids:

        return

    targets = list((

        await session.execute(select(Vul).where(Vul.id.in_(target_ids)))

    ).scalars().all())

    concluded_ids = set((

        await session.execute(

            select(VulRetestRecord.vul_id).where(

                VulRetestRecord.round_id == round_row.id,

                VulRetestRecord.conclusion.is_not(None),

                VulRetestRecord.revoked_at.is_(None),

            )

        )

    ).scalars().all())

    pending = [

        v for v in targets

        if v.id not in concluded_ids and not _is_concluded_status(v.status)

    ]

    await session.refresh(plan, attribute_names=["retest_rounds"])

    if not pending and len(targets) == len(target_ids):

        round_row.done_time = now()

        await report_snapshot.sync_report_snapshot_for_round(session, round_row, freeze=True)

        all_closed = all(_is_concluded_status(v.status) for v in targets)

        other_open = await session.scalar(

            select(func.count(Vul.id)).where(

                Vul.testing_plan_id == plan.id,

                Vul.id.not_in(target_ids),

                Vul.status.not_in((VulStatus.FIXED, VulStatus.IGNORED)),

            )

        )

        if all_closed and not other_open:

            plan.status = PlanStatus.RETEST_DONE

            plan.retest_done_time = now().date().isoformat()

        elif not other_open:

            plan.status = PlanStatus.RETEST_FAILED

            plan.retest_done_time = ""

        else:

            # 本轮目标已处理完，但工单仍有未纳入本轮的未闭环漏洞：工单保持复测中，等待下一批

            plan.status = PlanStatus.RETESTING

            plan.retest_done_time = ""

    else:

        was_open = round_row.done_time is not None

        round_row.done_time = None

        if plan.status != PlanStatus.RETESTING:

            plan.status = PlanStatus.RETESTING

            plan.retest_done_time = ""

        if was_open:

            # 之前已冻结的报告被撤回结论重开：先解除冻结以写入最新进度，关闭时重新冻结

            rep = (await session.execute(select(Report).where(Report.round_id == round_row.id))).scalars().first()

            if rep is not None:

                rep.snapshot_frozen = False

        await report_snapshot.sync_report_snapshot_for_round(session, round_row, freeze=False)


async def _sync_vul_retest_html(session: AsyncSession, vul: Vul) -> None:

    await vul_service.sync_vul_retest_html(session, vul)


async def reconcile_active_round(

    session: AsyncSession, plan_id: int | None,

) -> None:

    """状态变更、删除报告/轮次、豁免流转后的统一工单状态重算（含无进行中轮次的场景）。"""

    if plan_id is None:

        return

    plan = await plan_service.get_plan_for_update(session, plan_id)

    if plan is None:

        return

    active = await get_active_round(session, plan.id)

    if active is not None:

        await _sync_round_completion(session, plan, active)

        return

    # 无进行中轮次：按工单当前有效漏洞与剩余轮次事实重算

    vuls = list((await session.execute(

        select(Vul).where(Vul.testing_plan_id == plan.id)

    )).scalars().all())

    if not vuls:

        return

    remaining_rounds = list((await session.execute(

        select(TestingPlanRetestRound).where(TestingPlanRetestRound.plan_id == plan.id)

    )).scalars().all())

    all_closed = all(v.status in (VulStatus.FIXED, VulStatus.IGNORED) for v in vuls)

    has_retest_history = bool(remaining_rounds) or any(v.is_retest for v in vuls)

    if all_closed and plan.status in (

        PlanStatus.RETEST_APPLY, PlanStatus.RETESTING, PlanStatus.RETEST_DONE, PlanStatus.RETEST_FAILED,

    ):

        plan.status = PlanStatus.RETEST_DONE

        if not plan.retest_done_time:

            plan.retest_done_time = now().date().isoformat()

        return

    if has_retest_history and plan.status in (

        PlanStatus.RETESTING, PlanStatus.RETEST_FAILED, PlanStatus.RETEST_DONE, PlanStatus.WAIT_RETEST,

    ):

        # 经历过复测但仍有未闭环漏洞（复测未通过或改回未修复）：进入复测未通过

        # 若从未有过已结束轮次（例如刚建批次就删掉，回到未发起复测），保持初测完成(30)

        has_finished_round = any(r.done_time is not None for r in remaining_rounds)

        any_evidenced = any(v.is_retest and v.status in (VulStatus.FIXING, VulStatus.UNFIXED) for v in vuls)

        if has_finished_round or any_evidenced:

            plan.status = PlanStatus.RETEST_FAILED

            plan.retest_done_time = ""

        elif plan.status == PlanStatus.RETEST_DONE:

            plan.status = PlanStatus.WAIT_RETEST

            plan.retest_done_time = ""


async def rollback_round_for_deleted_report(

    session: AsyncSession, report: Report, *, operator: User,

) -> list[int]:

    """删除复测报告时回退该报告触发的轮次与结论，返回需通知/审计的漏洞 ID 列表。



    - 若该报告非本轮报告（如历史导入或初测报告），不触碰轮次与漏洞状态。

    - 若该轮次下游已有其他轮次以它为源报告（存在分支子报告），返回 409 保护，防止分叉树断裂。

    """

    round_row = None

    if report.round_id:

        round_row = await session.get(TestingPlanRetestRound, report.round_id)

    if round_row is None and report.testing_plan_id is not None:

        round_row = (

            await session.execute(

                select(TestingPlanRetestRound).where(TestingPlanRetestRound.report_id == report.id)

            )

        ).scalars().first()

    if round_row is None or report.testing_plan_id is None:

        return []

    child_count = await session.scalar(

        select(func.count(TestingPlanRetestRound.id)).where(

            TestingPlanRetestRound.src_report_id == report.id,

            TestingPlanRetestRound.id != round_row.id,

        )

    )

    if child_count:

        raise HTTPException(400, "该报告已派生出后续复测轮次，请先删除下游分支报告后再删除本报告")

    plan_id = report.testing_plan_id

    plan = await plan_service.get_plan_for_update(session, plan_id)

    prev_map = dict(round_row.prev_status_map or {})

    target_ids = list(round_row.target_vul_ids or [])

    if not target_ids and prev_map:

        target_ids = [int(k) for k in prev_map.keys()]

    # 删除该轮关联的结论记录，重算相关漏洞状态与 retest_html

    await session.execute(

        VulRetestRecord.__table__.delete().where(VulRetestRecord.round_id == round_row.id)

    )

    affected_ids: list[int] = []

    round_no = round_row.round_no

    for vid in target_ids:

        vul = await session.get(Vul, vid)

        if vul is None:

            continue

        affected_ids.append(vid)

        if str(vid) in prev_map:

            prev_status = int(prev_map[str(vid)])

        else:

            # 历史轮次无 prev_status_map：优先参考更早轮次的结论，其次按当前 is_retest 推断
            prev_status = VulStatus.FIXING if vul.is_retest and vul.status == VulStatus.FIXED else int(vul.status)
            earlier_ids = (
                await session.execute(
                    select(TestingPlanRetestRound.id).where(
                        TestingPlanRetestRound.plan_id == plan_id,
                        TestingPlanRetestRound.round_no < round_no,
                    )
                )
            ).scalars().all()
            prior_conc = (
                await session.execute(
                    select(VulRetestRecord.conclusion)
                    .where(
                        VulRetestRecord.vul_id == vid,
                        VulRetestRecord.conclusion.is_not(None),
                        VulRetestRecord.revoked_at.is_(None),
                        VulRetestRecord.round_id.in_(earlier_ids or [0]),
                    )
                    .order_by(VulRetestRecord.create_time.desc(), VulRetestRecord.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if prior_conc == "fixed":
                prev_status = VulStatus.FIXED

        if vul.status != prev_status:

            vul.status = prev_status

            if prev_status != VulStatus.FIXED:

                vul.fix_time = None

            vul_service.add_log(
                session, vul, operator, "删除复测报告回退",
                f"删除关联复测报告，撤销第 {round_no} 轮结论",
            )

    await session.delete(round_row)

    await session.flush()

    # 若因 round_id 引用被 SET NULL 的其它结论存在，清理已无轮次的孤儿结构化结论并重建 retest_html

    orphans = list((

        await session.execute(

            select(VulRetestRecord).where(

                VulRetestRecord.vul_id.in_(target_ids or [0]),

                VulRetestRecord.round_id.is_(None),

                VulRetestRecord.conclusion.is_not(None),

            )

        )

    ).scalars().all())

    for o in orphans:

        await session.delete(o)

    await session.flush()

    for vid in affected_ids:

        vul = await session.get(Vul, vid)

        if vul is not None:

            await _sync_vul_retest_html(session, vul)

    await session.flush()

    if plan is not None:

        plan.status = PlanStatus.RETESTING  # 先复位，交由统一重算函数判定终态（60/65/30）

    await reconcile_active_round(session, plan_id)

    await plan_service.refresh_stats(session, plan_id)

    return affected_ids


async def submit_conclusion(

    session: AsyncSession,

    vul: Vul,

    *,

    round_id: int,

    conclusion: str,

    content_html: str,

    content_json: dict | None,

    title: str | None,

    user: User,

) -> tuple[VulRetestRecord, TestingPlan, TestingPlanRetestRound]:

    """提交当前轮复测结论（原子写记录、流转状态、联动轮次与工单）。"""

    if not _has_audit_perm(user):

        from fastapi import HTTPException as _HTTPException

        raise _HTTPException(403, "缺少权限: vuln:audit")

    if vul.testing_plan_id is None:

        raise HTTPException(400, "复测结论必须关联渗透测试工单的批次，请先关联工单")

    plan = await _lock_plan_and_check_access(

        session, vul.testing_plan_id, user, claimant_only=True,

    )

    round_row = (

        await session.execute(

            select(TestingPlanRetestRound)

            .where(TestingPlanRetestRound.id == round_id)

            .with_for_update()

            .execution_options(populate_existing=True)

        )

    ).scalar_one_or_none()

    if round_row is None or round_row.plan_id != plan.id:

        raise HTTPException(400, "复测轮次不属于该漏洞所在工单")

    if vul.id not in (round_row.target_vul_ids or []):

        raise HTTPException(400, "该漏洞未纳入本轮复测批次，请先发起包含该漏洞的新一轮复测")

    locked_vul = (

        await session.execute(

            select(Vul).where(Vul.id == vul.id).with_for_update().execution_options(populate_existing=True)

        )

    ).scalar_one()

    if locked_vul.status != VulStatus.RETESTING:

        raise HTTPException(400, "仅「复测中」的漏洞可提交本轮复测结论")

    duplicate = await session.scalar(

        select(VulRetestRecord.id).where(

            VulRetestRecord.vul_id == vul.id,

            VulRetestRecord.round_id == round_row.id,

            VulRetestRecord.conclusion.is_not(None),

            VulRetestRecord.revoked_at.is_(None),

        ).limit(1)

    )

    if duplicate is not None:

        raise HTTPException(409, "本轮已提交复测结论，如需更改请先撤销原结论")

    if conclusion not in RETEST_CONCLUSIONS:

        raise HTTPException(400, "非法复测结论")

    record = VulRetestRecord(

        vul_id=vul.id,

        round_id=round_row.id,

        conclusion=conclusion,

        title=title,

        content_html=content_html,

        content_json=content_json,

        creator_id=user.id,

        username=user.username,

    )

    session.add(record)

    await session.flush()

    target_status = RETEST_CONCLUSIONS[conclusion]

    if target_status == VulStatus.FIXED:

        locked_vul.status = VulStatus.FIXED

        locked_vul.fix_time = now()

    else:

        locked_vul.status = VulStatus.FIXING

        locked_vul.is_retest = True

    label = "已修复" if conclusion == "fixed" else "复测未通过"

    vul_service.add_log(session, locked_vul, user, f"复测结论：{label}", f"第 {round_row.round_no} 轮复测")

    await _sync_vul_retest_html(session, locked_vul)

    await _sync_round_completion(session, plan, round_row)

    await plan_service.refresh_stats(session, plan.id)

    await session.flush()

    return record, plan, round_row


async def revoke_conclusion(

    session: AsyncSession,

    vul: Vul,

    record_id: int,

    *,

    reason: str,

    user: User,

) -> tuple[VulRetestRecord, TestingPlan, TestingPlanRetestRound]:

    """撤销本轮最新批次的复测结论：软撤销记录，漏洞退回 55，重开轮次与工单。"""

    if not _has_audit_perm(user):

        raise HTTPException(403, "缺少权限: vuln:audit")

    record = (

        await session.execute(

            select(VulRetestRecord).where(VulRetestRecord.id == record_id)

            .with_for_update().execution_options(populate_existing=True)

        )

    ).scalar_one_or_none()

    if record is None or record.vul_id != vul.id or record.round_id is None:

        raise HTTPException(404, "复测结论记录不存在")

    if record.revoked_at is not None:

        raise HTTPException(400, "该复测结论已被撤销，无需重复操作")

    if not reason.strip():

        raise HTTPException(400, "请填写撤销原因")

    if record.conclusion not in RETEST_CONCLUSIONS:

        raise HTTPException(400, "历史归档复测记录不支持按结论撤销")

    plan = await _lock_plan_and_check_access(

        session, record.vul_id and (vul.testing_plan_id or 0), user, claimant_only=False,

    )

    is_creator = record.creator_id == user.id

    if not is_creator and not plan_service.is_plan_claimant(user, plan):

        raise HTTPException(403, "仅原结论提交人或该工单认领人可撤销本次复测结论")

    round_row = (

        await session.execute(

            select(TestingPlanRetestRound)

            .where(TestingPlanRetestRound.id == record.round_id)

            .with_for_update().execution_options(populate_existing=True)

        )

    ).scalar_one_or_none()

    if round_row is None or round_row.plan_id != plan.id:

        raise HTTPException(400, "复测记录所属轮次与工单不一致")

    latest = await get_latest_round(session, plan.id)

    if latest is None or latest.id != round_row.id:

        raise HTTPException(400, "已进入后续复测轮次，不能撤销上一轮结论，可在本轮重新发起对该漏洞的复测")

    locked_vul = (

        await session.execute(

            select(Vul).where(Vul.id == vul.id).with_for_update().execution_options(populate_existing=True)

        )

    ).scalar_one()

    expected_status = RETEST_CONCLUSIONS[record.conclusion]

    if locked_vul.status != expected_status:

        raise HTTPException(409, "该漏洞状态在结论提交后已被其他操作变更，请先在当前状态处理后重试")

    old_plan_status = plan.status

    old_round_done = round_row.done_time

    record.revoked_at = now()

    record.revoked_by_id = user.id

    record.revoke_reason = reason.strip()

    locked_vul.status = VulStatus.RETESTING

    locked_vul.fix_time = None

    vul_service.add_log(

        session, locked_vul, user, "撤销复测结论", reason.strip(),

    )

    await session.flush()

    await _sync_vul_retest_html(session, locked_vul)

    await _sync_round_completion(session, plan, round_row)

    await session.flush()

    # 把回滚明细临时挂到返回元组外由路由记录审计（通过 session.info 传递，避免污染返回契约）

    session.info["last_retest_revoke_detail"] = {

        "record_id": record.id, "round_no": round_row.round_no,

        "from_status": expected_status, "to_status": int(locked_vul.status),

        "plan_from_status": int(old_plan_status), "plan_to_status": int(plan.status),

        "reopened_finished_round": old_round_done is not None,

        "reason": record.revoke_reason,

    }

    return record, plan, round_row


async def void_current_batch(

    session: AsyncSession, plan_id: int, *, reason: str, user: User,

) -> int:

    """作废尚无有效结论的当前进行中批次，恢复批次内漏洞原状态并删除该轮次。"""

    plan = await _lock_plan_and_check_access(session, plan_id, user, claimant_only=False)

    round_row = await get_active_round(session, plan.id, for_update=True)

    if round_row is None:

        raise HTTPException(400, "当前没有进行中的复测批次可作废")

    has_conclusion = await session.scalar(

        select(VulRetestRecord.id).where(

            VulRetestRecord.round_id == round_row.id,

            VulRetestRecord.conclusion.is_not(None),

            VulRetestRecord.revoked_at.is_(None),

        ).limit(1)

    )

    if has_conclusion is not None:

        raise HTTPException(400, "本轮已存在复测结论，不能整轮作废，请逐条撤销结论")

    target_ids = list(round_row.target_vul_ids or [])

    prev_map = dict(round_row.prev_status_map or {})

    targets = list((

        await session.execute(select(Vul).where(Vul.id.in_(target_ids)).with_for_update())

    ).scalars().all()) if target_ids else []

    for vul in targets:

        prev_status = int(prev_map.get(str(vul.id), VulStatus.FIXING))

        vul.status = prev_status

        if prev_status != VulStatus.FIXED:

            vul.fix_time = None

        vul_service.add_log(session, vul, user, "作废复测批次", reason.strip() or f"作废第 {round_row.round_no} 轮")

    round_no = round_row.round_no

    await session.delete(round_row)

    await session.flush()

    await session.refresh(plan, attribute_names=["retest_rounds"])

    remaining_55 = await session.scalar(

        select(func.count(Vul.id)).where(

            Vul.testing_plan_id == plan.id, Vul.status == VulStatus.RETESTING,

        )

    )

    if plan.status == PlanStatus.RETESTING:

        plan.status = PlanStatus.RETESTING if remaining_55 else PlanStatus.WAIT_RETEST

    plan.retest_done_time = ""

    await plan_service.refresh_stats(session, plan.id)

    await session.flush()

    return round_no


async def reopen_to_unfixed(
    session: AsyncSession, vul: Vul, *, operator: User, comment: str = "",
) -> None:
    """显式将漏洞改为「未修复」：撤销未撤销的结构化复测结论，重算 retest_html 与轮次状态。"""

    from app.models import VulRetestRecord

    plan_id = vul.testing_plan_id
    reason = comment.strip() or "重新打开为未修复，撤回原复测结论"
    if plan_id is not None:
        recs = list((
            await session.execute(
                select(VulRetestRecord).where(
                    VulRetestRecord.vul_id == vul.id,
                    VulRetestRecord.conclusion.is_not(None),
                    VulRetestRecord.revoked_at.is_(None),
                )
            )
        ).scalars().all())
        for rec in recs:
            rec.revoked_at = now()
            rec.revoked_by_id = operator.id
            rec.revoke_reason = reason

    vul.status = VulStatus.UNFIXED
    vul.fix_time = None
    vul.is_retest = True
    vul_service.add_log(session, vul, operator, "复测重开 → 未修复", reason)
    await session.flush()
    await _sync_vul_retest_html(session, vul)

    if plan_id is not None:
        plan = await plan_service.get_plan_for_update(session, plan_id)
        if plan is not None and plan.status in (
            PlanStatus.RETEST_DONE, PlanStatus.RETEST_FAILED, PlanStatus.RETESTING,
        ):
            plan.status = PlanStatus.RETESTING
            plan.retest_done_time = ""
        await session.flush()
        await reconcile_active_round(session, plan_id)
        # 更新未结束轮次的未冻结快照（已冻结历史报告快照不动）
        open_round = await get_active_round(session, plan_id)
        if open_round is not None:
            await report_snapshot.sync_report_snapshot_for_round(session, open_round, freeze=False)
    await session.flush()
