"""测试计划（渗透测试工单）API：列表/统计/Excel 导入导出与全生命周期流转，统一 special:manage 权限。"""
import html as html_mod
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import PlanStatus, TESTING_PLAN_STATUS
from app.core.deps import require_any_perm, require_perm
from app.core.query import get_or_404, paginate
from app.core.timeutil import mandays_between
from app.core.timeutil import now as tznow
from app.core.xlsx import load_xlsx, xlsx_response
from app.db import get_session
from app.models import (
    ImportRecord,
    NonpenPlan,
    Report,
    ReportSection,
    TestingPlan,
    testing_plan_testers,
    User,
    Vul,
)
from app.schemas import (
    CompleteNoVulnIn,
    CompleteNoVulnOut,
    Page,
    PlanDashboardOut,
    RetestBatchIn,
    RetestBatchOut,
    RetestBaselineCandidateOut,
    TestingPlanFilterOptionsOut,
    TestingPlanIn,
    TestingPlanLocateOut,
    TestingPlanOut,
    TestingPlanTesterOption,
    TestingPlanUpdateIn,
    VoidRetestBatchIn,
)
from app.services import (
    plan_crud,
    plan_dashboard_service,
    plan_io,
    plan_query,
    plan_service,
    report_personnel,
    report_snapshot,
    retest_batch_service,
    stats_cache,
    vul_service,
)
from app.services.audit_service import audit
from app.services.notify_service import notify

router = APIRouter(tags=["专项管理"])


def _plan_list_conditions(
    *,
    search: str,
    status: int | None,
    test_type: str,
    department: str,
    receive_from: str,
    receive_to: str,
    first_test_from: str,
    first_test_to: str,
    filters: str,
    my_tests: bool,
    unclaimed: bool,
    pending: bool,
    user: User,
):
    """条件组装由列表与定位接口共用，避免两处筛选口径漂移。"""
    cond = plan_query.plan_conditions(
        search, status, test_type, department, receive_from, receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to,
        tester_id=user.id if my_tests else None,
        unclaimed=unclaimed,
        pending=pending,
    )
    cond += plan_query.plan_filters_condition(filters)
    return cond


@router.get("/testing-plans", response_model=Page[TestingPlanOut])
async def list_testing_plans(
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    my_tests: bool = False,
    unclaimed: bool = False,
    pending: bool = False,
    sort: str = "",
    order: str = "desc",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_any_perm("special:manage", "vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    """测试计划列表。my_tests 显示当前可测试系统，unclaimed 显示无人认领的测试，pending 显示待办流程。

    filters 为聚合筛选 JSON（详见 plan_query.plan_filters_condition），与上述固定参数按 AND 组合。
    """
    cond = _plan_list_conditions(
        search=search, status=status, test_type=test_type, department=department,
        receive_from=receive_from, receive_to=receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, filters=filters,
        my_tests=my_tests, unclaimed=unclaimed, pending=pending, user=user,
    )
    stmt = select(TestingPlan).where(*cond)
    stmt = stmt.order_by(*plan_query.plan_order_by(sort, order))
    total, items = await paginate(session, stmt, page, size)
    outs = [TestingPlanOut.model_validate(p) for p in items]
    # 报告漏洞闭环进度（派生字段）：供流程抽屉标注「本报告漏洞已全部完成」
    await plan_service.fill_report_closure(session, outs)
    return Page(total=total, items=outs)


@router.get("/testing-plans/{plan_id}/locate", response_model=TestingPlanLocateOut)
async def locate_testing_plan(
    plan_id: int,
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    my_tests: bool = False,
    unclaimed: bool = False,
    pending: bool = False,
    sort: str = "",
    order: str = "desc",
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_any_perm("special:manage", "vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    """返回目标工单在当前列表条件下的页码；不在结果集中时 found=false。"""
    cond = _plan_list_conditions(
        search=search, status=status, test_type=test_type, department=department,
        receive_from=receive_from, receive_to=receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, filters=filters,
        my_tests=my_tests, unclaimed=unclaimed, pending=pending, user=user,
    )
    ranked = (
        select(
            TestingPlan.id.label("id"),
            func.row_number().over(
                order_by=list(plan_query.plan_order_by(sort, order))
            ).label("row_no"),
        )
        .where(*cond)
        .subquery()
    )
    row_no = (
        await session.execute(select(ranked.c.row_no).where(ranked.c.id == plan_id))
    ).scalar_one_or_none()
    if row_no is None:
        return TestingPlanLocateOut(found=False, page=1)
    return TestingPlanLocateOut(found=True, page=(row_no - 1) // size + 1)


@router.get("/testing-plans/stats")
async def testing_plan_stats(
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    pending: bool = False,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """测试计划多维度统计：总数/复测完成数/初测次数/复测次数/总测试次数/状态分布/按月漏洞数。"""
    cond = plan_query.plan_conditions(
        search, status, test_type, department, receive_from, receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, pending=pending,
    )
    cond += plan_query.plan_filters_condition(filters)
    return await plan_query.compute_plan_stats(session, cond, receive_from, receive_to)


@router.get("/testing-plans/export")
async def export_testing_plans(
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    pending: bool = False,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """导出筛选后的渗透测试工单明细与统计汇总（双 sheet Excel）。"""
    cond = plan_query.plan_conditions(
        search, status, test_type, department, receive_from, receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, pending=pending,
    )
    cond += plan_query.plan_filters_condition(filters)
    plans = (
        await session.execute(select(TestingPlan).where(*cond).order_by(TestingPlan.id))
    ).scalars().all()
    stats = await plan_query.compute_plan_stats(session, cond, receive_from, receive_to)
    wb = plan_io.build_export_workbook(plans, stats)
    return xlsx_response(wb, "渗透测试工单导出.xlsx")


@router.get("/testing-plans/conclusion")
async def testing_plan_conclusion(
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    period_label: str = "",
    pending: bool = False,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """结论性输出：按统计周期生成结论文字与附件行数据（部门/初测/复测/整改聚合）。

    first_test_from / first_test_to 为统计周期（口径见 `plan_query.plan_conditions`）；
    period_label 为周期名称（如「本周」），自定义区间留空时结论文字回落到起止日期。
    """
    cond = plan_query.plan_conditions(
        search, status, test_type, department, receive_from, receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, pending=pending,
    )
    cond += plan_query.plan_filters_condition(filters)
    return await plan_query.compute_conclusion(
        session, cond, period_label, first_test_from, first_test_to,
    )


@router.get("/testing-plans/conclusion/export")
async def export_testing_plan_conclusion(
    search: str = "",
    status: int | None = None,
    test_type: str = "",
    department: str = "",
    receive_from: str = "",
    receive_to: str = "",
    first_test_from: str = "",
    first_test_to: str = "",
    filters: str = "",
    period_label: str = "",
    pending: bool = False,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """下载结论性输出附件（工单ID/所属部门/测试系统/漏洞数/测试类型/初测完成/复测完成/整改完成情况）。"""
    cond = plan_query.plan_conditions(
        search, status, test_type, department, receive_from, receive_to,
        first_test_from=first_test_from, first_test_to=first_test_to, pending=pending,
    )
    cond += plan_query.plan_filters_condition(filters)
    data = await plan_query.compute_conclusion(
        session, cond, period_label, first_test_from, first_test_to,
    )
    wb = plan_io.build_conclusion_workbook(data["rows"])
    return xlsx_response(wb, "整改情况附件.xlsx")


@router.get("/testing-plans/import/template")
async def download_plan_import_template(_: User = Depends(require_perm("special:manage"))):
    """下载测试计划导入模板（列与导出一致，ID 留空则新增）。"""
    return xlsx_response(plan_io.build_template_workbook(), "渗透测试工单导入模板.xlsx")


@router.post("/testing-plans/import")
async def import_testing_plans(
    file: UploadFile,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """导入历史测试计划：按 ID 更新，无 ID 则新增（upsert）。测试人员按姓名/用户名匹配。"""
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(400, "仅支持 .xlsx 格式的 Excel 文件")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "文件大小不能超过 20MB")
    wb = load_xlsx(data)
    return await plan_io.upsert_plans(session, wb, user)


@router.get("/testing-plans/filter-options", response_model=TestingPlanFilterOptionsOut)
async def testing_plan_filter_options(
    _: User = Depends(require_any_perm("special:manage", "vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    """聚合筛选候选值：只返回实际工单出现过的系统/类型/部门/测试人员。"""
    async def distinct_values(column) -> list[str]:
        rows = (
            await session.execute(
                select(column).where(column != "").distinct().order_by(column)
            )
        ).scalars().all()
        return list(rows)

    tester_rows = (
        await session.execute(
            select(User.id, User.realname, User.username)
            .join(testing_plan_testers, testing_plan_testers.c.user_id == User.id)
            .distinct()
            .order_by(User.realname, User.username)
        )
    ).all()
    return TestingPlanFilterOptionsOut(
        system_names=await distinct_values(TestingPlan.system_name),
        test_types=await distinct_values(TestingPlan.test_type),
        departments=await distinct_values(TestingPlan.department),
        testers=[
            TestingPlanTesterOption(id=user_id, name=realname or username, username=username)
            for user_id, realname, username in tester_rows
        ],
    )


@router.get("/testing-plans/dashboard", response_model=PlanDashboardOut)
async def testing_plan_dashboard(
    date_from: str = "",
    date_to: str = "",
    granularity: Literal["month", "week", "day"] = "month",
    dimension: Literal["test_type", "department"] = "test_type",
    department: str = "",
    test_type: str = "",
    kind: Literal["all", "only", "linked"] = "all",
    calc: Literal["actual", "smooth"] = "actual",
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """工单提交趋势看板：按 ticket_time 聚合，返回预聚合桶与数据质量指标。"""
    return await plan_dashboard_service.compute_plan_dashboard(
        session,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
        dimension=dimension,
        department=department,
        test_type=test_type,
        kind=kind,
        calc=calc,
    )


# 注意：需注册在 /testing-plans/stats、/testing-plans/export、
# /testing-plans/import/template 等静态路径之后，防止路径吞噬
@router.get("/testing-plans/{row_id}", response_model=TestingPlanOut)
async def get_testing_plan(
    row_id: int,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """单条计划详情（含测试人员/关联漏洞/关联报告/复测轮次），供流程抽屉刷新。"""
    plan = await get_or_404(session, TestingPlan, row_id, "渗透测试工单不存在")
    out = TestingPlanOut.model_validate(plan)
    # 报告漏洞闭环进度（派生字段）：供流程抽屉标注「本报告漏洞已全部完成」
    await plan_service.fill_report_closure(session, [out])
    return out


@router.get("/testing-plans/{row_id}/vuln-order")
async def get_plan_vuln_order(
    row_id: int,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """工单关联漏洞的导入解析序号映射 {vul_id: seq}，供流程抽屉同等级内按原报告序号排序。

    历史批次（修复前生产 PostgreSQL 无序处理）漏洞 id 与原报告序号错位且不可回改，
    排序纠偏依赖此映射：取漏洞在各导入批次中的最小解析序号（首次导入顺序）；
    非 Word 导入的漏洞无映射，前端回退 submit_time / id 兜底。
    """
    await get_or_404(session, TestingPlan, row_id, "渗透测试工单不存在")
    vul_ids = (
        await session.execute(select(Vul.id).where(Vul.testing_plan_id == row_id))
    ).scalars().all()
    if not vul_ids:
        return {}
    rows = (
        await session.execute(
            select(ImportRecord.vul_id, func.min(ImportRecord.seq))
            .where(ImportRecord.vul_id.in_(vul_ids))
            .group_by(ImportRecord.vul_id)
        )
    ).all()
    return {str(vul_id): seq for vul_id, seq in rows if vul_id is not None}


@router.post("/testing-plans", response_model=TestingPlanOut)
async def create_testing_plan(
    body: TestingPlanIn,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    return await plan_crud.create_plan(session, body.model_dump(), user)


@router.post("/testing-plans/{row_id}/claim", response_model=TestingPlanOut)
async def claim_testing_plan(
    row_id: int,
    request: Request,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """认领测试计划：当前用户加入测试人员（幂等）；未测试状态自动进入初测中。"""
    row = await plan_service.get_plan_for_update(session, row_id)
    if row is None:
        raise HTTPException(404, "渗透测试工单不存在")
    await plan_service.add_plan_testers(session, row, [user])
    if row.status == 10:
        row.status = 20
    await session.commit()
    await session.refresh(row)
    await audit(session, request, "plan_claim", user, {
        "target": f"testing-plans/{row_id}", "system": row.system_name,
    })
    await notify(request.app, session, "plan_claimed",
                 system=row.system_name, operator=user.realname or user.username)
    return row


@router.post("/testing-plans/{row_id}/quit", response_model=TestingPlanOut)
async def quit_testing_plan(
    row_id: int,
    request: Request,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """退出认领；无测试人员且无业务进展时，将初测中安全回退为未测试。"""
    row = await plan_service.get_plan_for_update(session, row_id)
    if row is None:
        raise HTTPException(404, "渗透测试工单不存在")
    old_status = row.status
    await plan_service.remove_plan_tester(session, row, user)
    rolled_back = await plan_service.can_reset_to_untested(session, row)
    if rolled_back:
        row.status = PlanStatus.UNTESTED
    await session.commit()
    await session.refresh(row)
    await audit(session, request, "plan_quit", user, {
        "target": f"testing-plans/{row_id}", "system": row.system_name,
        "rolled_back": rolled_back,
        "from": TESTING_PLAN_STATUS.get(old_status, str(old_status)),
        "to": TESTING_PLAN_STATUS.get(row.status, str(row.status)),
    })
    return row


def _no_vul_section_html(system_name: str, conclusion: str) -> str:
    """无漏洞报告的「测试结论」章节 HTML（供报告编辑器继续编辑与 Word 导出）。"""
    parts = [
        "<p><strong>测试状态：</strong>初测</p>",
        "<p><strong>测试结论：</strong>经本次安全测试，"
        f"未发现{html_mod.escape(system_name or '被测系统')}存在安全漏洞，安全测试通过。</p>",
    ]
    if conclusion.strip():
        escaped = "<br/>".join(
            html_mod.escape(line) for line in conclusion.strip().splitlines()
        )
        parts.append(f"<p><strong>补充说明：</strong></p><p>{escaped}</p>")
    return "".join(parts)


async def _create_no_vul_report(
    session: AsyncSession, plan: TestingPlan, user: User, title: str, conclusion: str,
) -> Report:
    """为无漏洞计划生成「安全测试通过」报告：单章节测试结论，无漏洞关联。

    标题同计划范围内查重，重复时自动追加「-1」「-2」后缀；测试周期默认取
    需求接收日期至确认当天（未填接收日期时取当天），实际人天自动计算。
    标题不含「复测」，按初测报告口径计入计划实际人天。
    """
    today = tznow().date().isoformat()
    candidate = title
    suffix = 0
    while (
        await session.execute(
            select(Report.id).where(
                Report.title == candidate, Report.testing_plan_id == plan.id
            ).limit(1)
        )
    ).scalar_one_or_none() is not None:
        suffix += 1
        candidate = f"{title}-{suffix}"
    test_start = plan.receive_time or today
    report = Report(
        title=candidate,
        project_name=plan.system_name,
        author=report_personnel.build_auto_author(plan),
        test_start=test_start,
        test_end=today,
        testing_plan_id=plan.id,
        creator_id=user.id,
        auto_testers=True,
    )
    report.sections.append(ReportSection(
        order=0, title="测试结论",
        content_html=_no_vul_section_html(plan.system_name, conclusion),
    ))
    session.add(report)
    await session.flush()
    report.actual_mandays = mandays_between(report.test_start, report.test_end)
    return report


async def _ensure_no_vuln_completable(session: AsyncSession, plan: TestingPlan, user: User) -> None:
    """无漏洞闭环的前置校验：操作权限 / 状态可流转 / 确实无关联漏洞。"""
    if not plan_service.can_operate(user, plan):
        raise HTTPException(403, "仅认领者或管理员可确认无漏洞完结")
    if plan.status == PlanStatus.PASSED:
        raise HTTPException(400, "该计划已确认无漏洞（测试通过），无需重复操作")
    if not vul_service.can_plan_transition(plan.status, PlanStatus.PASSED):
        raise HTTPException(400, "当前状态不允许确认无漏洞完结")
    vul_count = (
        await session.execute(
            select(func.count(Vul.id)).where(Vul.testing_plan_id == plan.id)
        )
    ).scalar_one()
    if vul_count:
        raise HTTPException(400, "该计划存在关联漏洞，不能确认无漏洞，请先处理漏洞后走复测流程")


async def _notify_no_vuln_done(
    session: AsyncSession, plan: TestingPlan, user: User, report: Report | None
) -> None:
    """站内信告知测试人员与计划创建人（去重，排除操作人本人）。P1-2：统一经 message_service。"""
    from app.services import message_service

    notice_ids = {u.id for u in plan.testers}
    if plan.creator_id:
        notice_ids.add(plan.creator_id)
    notice_ids.discard(user.id)
    report_hint = f"，已生成报告《{report.title}》" if report is not None else ""
    await message_service.create_messages(
        session, sorted(notice_ids), "plan",
        f"测试计划「{plan.system_name}」已确认无漏洞",
        content=(
            f"{user.realname or user.username} 确认该计划测试完成且未发现安全漏洞，"
            f"状态流转为「测试通过」{report_hint}"
        ),
        # `plan` 参数才会被 TestingPlanList 解析为「打开该工单的流程抽屉」（原先的 `system` 无人消费，属失效深链）
        link=f"/testing-plans?plan={plan.id}",
    )


@router.post("/testing-plans/{row_id}/complete-no-vuln", response_model=CompleteNoVulnOut)
async def complete_plan_no_vuln(
    row_id: int,
    body: CompleteNoVulnIn,
    request: Request,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    """无漏洞闭环：测试完成且确认未发现安全漏洞时，计划直接流转为「测试通过」。

    - 前置校验：计划无关联漏洞（有漏洞须走整改/复测链路）、状态允许流转且未重复确认；
    - 数据记录：状态置为测试通过、初测完成时间打点、记录无漏洞测试结论；
    - 报告归档：默认同步生成「未发现安全漏洞」报告（可导出 Word，必要时由浏览器打印 PDF）；
    - 通知：站内信告知测试人员与计划创建人；
    - 后续若补录/关联新漏洞，计划自动重开为「初测中」（见 reopen_passed_plan）。
    """
    plan = await get_or_404(session, TestingPlan, row_id, "渗透测试工单不存在")
    await _ensure_no_vuln_completable(session, plan, user)

    # 状态流转与数据记录
    plan.status = PlanStatus.PASSED
    plan.no_vul_conclusion = body.conclusion.strip()
    if not plan.first_test_done_time:
        plan.first_test_done_time = tznow().date().isoformat()

    # 报告归档：生成无漏洞报告（标题不含「复测」，计入计划实际人天）
    report: Report | None = None
    if body.generate_report:
        title = body.title.strip() or (
            f"{tznow().date().strftime('%Y%m%d')}{plan.system_name}渗透测试报告（无漏洞）"
        )
        report = await _create_no_vul_report(session, plan, user, title, body.conclusion)
        # 计划的 reports 关系在创建报告前已预加载，需重新加载后再重算实际人天，避免遍历时漏掉新报告
        await session.refresh(plan, attribute_names=["reports"])
        await plan_service.refresh_mandays(session, plan.id)

    await _notify_no_vuln_done(session, plan, user, report)
    await session.commit()
    await session.refresh(plan)
    await audit(session, request, "plan_transition", user, {
        "target": f"testing-plans/{row_id}", "system": plan.system_name,
        "to": TESTING_PLAN_STATUS.get(PlanStatus.PASSED, "测试通过"), "no_vuln": True,
    })
    warnings: list[str] = []
    if plan.actual_mandays == 0:
        if plan.actual_mandays_override:
            reason = "已启用实际人天手动修正，但修正值仍为 0"
        elif not any(not plan_service.is_retest_report_title(r.title) for r in plan.reports):
            reason = "没有初测报告且未手工填写"
        else:
            reason = "初测报告测试周期未形成有效人天"
        warnings.append(
            f"工单「{plan.ticket_id or plan.system_name}」已流转为「测试通过」，"
            f"但实际人天为 0：{reason}，请补录或手工修正"
        )
    return CompleteNoVulnOut.model_validate(plan).model_copy(
        update={"warnings": warnings}
    )


@router.post("/testing-plans/{row_id}/attach-vulns", response_model=TestingPlanOut)
async def attach_vulns_to_plan(
    row_id: int,
    body: dict,
    user: User = Depends(require_any_perm("special:manage", "vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    """从漏洞库批量关联漏洞到当前测试计划（需求1）。

    属录入漏洞阶段：仅已认领该计划的账号可操作（管理员未认领不放行）；
    默认仅允许关联未归属其他工单的漏洞；显式 `transfer=true` 且同时认领源与目标工单时才允许转移，
    并同步重算源与目标两个工单的统计与闭环状态。
    """
    row = await get_or_404(session, TestingPlan, row_id, "渗透测试工单不存在")
    if not plan_service.is_plan_claimant(user, row):
        raise HTTPException(403, "仅已认领该测试计划的账号可关联漏洞")
    vul_ids = list(dict.fromkeys(int(i) for i in (body.get("vul_ids") or [])))
    if not vul_ids:
        raise HTTPException(400, "请选择要关联的漏洞")
    vulns = await vul_service.load_vulns_or_400(session, vul_ids)
    old_plan_ids = {v.testing_plan_id for v in vulns if v.testing_plan_id not in (None, row_id)}
    if old_plan_ids:
        if body.get("transfer") is not True:
            raise HTTPException(400, "所选漏洞已关联其他工单；如需跨工单转移请显式确认")
        for old_pid in old_plan_ids:
            old_plan = await session.get(TestingPlan, old_pid)
            if old_plan is None or not plan_service.is_plan_claimant(user, old_plan):
                raise HTTPException(403, "仅同时认领源工单和目标工单时，才可跨工单转移漏洞")
    for v in vulns:
        v.testing_plan_id = row_id
        v.source = 0  # 关联渗透测试工单后漏洞来源固定为「渗透测试工单」（展示层派生）
        await session.flush()
        from app.services import sla_service

        sla_config = await sla_service.get_config(session)
        sla_service.apply_to_vul(v, sla_config, await sla_service.load_policies(session))
        vul_service.add_log(session, v, user, "关联至工单", row.system_name)
    # 已确认无漏洞（测试通过）的计划重新关联到漏洞时自动重开为「初测中」
    await plan_service.reopen_passed_plan(session, row_id)
    # 复测闭环重开：已「复测完成」的工单被关联未闭环漏洞时回退「复测中」
    await vul_service.sync_plan_retest_state(session, plan_ids=[row_id])
    await plan_service.refresh_stats(session, row_id)
    for old_pid in old_plan_ids:
        await plan_service.refresh_stats(session, old_pid)
        await vul_service.sync_plan_retest_state(session, plan_ids=[old_pid])
    await session.commit()
    await session.refresh(row)
    return row


@router.post("/testing-plans/{row_id}/retest-batches", response_model=RetestBatchOut)
async def create_retest_batch(
    row_id: int,
    body: RetestBatchIn,
    request: Request,
    user: User = Depends(require_any_perm("special:manage", "report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """严格批次化：唯一开启新一轮复测的业务入口（可指定源报告生成复测报告）。"""
    src_report = None
    if body.src_report_id is not None:
        src_report = await get_or_404(session, Report, body.src_report_id, "报告不存在")
        if src_report.testing_plan_id is not None and src_report.testing_plan_id != row_id:
            raise HTTPException(400, "源报告不属于当前工单")
    elif body.target_vul_ids is None:
        # 未指定子集时，若工单已有未发起复测的初测报告，优先按源报告生成复测报告
        candidates = list((
            await session.execute(
                select(Report)
                .where(Report.testing_plan_id == row_id)
                .order_by(Report.create_time, Report.id)
            )
        ).scalars().all())
        from app.services import plan_service as ps

        non_retest = [r for r in candidates if not ps.is_retest_report_title(r.title)]
        src_report = non_retest[0] if non_retest else None

    round_row, retest_report, changed = await retest_batch_service.start_retest_batch(
        session, row_id, user=user, target_vul_ids=body.target_vul_ids,
        src_report=src_report,
        source_label=(f"报告《{src_report.title}》发起复测" if src_report else "工单发起复测"),
    )
    await plan_service.refresh_mandays(session, row_id)
    await session.commit()
    stats_cache.invalidate()
    await audit(session, request, "vuln_transition", user, {
        "op": "start_retest_batch", "target": f"testing-plans/{row_id}",
        "round_id": round_row.id, "round_no": round_row.round_no,
        "vul_count": len(changed), "retest_report_id": retest_report.id if retest_report else None,
    })
    if changed:
        plan_row = await session.get(TestingPlan, row_id)
        await notify(
            request.app, session, "vuln_transition",
            title=f"{plan_row.system_name if plan_row else '工单'}（第 {round_row.round_no} 轮复测）",
            **{"from": "未修复/修复中", "to": "复测中"},
            operator=user.realname or user.username,
        )
    return RetestBatchOut(
        round_id=round_row.id, round_no=round_row.round_no,
        report_id=retest_report.id if retest_report else None,
        report_title=retest_report.title if retest_report else "",
        vul_ids=[v.id for v in changed],
    )


@router.get(
    "/testing-plans/{row_id}/reports/{report_id}/retest-baseline-candidates",
    response_model=list[RetestBaselineCandidateOut],
)
async def get_retest_baseline_candidates(
    row_id: int,
    report_id: int,
    _: User = Depends(require_any_perm("special:manage", "report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """按指定源报告的快照返回发起复测的候选基准（分叉场景供弹窗展示源报告状态与当前实时状态对照）。"""
    report = await get_or_404(session, Report, report_id, "报告不存在")
    if report.testing_plan_id is not None and report.testing_plan_id != row_id:
        raise HTTPException(400, "该报告不属于当前工单")
    return await report_snapshot.build_source_baseline_candidates(session, report)


@router.post("/testing-plans/{row_id}/retest-batches/current/void", response_model=dict)
async def void_retest_batch(
    row_id: int,
    body: VoidRetestBatchIn,
    request: Request,
    user: User = Depends(require_any_perm("special:manage", "report:manage")),
    session: AsyncSession = Depends(get_session),
):
    """作废尚无复测结论的当前进行中批次。"""
    round_no = await retest_batch_service.void_current_batch(
        session, row_id, reason=body.reason, user=user,
    )
    await session.commit()
    stats_cache.invalidate()
    await audit(session, request, "retest_batch_void", user, {
        "target": f"testing-plans/{row_id}", "round_no": round_no, "reason": body.reason.strip(),
    })
    return {"msg": "已作废本轮复测", "round_no": round_no}


@router.put("/testing-plans/{row_id}", response_model=TestingPlanOut)
async def update_testing_plan(
    row_id: int,
    body: TestingPlanUpdateIn,
    request: Request,
    user: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    row = await get_or_404(session, TestingPlan, row_id, "渗透测试工单不存在")
    # 写入核心逻辑与开放 API 共用（services/plan_crud.update_plan），返回更新前状态供审计
    row, old_status = await plan_crud.update_plan(
        session, row, body.model_dump(), user,
        force_status=body.force_status,
        force_status_confirmation=body.force_status_confirmation,
    )
    if body.status != old_status:
        await audit(session, request, "plan_transition", user, {
            "target": f"testing-plans/{row_id}", "system": row.system_name,
            "from": TESTING_PLAN_STATUS.get(old_status, str(old_status)),
            "to": TESTING_PLAN_STATUS.get(body.status, str(body.status)),
            "forced": bool(body.force_status),
        })
    return row


@router.delete("/testing-plans/{row_id}")
async def delete_testing_plan(
    row_id: int,
    _: User = Depends(require_perm("special:manage")),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(TestingPlan, row_id)
    if row:
        # 级联删除联动创建的漏扫基线工单（联动双向：删除任一方，另一方同步删除）
        linked = (await session.execute(
            select(NonpenPlan).where(NonpenPlan.testing_plan_id == row_id)
        )).scalars().all()
        for np in linked:
            await session.delete(np)
        # 解除漏洞与报告的关联，避免悬挂外键
        await session.execute(
            update(Vul).where(Vul.testing_plan_id == row_id).values(testing_plan_id=None)
        )
        await session.execute(
            update(Report).where(Report.testing_plan_id == row_id).values(testing_plan_id=None)
        )
        await session.delete(row)
        await session.commit()
    return {"msg": "删除成功"}