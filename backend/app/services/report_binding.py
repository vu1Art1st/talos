"""报告重新关联工单：受限迁移报告章节漏洞并清理无引用的导入自动工单。"""
from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExportJob, Report, TestingPlan, TestingPlanRetestRound, User, Vul
from app.services import plan_service, vul_service


async def _lock_report(session: AsyncSession, report_id: int) -> Report:
    report = (
        await session.execute(select(Report).where(Report.id == report_id).with_for_update())
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(404, "报告不存在")
    return report


async def _validate_rebind(
    session: AsyncSession, report: Report, old_plan: TestingPlan | None,
    target_plan: TestingPlan, user: User,
) -> list[int]:
    if not report.source_import_batch_id and old_plan is not None:
        dedup_key = await session.scalar(
            select(ExportJob.dedup_key).where(
                ExportJob.report_id == report.id,
                ExportJob.dedup_key.like("auto:%"),
            ).limit(1)
        )
        if dedup_key:
            try:
                batch_id = int(dedup_key.split(":", 1)[1])
            except (IndexError, ValueError):
                batch_id = None
            if batch_id is not None:
                report.source_import_batch_id = batch_id
                old_plan.origin = "import_auto"
                old_plan.source_import_batch_id = batch_id
    if not report.source_import_batch_id or old_plan is None or old_plan.origin != "import_auto":
        raise HTTPException(400, "仅导入时自动创建且尚未关联正确工单的报告支持改绑")
    if not plan_service.is_plan_claimant(user, target_plan):
        raise HTTPException(403, "仅已认领目标渗透测试工单的账号可关联报告")
    has_round = await session.scalar(
        select(TestingPlanRetestRound.id).where(
            or_(
                TestingPlanRetestRound.report_id == report.id,
                TestingPlanRetestRound.src_report_id == report.id,
            )
        ).limit(1)
    )
    if has_round is not None:
        raise HTTPException(400, "已参与复测轮次的报告不允许跨工单改绑")
    linked_ids = [s.vul_id for s in report.sections if s.vul_id]
    if not linked_ids:
        return []
    vuls = (await session.execute(select(Vul).where(Vul.id.in_(linked_ids)))).scalars().all()
    foreign = [v.title for v in vuls if v.testing_plan_id not in (None, old_plan.id)]
    if foreign:
        raise HTTPException(400, f"报告包含其他工单的漏洞：{'、'.join(foreign[:3])}")
    conflicts = (
        await session.execute(
            select(Vul.title).where(
                Vul.testing_plan_id == target_plan.id,
                Vul.title.in_([v.title for v in vuls]),
                Vul.id.not_in(linked_ids),
            )
        )
    ).scalars().all()
    if conflicts:
        raise HTTPException(409, f"目标工单已存在同名漏洞：{'、'.join(conflicts[:3])}")
    return linked_ids


async def rebind_imported_report(
    session: AsyncSession, report_id: int, target_plan_id: int,
    revision: int, user: User,
) -> Report:
    report = await _lock_report(session, report_id)
    if revision != report.revision:
        raise HTTPException(409, "报告已被他人修改，请刷新后重试")
    old_plan_id = report.testing_plan_id
    if old_plan_id is None or old_plan_id == target_plan_id:
        raise HTTPException(400, "请选择不同的目标工单")
    old_plan = await session.get(TestingPlan, old_plan_id)
    target_plan = await plan_service.get_plan_or_400(session, target_plan_id)
    linked_ids = await _validate_rebind(session, report, old_plan, target_plan, user)
    report.testing_plan_id = target_plan.id
    if linked_ids:
        await session.execute(
            Vul.__table__.update().where(Vul.id.in_(linked_ids)).values(testing_plan_id=target_plan.id)
        )
    await session.flush()
    old_reports = await session.scalar(select(func.count(Report.id)).where(Report.testing_plan_id == old_plan_id))
    old_vuls = await session.scalar(select(func.count(Vul.id)).where(Vul.testing_plan_id == old_plan_id))
    old_rounds = await session.scalar(
        select(func.count(TestingPlanRetestRound.id)).where(TestingPlanRetestRound.plan_id == old_plan_id)
    )
    if old_plan is not None and not old_plan.ticket_id and not old_reports and not old_vuls and not old_rounds:
        await session.delete(old_plan)
    await plan_service.reopen_passed_plan(session, target_plan.id)
    await vul_service.sync_plan_retest_state(session, plan_ids=[target_plan.id])
    await plan_service.refresh_stats(session, target_plan.id)
    await plan_service.refresh_mandays(session, target_plan.id)
    await session.commit()
    await session.refresh(report)
    return report
