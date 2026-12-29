"""报告时间点快照服务：初测报告与第 N 轮复测报告统一按快照口径读取、导出与分叉。

口径：
- 初测报告（标题不含「复测」）：快照恒为「未修复(10)」，不携带后续复测详情。
- 复测报告：
  - 所属轮次未结束（`snapshot_frozen=False` 且 `round.done_time IS NULL`）：展示本轮进行中实时进度；
    复测详情只聚合到本轮为止的记录，不混入后续轮次。
  - 所属轮次已结束（冻结）：展示 `report.retest_vul_snapshot` 固化的状态与复测详情，
    后续轮次或手动改漏洞状态不再改变本报告。
"""
import html as html_mod
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import VUL_STATUS, VulStatus
from app.models import (
    Report, TestingPlanRetestRound, Vul, VulRetestRecord,
)
from app.services import plan_service


def _render_records_html(records: list[VulRetestRecord]) -> str:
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
    return "".join(parts)


async def _lineage_round_ids(
    session: AsyncSession, round_row: TestingPlanRetestRound,
) -> tuple[set[int], datetime | None]:
    """沿 `src_report_id -> 源轮次` 回溯祖先轮次链（含本轮），避免分支报告混入平行分支记录。"""
    chain_ids: set[int] = {round_row.id}
    current: TestingPlanRetestRound | None = round_row
    visited: set[int] = {round_row.id}
    earliest_time: datetime | None = round_row.start_time
    for _ in range(50):
        if current is None or not current.src_report_id:
            break
        parent = (
            await session.execute(
                select(TestingPlanRetestRound).where(
                    TestingPlanRetestRound.plan_id == round_row.plan_id,
                    TestingPlanRetestRound.report_id == current.src_report_id,
                )
            )
        ).scalars().first()
        if parent is None or parent.id in visited:
            break
        visited.add(parent.id)
        chain_ids.add(parent.id)
        if parent.start_time and (earliest_time is None or parent.start_time < earliest_time):
            earliest_time = parent.start_time
        current = parent
    cutoff = round_row.done_time or round_row.start_time
    return chain_ids, (cutoff or earliest_time)


async def _retest_html_up_to_round(
    session: AsyncSession, plan_id: int, round_row: TestingPlanRetestRound, vul_id: int,
) -> str:
    """聚合本轮祖先链（含本轮）未撤销的复测记录，排除后续轮次及平行分支。"""
    records = list((
        await session.execute(
            select(VulRetestRecord)
            .where(VulRetestRecord.vul_id == vul_id, VulRetestRecord.revoked_at.is_(None))
            .order_by(VulRetestRecord.create_time, VulRetestRecord.id)
        )
    ).scalars().all())
    visible_ids, cutoff_time = await _lineage_round_ids(session, round_row)
    filtered = [
        r for r in records
        if r.round_id in visible_ids or (
            r.round_id is None and cutoff_time is not None and r.create_time <= cutoff_time
        )
    ]
    return _render_records_html(filtered)


async def _round_vul_ids(report: Report) -> list[int]:
    ordered: list[int] = []
    for s in sorted(report.sections, key=lambda x: x.order or 0):
        if s.vul_id and s.vul_id not in ordered:
            ordered.append(s.vul_id)
    return ordered


async def sync_report_snapshot_for_round(
    session: AsyncSession, round_row: TestingPlanRetestRound, *, freeze: bool | None = None,
) -> Report | None:
    """把轮次当前（或结束时）的快照写入对应复测报告 `retest_vul_snapshot`。"""
    report = (
        await session.execute(select(Report).where(Report.round_id == round_row.id))
    ).scalars().first()
    if report is None and round_row.report_id:
        report = await session.get(Report, round_row.report_id)
    if report is None or not plan_service.is_retest_report_title(report.title):
        return None
    if not round_row.report_id:
        round_row.report_id = report.id
    report.round_id = round_row.id

    should_freeze = (round_row.done_time is not None) if freeze is None else freeze
    if report.snapshot_frozen and round_row.done_time is not None and should_freeze:
        # 已冻结的历史快照不因后续重算而改变（除非快照为空需补齐）
        if report.retest_vul_snapshot:
            return report

    target_ids = set(round_row.target_vul_ids or [])
    vul_ids = await _round_vul_ids(report)
    all_vul_ids = list(dict.fromkeys(vul_ids + [vid for vid in target_ids if vid not in vul_ids]))
    vuls = list((
        await session.execute(select(Vul).where(Vul.id.in_(all_vul_ids)))
    ).scalars().all()) if all_vul_ids else []
    by_id = {v.id: v for v in vuls}

    prev_snapshot = dict(report.retest_vul_snapshot or {})
    new_snapshot: dict[str, dict] = {}
    for vid in vul_ids:
        vul = by_id.get(vid)
        if vul is None:
            continue
        if should_freeze or vid in target_ids or str(vid) not in prev_snapshot:
            status = int(vul.status)
            is_retest = bool(vul.is_retest)
            retest_html = (
                await _retest_html_up_to_round(session, round_row.plan_id, round_row, vid)
                or (
                    "" if round_row.round_no == 1
                    else (prev_snapshot.get(str(vid), {}).get("retest_html") or vul.retest_html or "")
                )
            )
            fix_time = vul.fix_time.isoformat() if vul.fix_time else None
        else:
            old = prev_snapshot[str(vid)]
            status = int(old.get("status", vul.status))
            is_retest = bool(old.get("is_retest", vul.is_retest))
            retest_html = old.get("retest_html") or ""
            fix_time = old.get("fix_time")
        new_snapshot[str(vid)] = {
            "status": status, "is_retest": is_retest,
            "retest_html": retest_html, "retest_json": None, "fix_time": fix_time,
        }
    report.retest_vul_snapshot = new_snapshot
    report.snapshot_frozen = should_freeze
    await session.flush()
    return report


async def build_report_vuln_view(
    session: AsyncSession, report: Report,
) -> tuple[list[dict], dict]:
    """统一报告视角漏洞视图，供 `/reports/{id}/vuln-states` 与 Word 导出共同使用。"""
    sections = sorted(report.sections, key=lambda s: s.order or 0)
    vul_ids = [s.vul_id for s in sections if s.vul_id]
    vuls = list((
        await session.execute(select(Vul).where(Vul.id.in_(vul_ids)))
    ).scalars().all()) if vul_ids else []
    by_id = {v.id: v for v in vuls}

    round_row = await session.get(TestingPlanRetestRound, report.round_id) if report.round_id else None
    is_retest = plan_service.is_retest_report_title(report.title)
    frozen = bool(is_retest and report.snapshot_frozen and report.retest_vul_snapshot is not None)
    if is_retest and round_row is not None and round_row.done_time is not None and not frozen:
        await sync_report_snapshot_for_round(session, round_row, freeze=True)
        await session.refresh(report, attribute_names=["retest_vul_snapshot", "snapshot_frozen"])
        frozen = True
        snapshot = report.retest_vul_snapshot or {}
    else:
        snapshot = report.retest_vul_snapshot or {}

    meta = {
        "is_retest": is_retest,
        "snapshot_frozen": frozen if is_retest else True,
        "round_id": round_row.id if round_row else None,
        "round_no": round_row.round_no if round_row else 0,
        "is_branch": bool(round_row.is_branch) if round_row else False,
        "retest_state": ("done" if frozen else "ongoing") if is_retest else "none",
    }

    rows: list[dict] = []
    for s in sections:
        if not s.vul_id:
            continue
        vul = by_id.get(s.vul_id)
        if vul is None:
            continue
        if not is_retest:
            rows.append({
                "vul_id": vul.id, "title": s.title or vul.title,
                "status": int(VulStatus.UNFIXED), "level": vul.level,
                "vul_type": vul.vul_type, "layer": vul.layer,
                "is_retest": False, "retest_html": "",
                "fix_time": None, "snapshot_frozen": True,
            })
        elif frozen and str(vul.id) in snapshot:
            snap = snapshot[str(vul.id)]
            rows.append({
                "vul_id": vul.id, "title": s.title or vul.title,
                "status": int(snap.get("status", vul.status)),
                "level": vul.level, "vul_type": vul.vul_type, "layer": vul.layer,
                "is_retest": bool(snap.get("is_retest", False)),
                "retest_html": snap.get("retest_html") or "",
                "fix_time": snap.get("fix_time"),
                "snapshot_frozen": True,
            })
        else:
            rows.append({
                "vul_id": vul.id, "title": s.title or vul.title,
                "status": int(vul.status), "level": vul.level,
                "vul_type": vul.vul_type, "layer": vul.layer,
                "is_retest": bool(vul.is_retest), "retest_html": vul.retest_html or "",
                "fix_time": vul.fix_time.isoformat() if vul.fix_time else None,
                "snapshot_frozen": False,
            })
    for r in rows:
        if not is_retest:
            r["display_status_label"] = "未修复"
        elif r["status"] == VulStatus.FIXING and r["is_retest"]:
            r["display_status_label"] = "复测未通过"
        else:
            r["display_status_label"] = VUL_STATUS.get(r["status"], str(r["status"]))
    return rows, meta


async def build_source_baseline_candidates(
    session: AsyncSession, src_report: Report,
) -> list[dict]:
    """分叉弹窗候选：以源报告快照为基准列出漏洞，并附带当前实时状态对照。"""
    rows, _meta = await build_report_vuln_view(session, src_report)
    ids = [r["vul_id"] for r in rows]
    live_rows = list((
        await session.execute(select(Vul.id, Vul.status).where(Vul.id.in_(ids)))
    ).all()) if ids else []
    live_map = {vid: st for vid, st in live_rows}
    return [
        {
            "vul_id": r["vul_id"],
            "title": r["title"],
            "baseline_status": r["status"],
            "baseline_status_label": r["display_status_label"],
            "baseline_is_retest": r["is_retest"],
            "live_status": int(live_map.get(r["vul_id"], r["status"])),
        }
        for r in rows
    ]