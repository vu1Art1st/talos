import asyncio
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import (
    VUL_LEVEL,
    VUL_STATUS,
    VUL_TRANSITIONS,
    VulStatus,
)
from app.core.deps import get_current_user, require_perm, user_permissions
from app.core.query import get_or_404, paginate, apply_sort, parse_int_list, parse_str_list
from app.core.timeutil import parse_date
from app.core.xlsx import xlsx_response
from app.db import get_session
from app.models import (
    Asset,
    ImportRecord,
    RemoteTesting,
    ReportSection,
    TestingPlan,
    User,
    Vul,
    VulLog,
    VulRetestRecord,
    spring_action_vulns,
    testing_plan_testers,
    vuln_assets,
)
from app.schemas import (
    Page,
    RetestConclusionIn,
    RetestRevokeIn,
    VulBatchDeleteIn,
    VulBatchIn,
    VulDelayIn,
    VulIn,
    VulLogOut,
    VulOut,
    VulRetestRecordIn,
    VulRetestRecordOut,
    VulTransitionIn,
    VulUpdateIn,
)
from app.services import (
    plan_service, retest_batch_service, sla_service, stats_cache, vul_export, vul_service,
)
from app.services.audit_service import audit, resolve_realnames
from app.services.notify_service import notify

router = APIRouter(prefix="/vulns", tags=["漏洞"])


async def _notify_transition(
    request, session, user: User, vul: Vul,
    old_status: int | None, new_status: int | None, done_plans: list,
) -> None:
    """漏洞流转后的渠道通知：状态变化 → vuln_transition；计划闭环 → retest_completed。"""
    operator = user.realname or user.username
    if old_status is not None and new_status is not None and new_status != old_status:
        await notify(
            request.app, session, "vuln_transition", title=vul.title, operator=operator,
            **{
                "from": VUL_STATUS.get(old_status, str(old_status)),
                "to": VUL_STATUS.get(new_status, str(new_status)),
            },
        )
    for plan in done_plans:
        await notify(request.app, session, "retest_completed",
                     system=plan.system_name, operator=operator)


async def build_vul_out(
    session: AsyncSession,
    vul: Vul,
    user: User | None = None,
    *,
    can_edit: bool | None = None,
) -> VulOut:
    """漏洞输出模型（含 SLA 派生状态）。

    SLA 判定统一走 `sla_service.evaluate`（配置带短 TTL 缓存，逐行调用开销可忽略），
    保证列表 / 详情 / 看板 / 导出 / 开放 API 口径一致。
    """
    out = VulOut.model_validate(vul)
    if can_edit is None:
        can_edit = await _can_edit_vul(session, vul, user) if user is not None else False
    out.can_edit = can_edit
    if user is not None:
        caps = await retest_batch_service.compute_retest_capabilities(session, [vul], user)
        cap = caps.get(vul.id, {})
        out.can_retest = bool(cap.get("can_retest", False))
        out.retest_action = cap.get("retest_action")
        out.active_round_id = cap.get("active_round_id")
    out.asset_ids = [a.id for a in vul.assets]
    # 归属部门取自关联资产，去重后拼接
    out.department = "、".join(dict.fromkeys(a.department for a in vul.assets if a.department))
    for key, value in sla_service.evaluate(vul, await sla_service.runtime(session)).items():
        setattr(out, key, value)
    return out


def _can_edit_unplanned(vul: Vul, user: User) -> bool:
    """未关联工单的漏洞：提交人或漏洞管理员（含 *）可编辑。"""
    perms = user_permissions(user)
    return "*" in perms or "vuln:manage" in perms or vul.submitter_id == user.id


def _can_edit_with_claims(vul: Vul, user: User, claimed_plan_ids: set[int]) -> bool:
    """按已批量加载的工单认领关系判定，供列表避免逐行查询。"""
    if vul.testing_plan_id is not None:
        return vul.testing_plan_id in claimed_plan_ids
    return _can_edit_unplanned(vul, user)


async def _can_edit_vul(session: AsyncSession, vul: Vul, user: User) -> bool:
    """漏洞直接编辑权限：关联工单时严格以认领关系为准，管理员未认领也不放行。"""
    if vul.testing_plan_id is None:
        return _can_edit_unplanned(vul, user)
    claimed = await session.scalar(
        select(
            exists().where(
                testing_plan_testers.c.testing_plan_id == vul.testing_plan_id,
                testing_plan_testers.c.user_id == user.id,
            )
        )
    )
    return bool(claimed)


async def _claimed_plan_ids(
    session: AsyncSession, plan_ids: set[int], user_id: int,
) -> set[int]:
    """批量加载当前用户已认领的工单 ID（漏洞列表单次查询，避免 N+1）。"""
    if not plan_ids:
        return set()
    rows = await session.execute(
        select(testing_plan_testers.c.testing_plan_id).where(
            testing_plan_testers.c.testing_plan_id.in_(plan_ids),
            testing_plan_testers.c.user_id == user_id,
        )
    )
    return set(rows.scalars())


async def _check_plan_access(session: AsyncSession, plan_id: int | None, user: User) -> None:
    """漏洞关联测试计划时：计划必须存在，且操作者为该计划的认领者。

    录入漏洞阶段严格要求认领关系（管理员未认领也不放行），
    避免非认领账号把漏洞挂到其他测试计划下。"""
    if plan_id is None:
        return
    plan = await plan_service.get_plan_or_400(session, plan_id)
    if not plan_service.is_plan_claimant(user, plan):
        raise HTTPException(403, "仅已认领该渗透测试工单的账号可录入漏洞，请先认领该工单")


async def _check_vul_edit_access(session: AsyncSession, vul: Vul, user: User) -> None:
    """漏洞修改权限（录入漏洞阶段仅认领该计划的账号可修改）。

    - 已关联测试计划：仅认领该计划的账号（管理员未认领也不放行）可编辑；
    - 未关联计划：提交人或漏洞管理员（含 *）可编辑。"""
    if await _can_edit_vul(session, vul, user):
        return
    if vul.testing_plan_id is not None:
        raise HTTPException(403, "该漏洞已关联渗透测试工单，仅已认领该工单的账号可修改")
    raise HTTPException(403, "只有提交人或漏洞管理员可以编辑")


async def _check_vul_delete_access(session: AsyncSession, vul: Vul, user: User) -> None:
    """漏洞删除权限：漏洞管理员（含 `*`）保持原有「可删任意漏洞」能力，
    其余账号与编辑口径一致（关联工单：认领者；未关联：提交人本人）。

    与 `_check_vul_edit_access` 的差异是刻意为之：编辑侧严格认领（管理员未认领也不放行，
    避免绕过认领关系改动工单漏洞），而删除侧保留管理员的存量清理能力，
    并与前端 `VulnList.canDeleteVuln`（`vuln:manage || submitter_id === 我`）逐条对齐，
    避免「按钮可见但点击 403」。"""
    perms = user_permissions(user)
    if "*" in perms or "vuln:manage" in perms:
        return
    await _check_vul_edit_access(session, vul, user)


async def _fetch_assets(session: AsyncSession, asset_ids: list[int]) -> list[Asset]:
    if not asset_ids:
        return []
    assets = (
        await session.execute(select(Asset).where(Asset.id.in_(asset_ids)))
    ).scalars().all()
    if len(assets) != len(set(asset_ids)):
        raise HTTPException(400, "存在无效的资产ID")
    return list(assets)


async def _clean_vul_references(session: AsyncSession, vul_ids: list[int]) -> None:
    """删除漏洞前解除外键引用，避免生产库（PostgreSQL 强制外键）删除失败返回 500。

    - report_sections.vul_id / import_records.vul_id / remote_testings.vuln_id：置空，
      保留报告章节、导入记录与远程检测记录（三者另有文本快照兜底展示）；
    - spring_action_vulns：删除春耕行动-漏洞关联行。

    无需在此处理的引用：vul_logs 由 ORM 级联（`Vul.logs` 为 `all, delete-orphan`）、
    vul_retest_records 与 vuln_assets 的外键带 `ondelete="CASCADE"`。"""
    if not vul_ids:
        return
    await session.execute(
        ReportSection.__table__.update()
        .where(ReportSection.vul_id.in_(vul_ids))
        .values(vul_id=None)
    )
    await session.execute(
        ImportRecord.__table__.update()
        .where(ImportRecord.vul_id.in_(vul_ids))
        .values(vul_id=None)
    )
    await session.execute(
        RemoteTesting.__table__.update()
        .where(RemoteTesting.vuln_id.in_(vul_ids))
        .values(vuln_id=None)
    )
    await session.execute(
        spring_action_vulns.delete().where(spring_action_vulns.c.vul_id.in_(vul_ids))
    )


def _append_in_or_eq(cond: list, col, multi: list | None, single) -> None:
    """添加「多选 IN / 单选等值」条件：多选非空优先，否则 single 非 None 时按其等值筛选。

    漏洞筛选区的每个维度都成对提供「单选 + 多选」参数，此处统一判定口径，
    避免各维度各写一套（原实现中文本维度用真值判断、id 维度用 is not None，易混淆）。
    """
    if multi:
        cond.append(col.in_(multi))
    elif single is not None:
        cond.append(col == single)


def _append_asset_in_or_eq(cond: list, field, multi: list | None, single) -> None:
    """经「漏洞任一关联资产」添加筛选条件（部门 / 系统类型 / 资产ID 共用）。"""
    if multi:
        cond.append(Vul.assets.any(field.in_(multi)))
    elif single is not None:
        cond.append(Vul.assets.any(field == single))


def _append_test_type(cond: list, test_types: list[str] | None, test_type: str) -> None:
    """按关联测试计划的「测试类型」筛选（多选优先，单选兜底）。"""
    if test_types:
        cond.append(
            Vul.testing_plan_id.in_(
                select(TestingPlan.id).where(TestingPlan.test_type.in_(test_types))
            )
        )
    elif test_type:
        cond.append(
            Vul.testing_plan_id.in_(
                select(TestingPlan.id).where(TestingPlan.test_type == test_type)
            )
        )


def _build_vuln_conditions(
    *,
    search: str = "",
    status: int | None = None,
    level: int | None = None,
    levels: list[int] | None = None,
    statuses: list[int] | None = None,
    vul_type: int | None = None,
    vul_types: list[int] | None = None,
    asset_id: int | None = None,
    asset_ids: list[int] | None = None,
    department: str = "",
    departments: list[str] | None = None,
    system_type: str = "",
    system_types: list[str] | None = None,
    testing_plan_id: int | None = None,
    test_type: str = "",
    test_types: list[str] | None = None,
    submit_time_from: datetime | None = None,
    submit_time_to: datetime | None = None,
    mine: bool = False,
    user: User | None = None,
) -> list:
    """漏洞筛选条件构建器（列表查询与统计端点共用，保证统计口径与列表一致）。

    - level / levels：单选与多选互斥（levels 非空时优先用多选 IN 过滤），
      多选服务于统计表「按等级筛选」多选控件；
    - department / system_type：匹配漏洞「任一关联资产」的部门 / 系统类型，
      与 build_vul_out 归属部门展示口径一致；
    - test_type：匹配漏洞关联测试计划的测试类型；
    - 上述维度均提供多选（statuses / vul_types / asset_ids / departments /
      system_types / test_types）以支持前端筛选区的多选功能；
    - submit_time_from / submit_time_to：按漏洞录入时间做闭区间范围筛选。
    各单值参数保留以兼容旧调用，列表/多选参数非空时优先使用多选。
    """
    cond: list = []
    if search:
        # 关键词同时匹配漏洞标题 / 受影响 URL / 关联资产（系统）名称
        cond.append(
            Vul.title.ilike(f"%{search}%")
            | Vul.affected_url.ilike(f"%{search}%")
            | Vul.assets.any(Asset.name.ilike(f"%{search}%"))
        )
    # 文本维度的空串等价「未提供」，统一归一为 None，使各维度共用同一判定口径
    dept = department or None
    stype = system_type or None
    _append_in_or_eq(cond, Vul.level, levels, level)
    _append_in_or_eq(cond, Vul.status, statuses, status)
    _append_in_or_eq(cond, Vul.vul_type, vul_types, vul_type)
    _append_asset_in_or_eq(cond, Asset.id, asset_ids, asset_id)
    _append_asset_in_or_eq(cond, Asset.department, departments, dept)
    _append_asset_in_or_eq(cond, Asset.system_type, system_types, stype)
    if testing_plan_id is not None:
        cond.append(Vul.testing_plan_id == testing_plan_id)
    _append_test_type(cond, test_types, test_type)
    if submit_time_from is not None:
        cond.append(Vul.submit_time >= submit_time_from)
    if submit_time_to is not None:
        # submit_time_to 取当天结束（含当天），等价于 < 次日 00:00
        cond.append(Vul.submit_time < submit_time_to + timedelta(days=1))
    if mine and user is not None:
        cond.append(Vul.submitter_id == user.id)
    return cond


def _vuln_conditions_from_query(
    *,
    search: str,
    status: int | None,
    level: int | None,
    levels: str,
    statuses: str,
    vul_type: int | None,
    vul_types: str,
    asset_id: int | None,
    asset_ids: str,
    department: str,
    departments: str,
    system_type: str,
    system_types: str,
    testing_plan_id: int | None,
    test_type: str,
    test_types: str,
    submit_time_from: str,
    submit_time_to: str,
    mine: bool,
    user: User,
) -> list:
    """统一解析列表 / 统计 / 导出共用的原始查询参数。"""
    return _build_vuln_conditions(
        search=search, status=status, level=level, levels=parse_int_list(levels),
        statuses=parse_int_list(statuses),
        vul_type=vul_type, vul_types=parse_int_list(vul_types),
        asset_id=asset_id, asset_ids=parse_int_list(asset_ids),
        department=department, departments=parse_str_list(departments),
        system_type=system_type, system_types=parse_str_list(system_types),
        testing_plan_id=testing_plan_id, test_type=test_type,
        test_types=parse_str_list(test_types),
        submit_time_from=parse_date(submit_time_from),
        submit_time_to=parse_date(submit_time_to),
        mine=mine, user=user,
    )


def _vuln_statement(*, conditions: list, sort: str, order: str):
    """构造漏洞查询并应用列表与导出共用的稳定排序。"""
    stmt = select(Vul).where(*conditions)
    if sort == "level":
        # 同危害等级按录入时间升序（submit_time 升序，id 兜底），保证列表顺序稳定
        level_col = Vul.level.desc() if order == "desc" else Vul.level.asc()
        return stmt.order_by(level_col, Vul.submit_time.asc(), Vul.id.asc())
    return apply_sort(
        stmt, Vul, sort, order,
        {"id", "title", "level", "vul_type", "status", "submit_time"},
        # 报告导入的漏洞 submit_time 相同，id 升序保证同批次按原报告序号稳定展示
        (Vul.submit_time.desc(), Vul.id.asc()),
    )


def _parse_export_ids(raw: str) -> list[int]:
    """解析勾选导出的漏洞 ID；非正整数直接拒绝，空值表示不限制。"""
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        return []
    if not all(part.isdigit() and int(part) > 0 for part in parts):
        raise HTTPException(400, "选中漏洞参数无效")
    return list(dict.fromkeys(int(part) for part in parts))


def _enforce_export_limit(total: int) -> None:
    if total > vul_export.MAX_VUL_EXPORT_ROWS:
        raise HTTPException(
            400,
            f"单次最多导出 {vul_export.MAX_VUL_EXPORT_ROWS:,} 条漏洞，请缩小筛选范围",
        )


@router.get("", response_model=Page[VulOut])
async def list_vulns(
    search: str = "",
    status: int | None = None,
    level: int | None = None,
    levels: str = "",
    statuses: str = "",
    vul_type: int | None = None,
    vul_types: str = "",
    asset_id: int | None = None,
    asset_ids: str = "",
    department: str = "",
    departments: str = "",
    system_type: str = "",
    system_types: str = "",
    testing_plan_id: int | None = None,
    test_type: str = "",
    test_types: str = "",
    submit_time_from: str = "",
    submit_time_to: str = "",
    sla_state: str = "",
    mine: bool = False,
    sort: str = "",
    order: str = "desc",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    cond = _vuln_conditions_from_query(
        search=search, status=status, level=level, levels=levels, statuses=statuses,
        vul_type=vul_type, vul_types=vul_types, asset_id=asset_id, asset_ids=asset_ids,
        department=department, departments=departments,
        system_type=system_type, system_types=system_types,
        testing_plan_id=testing_plan_id, test_type=test_type, test_types=test_types,
        submit_time_from=submit_time_from, submit_time_to=submit_time_to,
        mine=mine, user=user,
    )
    if sla_state:
        cond.extend(sla_service.sla_state_condition(sla_state, await sla_service.runtime(session)))

    stmt = _vuln_statement(conditions=cond, sort=sort, order=order)
    total, vulns = await paginate(session, stmt, page, size)
    plan_ids = {v.testing_plan_id for v in vulns if v.testing_plan_id is not None}
    claimed_plan_ids = await _claimed_plan_ids(session, plan_ids, user.id)
    retest_caps = await retest_batch_service.compute_retest_capabilities(session, list(vulns), user)
    items = []
    for v in vulns:
        out = await build_vul_out(
            session, v, user, can_edit=_can_edit_with_claims(v, user, claimed_plan_ids),
        )
        cap = retest_caps.get(v.id, {})
        out.can_retest = bool(cap.get("can_retest", False))
        out.retest_action = cap.get("retest_action")
        out.active_round_id = cap.get("active_round_id")
        items.append(out)
    return Page(total=total, items=[
        out for out in items
    ])


# 修复情况归并口径（与前端展示一致）：已修复 / 修复中(含复测中) / 未修复 / 其他(已忽略+暂不处理)
FIX_STATUS_DEF = [
    ("fixed", "已修复"),
    ("fixing", "修复中"),
    ("unfixed", "未修复"),
    ("other", "其他"),
]


async def _count_by(session: AsyncSession, cond: list, column) -> list:
    """按单列分组计数（用于等级 / 状态等 Vul 自身字段）。"""
    return (
        await session.execute(
            select(column, func.count(Vul.id)).where(*cond).group_by(column)
        )
    ).all()


async def _count_by_asset(session: AsyncSession, cond: list, *columns) -> list:
    """按关联资产字段分组计数（漏洞-资产多对多 JOIN）。

    口径与统计页一致：无关联资产的漏洞不计入分组；同一漏洞关联多资产时按关联关系统计。
    """
    return (
        await session.execute(
            select(*columns, func.count(Vul.id))
            .select_from(Vul)
            .join(vuln_assets, vuln_assets.c.vul_id == Vul.id)
            .join(Asset, Asset.id == vuln_assets.c.asset_id)
            .where(*cond)
            .group_by(*columns)
        )
    ).all()


def _agg_fix_status(status_rows: list) -> list[dict]:
    """修复情况归并（应用层聚合，避免多次分组查询）。"""
    fix_agg: dict[str, int] = {}
    for s, c in status_rows:
        if s == VulStatus.FIXED:
            key = "fixed"
        elif s in (VulStatus.FIXING, VulStatus.RETESTING):
            key = "fixing"
        elif s == VulStatus.UNFIXED:
            key = "unfixed"
        else:
            key = "other"
        fix_agg[key] = fix_agg.get(key, 0) + c
    return [{"key": k, "name": n, "count": fix_agg.get(k, 0)} for k, n in FIX_STATUS_DEF]


async def _vuln_asset_stats(session: AsyncSession, cond: list) -> dict:
    """按关联资产的分组统计：部门 / 系统类型 / 具体资产（均按计数倒序）。"""
    dept_rows = await _count_by_asset(session, cond, Asset.department)
    st_rows = await _count_by_asset(session, cond, Asset.system_type)
    asset_rows = await _count_by_asset(session, cond, Asset.id, Asset.name)
    return {
        "by_department": [
            {"department": d or "未填写", "count": c}
            for d, c in sorted(dept_rows, key=lambda x: x[1], reverse=True)
        ],
        "by_system_type": [
            {"system_type": st or "未填写", "count": c}
            for st, c in sorted(st_rows, key=lambda x: x[1], reverse=True)
        ],
        "by_asset": [
            {"asset_id": aid, "name": name or "未命名", "count": c}
            for aid, name, c in sorted(asset_rows, key=lambda x: x[2], reverse=True)
        ],
    }


async def _vuln_group_stats(session: AsyncSession, cond: list) -> dict:
    """漏洞分组统计：等级 / 状态 / 修复归并 / 部门 / 系统类型 / 资产 / 测试类型。

    测试类型走 LEFT JOIN 测试计划（未关联计划的漏洞计入「未关联」）。
    """
    level_rows = await _count_by(session, cond, Vul.level)
    status_rows = await _count_by(session, cond, Vul.status)
    tt_rows = (
        await session.execute(
            select(TestingPlan.test_type, func.count(Vul.id))
            .select_from(Vul)
            .outerjoin(TestingPlan, TestingPlan.id == Vul.testing_plan_id)
            .where(*cond)
            .group_by(TestingPlan.test_type)
        )
    ).all()
    return {
        "by_level": [
            {"level": lv, "name": VUL_LEVEL.get(lv, str(lv)), "count": c}
            for lv, c in sorted(level_rows)
        ],
        "by_status": [
            {"status": s, "name": VUL_STATUS.get(s, str(s)), "count": c}
            for s, c in sorted(status_rows)
        ],
        "by_fix_status": _agg_fix_status(status_rows),
        "by_test_type": [
            {"test_type": t or "未关联", "count": c}
            for t, c in sorted(tt_rows, key=lambda x: x[1], reverse=True)
        ],
        **(await _vuln_asset_stats(session, cond)),
    }


async def _asset_department_names(session: AsyncSession) -> list[str]:
    """资产部门去重列表（供「部门+系统组合统计」工具选择部门）。"""
    dept_names = (
        await session.execute(
            select(Asset.department).where(Asset.department.isnot(None)).distinct()
        )
    ).scalars().all()
    return sorted(d for d in dept_names if d.strip())


async def _pivot_raw_rows(session: AsyncSession, cond: list) -> list:
    """交叉表原始粒度：每个 (部门, 资产ID, 资产名, 子系统, 系统类型, 等级, 修复状态) 的漏洞数。"""
    from sqlalchemy import case

    fix_case = case(
        (Vul.status == VulStatus.FIXED, "fixed"),
        (Vul.status.in_((VulStatus.FIXING, VulStatus.RETESTING)), "fixing"),
        (Vul.status == VulStatus.UNFIXED, "unfixed"),
        else_="other",
    ).label("fix_key")
    return (
        await session.execute(
            select(
                Asset.department,
                Asset.id.label("asset_id"),
                Asset.name.label("asset_name"),
                Asset.sub_system,
                Asset.system_type,
                Vul.level,
                fix_case,
                func.count(Vul.id).label("cnt"),
            )
            .select_from(Vul)
            .join(vuln_assets, vuln_assets.c.vul_id == Vul.id)
            .join(Asset, Asset.id == vuln_assets.c.asset_id)
            .where(*cond)
            .group_by(
                Asset.department, Asset.id, Asset.name,
                Asset.sub_system, Asset.system_type, Vul.level,
                fix_case,
            )
            .order_by(Asset.department, Asset.name, Vul.level)
        )
    ).all()


def _new_pivot_row(department: str | None, aid: int, aname: str | None,
                   sub: str | None, stype: str | None, levels: list[int]) -> dict:
    """交叉表单行骨架（清零点位表 + 修复率占位）。"""
    return {
        "department": department or "未填写",
        "asset_id": aid,
        # 实际测试为子系统时，系统列展示「系统-子系统」
        "asset_name": (f"{aname}-{sub}" if aname and sub else (aname or "未命名")),
        "system_type": stype or "未填写",
        "total": 0,
        "fixed_total": 0,
        "levels": {lv: {"count": 0, "fixed": 0, "unfixed": 0} for lv in levels},
    }


def _build_pivot(cond_rows: list, levels: list[int]) -> dict:
    """把原始粒度聚合成前端可消费的透视表（含合计行与每行修复率）。"""
    row_map: dict[int, dict] = {}
    for d, aid, aname, sub, stype, lv, fk, cnt in cond_rows:
        if aid not in row_map:
            row_map[aid] = _new_pivot_row(d, aid, aname, sub, stype, levels)
        r = row_map[aid]
        r["total"] += cnt
        if fk == "fixed":
            r["fixed_total"] += cnt
            r["levels"][lv]["fixed"] += cnt
        elif fk == "unfixed":
            r["levels"][lv]["unfixed"] += cnt
        r["levels"][lv]["count"] += cnt

    # 按 部门 → 资产名 排序，并计算每行修复率
    rows = sorted(row_map.values(), key=lambda x: (x["department"], x["asset_name"]))
    for r in rows:
        r["fix_rate"] = round(r["fixed_total"] / r["total"] * 100) if r["total"] else 0

    totals = {"total": 0, "fixed_total": 0,
              "levels": {lv: {"count": 0, "fixed": 0, "unfixed": 0} for lv in levels}}
    for r in rows:
        totals["total"] += r["total"]
        totals["fixed_total"] += r["fixed_total"]
        for lv in levels:
            for k in ("count", "fixed", "unfixed"):
                totals["levels"][lv][k] += r["levels"][lv][k]
    totals["fix_rate"] = round(totals["fixed_total"] / totals["total"] * 100) if totals["total"] else 0
    return {"rows": rows, "totals": totals}


@router.get("/export")
async def export_vulns(
    search: str = "",
    status: int | None = None,
    level: int | None = None,
    levels: str = "",
    statuses: str = "",
    vul_type: int | None = None,
    vul_types: str = "",
    asset_id: int | None = None,
    asset_ids: str = "",
    department: str = "",
    departments: str = "",
    system_type: str = "",
    system_types: str = "",
    testing_plan_id: int | None = None,
    test_type: str = "",
    test_types: str = "",
    submit_time_from: str = "",
    submit_time_to: str = "",
    sla_state: str = "",
    ids: str = "",
    mine: bool = False,
    sort: str = "",
    order: str = "desc",
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """按当前搜索、筛选与排序导出全部匹配漏洞，单次最多 20,000 条。"""
    runtime = await sla_service.runtime(session)
    cond = _vuln_conditions_from_query(
        search=search, status=status, level=level, levels=levels, statuses=statuses,
        vul_type=vul_type, vul_types=vul_types, asset_id=asset_id, asset_ids=asset_ids,
        department=department, departments=departments,
        system_type=system_type, system_types=system_types,
        testing_plan_id=testing_plan_id, test_type=test_type, test_types=test_types,
        submit_time_from=submit_time_from, submit_time_to=submit_time_to,
        mine=mine, user=user,
    )
    selected_ids = _parse_export_ids(ids)
    if selected_ids:
        cond.append(Vul.id.in_(selected_ids))
    if sla_state:
        cond.extend(sla_service.sla_state_condition(sla_state, runtime))

    total = (await session.execute(select(func.count(Vul.id)).where(*cond))).scalar_one()
    _enforce_export_limit(total)

    stmt = _vuln_statement(conditions=cond, sort=sort, order=order)
    vulns = list((await session.execute(stmt)).scalars().all())
    _enforce_export_limit(len(vulns))

    plans, users = await vul_export.load_reference_maps(session, vulns)
    rows = vul_export.build_rows(vulns, plans, users, runtime)
    wb = await asyncio.to_thread(vul_export.build_workbook, rows)
    return xlsx_response(wb, "历史漏洞库导出.xlsx")


@router.get("/stats")
async def vuln_stats(
    search: str = "",
    status: int | None = None,
    level: int | None = None,
    levels: str = "",
    statuses: str = "",
    vul_type: int | None = None,
    vul_types: str = "",
    asset_id: int | None = None,
    asset_ids: str = "",
    department: str = "",
    departments: str = "",
    system_type: str = "",
    system_types: str = "",
    testing_plan_id: int | None = None,
    test_type: str = "",
    test_types: str = "",
    submit_time_from: str = "",
    submit_time_to: str = "",
    mine: bool = False,
    user: User = Depends(require_perm("dashboard:view")),
    session: AsyncSession = Depends(get_session),
):
    """漏洞数量统计：支持按测试状态/资产系统类型/测试类型/具体资产/归属部门组合筛选，
    以及按录入时间范围筛选（submit_time_from / submit_time_to）。

    返回漏洞总数、等级分布、状态分布、修复情况归并，以及按部门/系统(资产)/系统类型/测试类型分组统计。
    分组统计基于漏洞-资产多对多关联（JOIN vuln_assets+Asset），同一漏洞关联多资产时
    会在分组维度重复计入（按关联关系统计），total 仍为漏洞条数。
    """
    cond = _vuln_conditions_from_query(
        search=search, status=status, level=level, levels=levels, statuses=statuses,
        vul_type=vul_type, vul_types=vul_types, asset_id=asset_id, asset_ids=asset_ids,
        department=department, departments=departments,
        system_type=system_type, system_types=system_types,
        testing_plan_id=testing_plan_id, test_type=test_type, test_types=test_types,
        submit_time_from=submit_time_from, submit_time_to=submit_time_to,
        mine=mine, user=user,
    )

    total = (await session.execute(select(func.count(Vul.id)).where(*cond))).scalar_one()

    # 分组统计统一由助手查询：三处「漏洞-资产多对多 JOIN」在此收敛为同一实现
    groups = await _vuln_group_stats(session, cond)
    departments = await _asset_department_names(session)
    # 交叉表（pivot）：按 部门→系统 分行，列=等级×修复状态
    pivot = _build_pivot(await _pivot_raw_rows(session, cond), [10, 20, 30, 40])

    return {
        "total": total,
        **groups,
        "departments": departments,
        "pivot": pivot,
    }


@router.post("", response_model=VulOut)
async def create_vuln(
    body: VulIn,
    request: Request,
    user: User = Depends(require_perm("vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    data = body.model_dump()
    asset_ids = data.pop("asset_ids", [])
    await _check_plan_access(session, data.get("testing_plan_id"), user)
    if data.get("testing_plan_id") is not None:
        # 关联渗透测试工单：漏洞来源固定为「渗透测试工单」（展示层派生），不落库来源值
        data["source"] = 0
    vul = Vul(**data, submitter_id=user.id)
    vul.assets = await _fetch_assets(session, asset_ids)
    session.add(vul)
    await session.flush()
    # P1-1 SLA：按当前策略计算修复截止时间（策略变更默认只影响新漏洞）
    sla_config = await sla_service.get_config(session)
    sla_service.apply_to_vul(vul, sla_config, await sla_service.load_policies(session))
    vul_service.add_log(session, vul, user, "创建漏洞")
    # 无漏洞闭环重开：已确认「测试通过」的计划新增漏洞时自动回到「初测中」
    await plan_service.reopen_passed_plan(session, vul.testing_plan_id)
    # 复测闭环重开：工单已「复测完成」时新增未闭环漏洞，工单回退「复测中」
    await vul_service.sync_plan_retest_state(session, plan_ids=[vul.testing_plan_id])
    await plan_service.refresh_stats(session, vul.testing_plan_id)
    await session.commit()
    await session.refresh(vul)
    stats_cache.invalidate()
    await audit(session, request, "vuln_create", user, {"target": f"vulns/{vul.id}", "title": vul.title})
    await notify(request.app, session, "vuln_created",
                 title=vul.title, operator=user.realname or user.username)
    return await build_vul_out(session, vul, user)


@router.post("/batch", response_model=list[VulOut])
async def create_vulns_batch(
    body: VulBatchIn,
    request: Request,
    user: User = Depends(require_perm("vuln:submit")),
    session: AsyncSession = Depends(get_session),
):
    """同一批资产下一次提交多个漏洞。漏洞项自带的 asset_ids 与批次级 asset_ids 合并。"""
    plan_ids = {item.testing_plan_id for item in body.vulns if item.testing_plan_id is not None}
    for plan_id in plan_ids:
        await _check_plan_access(session, plan_id, user)
    vulns: list[Vul] = []
    # P1-1 SLA：批量创建共用同一份配置与策略（避免逐条查库）
    sla_config = await sla_service.get_config(session)
    sla_policies = await sla_service.load_policies(session)
    for item in body.vulns:
        data = item.model_dump()
        item_asset_ids = data.pop("asset_ids", [])
        if data.get("testing_plan_id") is not None:
            # 关联渗透测试工单：来源固定为「渗透测试工单」，不落库来源值
            data["source"] = 0
        merged_ids = list(dict.fromkeys([*body.asset_ids, *item_asset_ids]))
        vul = Vul(**data, submitter_id=user.id)
        vul.assets = await _fetch_assets(session, merged_ids)
        session.add(vul)
        await session.flush()
        sla_service.apply_to_vul(vul, sla_config, sla_policies)
        vul_service.add_log(session, vul, user, "创建漏洞", "批量提交")
        vulns.append(vul)
    for plan_id in plan_ids:
        await plan_service.reopen_passed_plan(session, plan_id)
        # 复测闭环重开：工单已「复测完成」时新增未闭环漏洞，工单回退「复测中」
        await vul_service.sync_plan_retest_state(session, plan_ids=[plan_id])
        await plan_service.refresh_stats(session, plan_id)
    await session.commit()
    for vul in vulns:
        await session.refresh(vul)
    stats_cache.invalidate()
    await audit(session, request, "vuln_create", user, {
        "op": "batch", "count": len(vulns),
        "titles": [v.title for v in vulns[:10]],
    })
    if vulns:
        await notify(request.app, session, "vuln_created",
                     title=vulns[0].title, count=len(vulns),
                     operator=user.realname or user.username)
    return [await build_vul_out(session, v, user) for v in vulns]


@router.get("/{vul_id}", response_model=VulOut)
async def get_vuln(
    vul_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    return await build_vul_out(session, vul, user)


@router.put("/{vul_id}", response_model=VulOut)
async def update_vuln(
    vul_id: int,
    body: VulUpdateIn,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    await _check_vul_edit_access(session, vul, user)
    data = body.model_dump()
    asset_ids = data.pop("asset_ids", [])
    old_plan_id = vul.testing_plan_id
    old_level = vul.level
    new_plan_id = data.pop("testing_plan_id", None)
    # 表单未传或传 null 视为保持原归属；非空且与原值不同才视为变更归属
    if new_plan_id is None:
        new_plan_id = old_plan_id
    if new_plan_id != old_plan_id:
        # 已归属工单的漏洞不允许通过基础表单摘走或改挂，只能走专门的关联/转移动作
        if old_plan_id is not None:
            raise HTTPException(400, "已关联工单的漏洞不能通过编辑表单变更所属工单")
        await _check_plan_access(session, new_plan_id, user)
        data["testing_plan_id"] = new_plan_id
    for k, v in data.items():
        setattr(vul, k, v)
    # 关联渗透测试工单：来源恒为「渗透测试工单」，不可通过编辑修改来源值
    if vul.testing_plan_id is not None:
        vul.source = 0
    vul.assets = await _fetch_assets(session, asset_ids)
    # P1-1 SLA：等级变化时按当前策略重算截止时间（与新增同一实现）
    if vul.level != old_level:
        sla_config = await sla_service.get_config(session)
        sla_service.apply_to_vul(vul, sla_config, await sla_service.load_policies(session))
    vul_service.add_log(session, vul, user, "编辑漏洞")
    # 等级或关联计划变化后重算涉及计划的统计；新关联计划若已确认无漏洞则自动重开
    await plan_service.reopen_passed_plan(session, vul.testing_plan_id)
    affected_plans = {old_plan_id, vul.testing_plan_id}
    # 关联计划变化时按工单级口径重算复测状态（已「复测完成」工单出现未闭环漏洞则回退「复测中」）
    await vul_service.sync_plan_retest_state(
        session, plan_ids=[pid for pid in affected_plans if pid is not None],
    )
    for plan_id in affected_plans:
        if plan_id is not None:
            await plan_service.refresh_stats(session, plan_id)
    await session.commit()
    await session.refresh(vul)
    stats_cache.invalidate()
    return await build_vul_out(session, vul, user)


@router.delete("/{vul_id}")
async def delete_vuln(
    vul_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """删除单个漏洞：漏洞管理员（含 `*`）可删任意漏洞，其余账号与编辑口径一致
    （工单认领者 / 提交人本人），详见 `_check_vul_delete_access`。

    幂等：漏洞不存在时同样返回删除成功。删除关联工单的漏洞后，
    按工单级口径重算复测闭环状态（与编辑/状态变更联动口径一致）。"""
    vul = await session.get(Vul, vul_id)
    if vul is None:
        return {"msg": "删除成功"}
    await _check_vul_delete_access(session, vul, user)
    title = vul.title
    plan_id = vul.testing_plan_id
    await _clean_vul_references(session, [vul_id])
    await session.delete(vul)
    await session.flush()
    await vul_service.sync_plan_retest_state(
        session, plan_ids=[plan_id] if plan_id is not None else [],
    )
    await plan_service.refresh_stats(session, plan_id)
    await session.commit()
    stats_cache.invalidate()
    await audit(session, request, "vuln_delete", user, {"target": f"vulns/{vul_id}", "title": title})
    return {"msg": "删除成功"}


@router.post("/batch-delete")
async def delete_vulns_batch(
    body: VulBatchDeleteIn,
    request: Request,
    operator: User = Depends(require_perm("vuln:manage")),
    session: AsyncSession = Depends(get_session),
):
    """批量删除漏洞，删除后重算涉及测试计划的统计与复测闭环状态。"""
    vulns = (
        await session.execute(select(Vul).where(Vul.id.in_(body.ids)))
    ).scalars().all()
    plan_ids = {v.testing_plan_id for v in vulns}
    await _clean_vul_references(session, body.ids)
    for v in vulns:
        await session.delete(v)
    await session.flush()
    # 删除漏洞可能改变工单闭环口径（全部漏洞已修复/已忽略才判复测完成），与单删/编辑同口径联动
    await vul_service.sync_plan_retest_state(
        session, plan_ids=[pid for pid in plan_ids if pid is not None],
    )
    for plan_id in plan_ids:
        await plan_service.refresh_stats(session, plan_id)
    await session.commit()
    stats_cache.invalidate()
    await audit(session, request, "vuln_delete", operator, {
        "op": "batch", "count": len(vulns), "ids": body.ids[:50],
    })
    return {"msg": "删除成功", "deleted": len(vulns)}


@router.get("/{vul_id}/transitions")
async def allowed_transitions(
    vul_id: int,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    targets = {
        s for s in VUL_TRANSITIONS.get(vul.status, set())
        if vul_service.can_transition(vul.status, s) and s != VulStatus.FIXED
    }
    if vul.status == VulStatus.RETESTING:
        # 复测中→修复中属「复测未通过」结论，必须经结论接口提交详情，不放在纯状态流转里
        targets.discard(VulStatus.FIXING)
    return [
        {"status": s, "name": VUL_STATUS[s]}
        for s in sorted(targets)
    ]


@router.post("/{vul_id}/transition", response_model=VulOut)
async def transition_vuln(
    vul_id: int,
    body: VulTransitionIn,
    request: Request,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    await _check_vul_edit_access(session, vul, user)
    if not (user_permissions(user) & {"*", "vuln:audit"}):
        raise HTTPException(403, "缺少权限: vuln:audit")
    if body.status in (VulStatus.FIXED, VulStatus.FIXING) and vul.status == VulStatus.RETESTING:
        if not (body.retest_html or "").strip():
            raise HTTPException(400, "请通过「提交复测结论」填写本轮验证详情后提交结论")
        round_ = await retest_batch_service.get_active_round(session, vul.testing_plan_id or 0)
        if round_ is None:
            raise HTTPException(400, "当前工单没有进行中的复测批次")
        conclusion = "fixed" if body.status == VulStatus.FIXED else "unfixed"
        _, plan, _ = await retest_batch_service.submit_conclusion(
            session, vul, round_id=round_.id, conclusion=conclusion,
            content_html=body.retest_html or "", content_json=body.retest_json,
            title=None, user=user,
        )
        await session.commit()
        await session.refresh(vul)
        stats_cache.invalidate()
        await audit(session, request, "vuln_retest_conclusion", user, {
            "target": f"vulns/{vul_id}", "title": vul.title,
            "round_id": round_.id, "conclusion": conclusion, "plan_id": plan.id,
        })
        await _notify_transition(request, session, user, vul, VulStatus.RETESTING, vul.status, [])
        return await build_vul_out(session, vul, user)
    old_status = vul.status
    if body.status == VulStatus.UNFIXED and (vul.status == VulStatus.FIXED or vul.is_retest):
        await retest_batch_service.reopen_to_unfixed(
            session, vul, operator=user, comment=body.comment,
        )
    else:
        await vul_service.transition(
            session, vul, body.status, user, body.comment, retest_submitted=False,
        )
    # 状态流转后双向联动报告/测试计划（全部闭环自动标记完成，回退自动重开）
    done_plans = await vul_service.sync_plan_retest_state(session, [vul.id])
    await retest_batch_service.reconcile_active_round(session, vul.testing_plan_id)
    await session.commit()
    await session.refresh(vul)
    stats_cache.invalidate()
    if body.status != old_status:
        await audit(session, request, "vuln_transition", user, {
            "target": f"vulns/{vul_id}", "title": vul.title,
            "from": VUL_STATUS.get(old_status, str(old_status)), "to": VUL_STATUS.get(body.status, str(body.status)),
        })
    await _notify_transition(request, session, user, vul, old_status, body.status, done_plans)
    return await build_vul_out(session, vul, user)


@router.post("/{vul_id}/delay", response_model=VulOut)
async def delay_vuln(
    vul_id: int,
    body: VulDelayIn,
    user: User = Depends(require_perm("vuln:manage")),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    vul.delay_days = body.delay_days
    vul.delay_reason = body.delay_reason
    vul_service.add_log(session, vul, user, "延期处理", f"延期{body.delay_days}天：{body.delay_reason}")
    await session.commit()
    await session.refresh(vul)
    return await build_vul_out(session, vul, user)


@router.get("/{vul_id}/logs", response_model=list[VulLogOut])
async def vuln_logs(
    vul_id: int,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    logs = (
        await session.execute(
            select(VulLog).where(VulLog.vul_id == vul_id).order_by(VulLog.create_time.desc())
        )
    ).scalars().all()
    # 展示名：优先用户姓名，未设置由前端回退 username（user_id 命中优先、username 兜底）
    by_id, by_name = await resolve_realnames(session, logs)
    result: list[VulLogOut] = []
    for l in logs:
        o = VulLogOut.model_validate(l)
        o.realname = by_id.get(l.user_id) or by_name.get(l.username, "")
        result.append(o)
    return result


# ---------- 复测记录（复测处理页） ----------
async def _get_retest_record(session: AsyncSession, vul_id: int, record_id: int) -> VulRetestRecord:
    record = await session.get(VulRetestRecord, record_id)
    if record is None or record.vul_id != vul_id:
        raise HTTPException(404, "复测记录不存在")
    return record


@router.get("/{vul_id}/retests", response_model=list[VulRetestRecordOut])
async def list_retest_records(
    vul_id: int,
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if await session.get(Vul, vul_id) is None:
        raise HTTPException(404, "漏洞不存在")
    records = (
        await session.execute(
            select(VulRetestRecord).where(VulRetestRecord.vul_id == vul_id)
            .order_by(VulRetestRecord.create_time, VulRetestRecord.id)
        )
    ).scalars().all()
    return records


@router.post("/{vul_id}/retests", response_model=VulRetestRecordOut)
async def create_retest_record(
    vul_id: int,
    body: VulRetestRecordIn,
    request: Request,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    from app.services.retest_batch_service import _has_audit_perm
    if not _has_audit_perm(user):
        raise HTTPException(403, "缺少权限: vuln:audit")
    await _check_vul_edit_access(session, vul, user)
    if body.status is None:
        # 未关联工单的独立漏洞允许维护纯文字归档备注（不参与状态与轮次闭环）；
        # 已关联工单的漏洞必须走批次结论，保证状态与记录一致。
        if vul.testing_plan_id is not None:
            raise HTTPException(400, "工单内漏洞请使用「提交复测结论」并选择复测结论")
        if not (body.content_html or "").strip():
            raise HTTPException(400, "请填写复测内容")
        record = VulRetestRecord(
            vul_id=vul.id, title=body.title,
            content_html=body.content_html, content_json=body.content_json,
            creator_id=user.id, username=user.username,
        )
        session.add(record)
        vul_service.add_log(session, vul, user, "新增复测备注")
        await session.flush()
        await vul_service.sync_vul_retest_html(session, vul)
        await session.commit()
        await session.refresh(record)
        return record
    if body.status not in (VulStatus.FIXED, VulStatus.FIXING):
        raise HTTPException(400, "复测结论仅支持已修复或复测未修复")
    from app.services.retest_batch_service import _has_audit_perm
    if not _has_audit_perm(user):
        raise HTTPException(403, "缺少权限: vuln:audit")
    round_ = await retest_batch_service.get_active_round(session, vul.testing_plan_id or 0)
    if round_ is None:
        raise HTTPException(400, "当前没有进行中的复测批次，请先发起复测")
    conclusion = "fixed" if body.status == VulStatus.FIXED else "unfixed"
    try:
        from pydantic import ValidationError
        from app.schemas import RetestConclusionIn as _RC

        rc = _RC(round_id=round_.id, conclusion=conclusion, content_html=body.content_html, title=body.title)
    except (ValueError, ValidationError):
        raise HTTPException(400, "选择复测结论前请先填写复测详情") from None
    record, plan, round_row = await retest_batch_service.submit_conclusion(
        session, vul, round_id=round_.id, conclusion=rc.conclusion,
        content_html=rc.content_html, content_json=body.content_json,
        title=rc.title, user=user,
    )
    _ = plan, round_row
    old_status = vul.status
    await session.commit()
    await session.refresh(record)
    stats_cache.invalidate()
    await audit(session, request, "vuln_retest_conclusion", user, {
        "target": f"vulns/{vul_id}", "round_id": record.round_id, "conclusion": conclusion,
    })
    await _notify_transition(request, session, user, vul, old_status, vul.status, [])
    return record


@router.post("/{vul_id}/retest-conclusions", response_model=VulRetestRecordOut)
async def submit_retest_conclusion(
    vul_id: int,
    body: RetestConclusionIn,
    request: Request,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    record, _plan, _round = await retest_batch_service.submit_conclusion(
        session, vul, round_id=body.round_id, conclusion=body.conclusion,
        content_html=body.content_html, content_json=None, title=body.title, user=user,
    )
    new_status = int(vul.status)
    await session.commit()
    await session.refresh(record)
    stats_cache.invalidate()
    await audit(session, request, "vuln_retest_conclusion", user, {
        "target": f"vulns/{vul_id}", "title": vul.title,
        "round_id": body.round_id, "conclusion": body.conclusion, "to": VUL_STATUS.get(new_status, ""),
    })
    await notify(
        request.app, session, "vuln_transition", title=vul.title,
        **{"from": "复测中", "to": VUL_STATUS.get(new_status, "")},
        operator=user.realname or user.username,
    )
    return record


@router.post("/{vul_id}/retest-conclusions/{record_id}/revoke", response_model=VulRetestRecordOut)
async def revoke_retest_conclusion(
    vul_id: int,
    record_id: int,
    body: RetestRevokeIn,
    request: Request,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    record, plan, round_row = await retest_batch_service.revoke_conclusion(
        session, vul, record_id, reason=body.reason, user=user,
    )
    detail = dict(session.info.pop("last_retest_revoke_detail", {}))
    detail.update({"target": f"vulns/{vul_id}", "title": vul.title, "plan_id": plan.id})
    round_no = round_row.round_no
    await session.commit()
    await session.refresh(record)
    stats_cache.invalidate()
    await audit(session, request, "vuln_retest_revoke", user, detail)
    await notify(
        request.app, session, "vuln_transition",
        title=f"{vul.title}（第 {round_no} 轮结论已撤销）",
        **{"from": VUL_STATUS.get(detail.get("from_status", 60), ""), "to": "复测中"},
        operator=user.realname or user.username,
    )
    return record


@router.put("/{vul_id}/retests/{record_id}", response_model=VulRetestRecordOut)
async def update_retest_record(
    vul_id: int,
    record_id: int,
    body: VulRetestRecordIn,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    record = await _get_retest_record(session, vul_id, record_id)
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    await _check_vul_edit_access(session, vul, user)
    if record.conclusion is not None:
        raise HTTPException(400, "批次复测结论不支持直接修改内容，请使用「撤销本次复测结论」")
    record.title = body.title
    record.content_html = body.content_html
    record.content_json = body.content_json
    await session.flush()
    await vul_service.sync_vul_retest_html(session, vul)
    await session.commit()
    await session.refresh(record)
    return record


@router.delete("/{vul_id}/retests/{record_id}")
async def delete_retest_record(
    vul_id: int,
    record_id: int,
    user: User = Depends(require_perm("vuln:audit")),
    session: AsyncSession = Depends(get_session),
):
    record = await _get_retest_record(session, vul_id, record_id)
    vul = await get_or_404(session, Vul, vul_id, "漏洞不存在")
    await _check_vul_edit_access(session, vul, user)
    if record.conclusion is not None:
        raise HTTPException(400, "批次复测结论不支持删除，请使用「撤销本次复测结论」保留痕迹")
    vul_service.add_log(session, vul, user, "删除复测记录", f"记录 #{record_id}")
    await session.delete(record)
    await session.flush()
    if vul.status == VulStatus.FIXED and vul.testing_plan_id is not None:
        remaining = await session.scalar(
            select(func.count(VulRetestRecord.id)).where(
                VulRetestRecord.vul_id == vul.id,
                VulRetestRecord.revoked_at.is_(None),
            )
        )
        if not remaining:
            vul.status = VulStatus.FIXING
            vul.fix_time = None
            vul_service.add_log(session, vul, user, "删除复测记录回退状态", f"记录 #{record_id} 已删，退回修复中")
    await vul_service.sync_vul_retest_html(session, vul)
    await retest_batch_service.reconcile_active_round(session, vul.testing_plan_id)
    if vul.testing_plan_id is not None:
        await plan_service.refresh_stats(session, vul.testing_plan_id)
    await session.commit()
    stats_cache.invalidate()
    return {"msg": "删除成功"}