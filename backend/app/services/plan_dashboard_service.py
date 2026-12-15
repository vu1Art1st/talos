"""工单看板聚合：按工单提起时间生成趋势桶、构成、结构与数据质量指标。"""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import erf, sqrt
import re

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NonpenPlan, TestingPlan
from app.schemas import PlanDashboardBucket, PlanDashboardOut, PlanDashboardSeries

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DAY_SIGMA = 7
_DAY_EDGE = 14
_MAX_SERIES = 6
_UNFILLED = "未填写"
_OTHER = "其他"


@dataclass(frozen=True)
class _Record:
    day: date
    test_type: str
    department: str
    linked: bool
    count: int


@dataclass
class _Bucket:
    key: str
    label: str
    start: date
    end: date
    partial: bool
    total: float = 0.0
    counts: dict[str, float] = field(default_factory=dict)


def _parse_date(value: str | None) -> date | None:
    text = (value or "").strip()
    if not _DATE_RE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_query_date(value: str, label: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    parsed = _parse_date(text)
    if parsed is None:
        raise HTTPException(400, f"{label}格式错误，需为 YYYY-MM-DD")
    return parsed


def _normalize_label(value: str | None) -> str:
    text = (value or "").strip()
    return text or _UNFILLED


def _row_key(row) -> tuple[str, str, str]:
    ticket_time, test_type, department = row[:3]
    return (ticket_time or "", test_type or "", department or "")


async def _aggregate_counts(
    session: AsyncSession,
) -> tuple[dict[tuple[str, str, str], int], dict[tuple[str, str, str], int]]:
    total_rows = (
        await session.execute(
            select(
                TestingPlan.ticket_time,
                TestingPlan.test_type,
                TestingPlan.department,
                func.count(TestingPlan.id),
            ).group_by(TestingPlan.ticket_time, TestingPlan.test_type, TestingPlan.department)
        )
    ).all()
    linked_plan_ids = (
        select(NonpenPlan.testing_plan_id.label("plan_id"))
        .where(NonpenPlan.testing_plan_id.is_not(None))
        .distinct()
        .subquery()
    )
    linked_rows = (
        await session.execute(
            select(
                TestingPlan.ticket_time,
                TestingPlan.test_type,
                TestingPlan.department,
                func.count(TestingPlan.id),
            )
            .join(linked_plan_ids, linked_plan_ids.c.plan_id == TestingPlan.id)
            .group_by(TestingPlan.ticket_time, TestingPlan.test_type, TestingPlan.department)
        )
    ).all()
    total_map: dict[tuple[str, str, str], int] = defaultdict(int)
    linked_map: dict[tuple[str, str, str], int] = defaultdict(int)
    for row in total_rows:
        total_map[_row_key(row)] += int(row[3])
    for row in linked_rows:
        linked_map[_row_key(row)] += int(row[3])
    return dict(total_map), dict(linked_map)


async def _count_excluded_nonpen(session: AsyncSession) -> int:
    """独立漏扫/基线工单不纳入看板；计数用于元信息说明。"""
    stmt = select(func.count(NonpenPlan.id)).where(NonpenPlan.testing_plan_id.is_(None))
    return int((await session.execute(stmt)).scalar_one())


def _split_records(
    total_map: dict[tuple[str, str, str], int],
    linked_map: dict[tuple[str, str, str], int],
    *,
    department: str,
    test_type: str,
    kind: str,
) -> tuple[list[_Record], int]:
    department_filter = (department or "").strip()
    test_type_filter = (test_type or "").strip()
    records: list[_Record] = []
    skipped = 0
    for key, total_count in total_map.items():
        raw_date, raw_type, raw_department = key
        type_label = _normalize_label(raw_type)
        department_label = _normalize_label(raw_department)
        if department_filter and department_label != department_filter:
            continue
        if test_type_filter and type_label != test_type_filter:
            continue
        linked_count = min(total_count, linked_map.get(key, 0))
        parts = ((False, total_count - linked_count), (True, linked_count))
        day = _parse_date(raw_date)
        for is_linked, count in parts:
            if count <= 0 or (kind == "only" and is_linked) or (kind == "linked" and not is_linked):
                continue
            if day is None:
                skipped += count
                continue
            records.append(_Record(day, type_label, department_label, is_linked, count))
    return records, skipped


def _filter_records(
    records: list[_Record], date_from: date | None, date_to: date | None,
) -> list[_Record]:
    return [
        record for record in records
        if (date_from is None or record.day >= date_from)
        and (date_to is None or record.day <= date_to)
    ]


def _series_for(records: list[_Record], dimension: str) -> list[PlanDashboardSeries]:
    totals: dict[str, int] = defaultdict(int)
    for record in records:
        name = record.test_type if dimension == "test_type" else record.department
        totals[name] += record.count
    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) <= _MAX_SERIES:
        return [PlanDashboardSeries(name=name, total=total) for name, total in ranked]
    other_total = totals.pop(_OTHER, 0)
    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    head = ranked[:_MAX_SERIES]
    other_total += sum(total for _, total in ranked[_MAX_SERIES:])
    series = [PlanDashboardSeries(name=name, total=total) for name, total in head]
    series.append(PlanDashboardSeries(name=_OTHER, total=other_total, is_other=True))
    return series


def _next_month(start: date) -> date:
    if start.month == 12:
        return date(start.year + 1, 1, 1)
    return date(start.year, start.month + 1, 1)


def _month_buckets(min_day: date, max_day: date) -> list[_Bucket]:
    buckets: list[_Bucket] = []
    cursor = min_day.replace(day=1)
    last = max_day.replace(day=1)
    while cursor <= last:
        end = _next_month(cursor)
        key = f"{cursor.year:04d}-{cursor.month:02d}"
        partial = cursor < min_day or end - timedelta(days=1) > max_day
        buckets.append(_Bucket(key, key, cursor, end, partial))
        cursor = end
    return buckets


def _week_buckets(min_day: date, max_day: date) -> list[_Bucket]:
    buckets: list[_Bucket] = []
    cursor = min_day - timedelta(days=min_day.weekday())
    last = max_day - timedelta(days=max_day.weekday())
    while cursor <= last:
        end = cursor + timedelta(days=7)
        key = cursor.isoformat()
        label = f"{cursor.month:02d}-{cursor.day:02d}"
        partial = cursor < min_day or end - timedelta(days=1) > max_day
        buckets.append(_Bucket(key, label, cursor, end, partial))
        cursor = end
    return buckets


def _day_buckets(min_day: date, max_day: date, calc: str) -> list[_Bucket]:
    buckets: list[_Bucket] = []
    cursor = min_day
    while cursor <= max_day:
        end = cursor + timedelta(days=1)
        key = cursor.isoformat()
        label = f"{cursor.month:02d}-{cursor.day:02d}"
        partial = calc == "smooth" and (
            (cursor - min_day).days < _DAY_EDGE or (max_day - cursor).days < _DAY_EDGE
        )
        buckets.append(_Bucket(key, label, cursor, end, partial))
        cursor = end
    return buckets


def _bucket_ranges(
    min_day: date, max_day: date, granularity: str, calc: str,
) -> list[_Bucket]:
    if granularity == "week":
        return _week_buckets(min_day, max_day)
    if granularity == "day":
        return _day_buckets(min_day, max_day, calc)
    return _month_buckets(min_day, max_day)


def _known_series(series: list[PlanDashboardSeries]) -> set[str]:
    return {item.name for item in series if not item.is_other}


def _series_name(record: _Record, dimension: str, known: set[str]) -> str:
    name = record.test_type if dimension == "test_type" else record.department
    return name if name in known else _OTHER


def _fill_actual(
    buckets: list[_Bucket],
    records: list[_Record],
    dimension: str,
    series: list[PlanDashboardSeries],
) -> None:
    starts = [bucket.start for bucket in buckets]
    known = _known_series(series)
    for record in records:
        index = bisect_right(starts, record.day) - 1
        if index < 0 or record.day >= buckets[index].end:
            continue
        name = _series_name(record, dimension, known)
        bucket = buckets[index]
        bucket.counts[name] = bucket.counts.get(name, 0.0) + record.count
        bucket.total += record.count


def _norm_cdf(value: float) -> float:
    return 0.5 * (1.0 + erf(value / sqrt(2.0)))


def _fill_smooth(
    buckets: list[_Bucket],
    records: list[_Record],
    dimension: str,
    series: list[PlanDashboardSeries],
) -> None:
    known = _known_series(series)
    for record in records:
        weights = []
        for bucket in buckets:
            z1 = (bucket.start - record.day).days / _DAY_SIGMA
            z2 = (bucket.end - record.day).days / _DAY_SIGMA
            weights.append(max(0.0, _norm_cdf(z2) - _norm_cdf(z1)))
        weight_sum = sum(weights)
        if weight_sum <= 0:
            continue
        name = _series_name(record, dimension, known)
        for bucket, weight in zip(buckets, weights, strict=True):
            if weight <= 0:
                continue
            value = record.count * weight / weight_sum
            bucket.counts[name] = bucket.counts.get(name, 0.0) + value
            bucket.total += value


def _finalize_buckets(buckets: list[_Bucket]) -> list[PlanDashboardBucket]:
    result: list[PlanDashboardBucket] = []
    for bucket in buckets:
        counts = {
            name: round(value, 6)
            for name, value in bucket.counts.items()
            if value > 1e-9
        }
        result.append(
            PlanDashboardBucket(
                key=bucket.key,
                label=bucket.label,
                start=bucket.start.isoformat(),
                end=bucket.end.isoformat(),
                partial=bucket.partial,
                total=round(sum(counts.values()), 6),
                counts=counts,
            )
        )
    return result


def _bucket_stats(
    buckets: list[PlanDashboardBucket], granularity: str, calc: str,
) -> tuple[int, float | None, float | None, float | None]:
    complete = [bucket for bucket in buckets if not bucket.partial]
    if not complete:
        return 0, None, None, None
    values = [bucket.total for bucket in complete]
    mean = sum(values) / len(values)
    if calc == "smooth" or granularity == "day":
        sigma = sqrt(sum((value - mean) ** 2 for value in values) / len(values))
    else:
        sigma = sqrt(max(mean, 1e-6))
    return (
        len(complete),
        round(mean, 6),
        round(max(0.0, mean - 2 * sigma), 6),
        round(mean + 2 * sigma, 6),
    )


def _peak(buckets: list[PlanDashboardBucket]) -> tuple[str | None, float | None]:
    if not buckets:
        return None, None
    complete = [bucket for bucket in buckets if not bucket.partial]
    pool = complete or buckets
    peak = pool[0]
    for bucket in pool[1:]:
        if bucket.total > peak.total:
            peak = bucket
    return peak.label, peak.total


def _record_totals(records: list[_Record]) -> tuple[int, int, int, int]:
    total = sum(record.count for record in records)
    linked = sum(record.count for record in records if record.linked)
    missing = sum(record.count for record in records if record.test_type == _UNFILLED)
    return total, total - linked, linked, missing


def _recent_30d(records: list[_Record]) -> int:
    if not records:
        return 0
    latest = max(record.day for record in records)
    since = latest - timedelta(days=29)
    return sum(record.count for record in records if record.day >= since)


def _empty_out(
    *,
    granularity: str,
    dimension: str,
    calc: str,
    range_from: str,
    range_to: str,
    skipped: int,
    excluded_nonpen: int,
) -> PlanDashboardOut:
    return PlanDashboardOut(
        granularity=granularity,
        dimension=dimension,
        calc=calc,
        range_from=range_from,
        range_to=range_to,
        series=[],
        buckets=[],
        total=0,
        complete_periods=0,
        mean=None,
        baseline_low=None,
        baseline_high=None,
        peak_label=None,
        peak_total=None,
        recent_30d=0,
        only_penetration=0,
        linked_nonpen=0,
        missing_test_type=0,
        skipped=skipped,
        excluded_nonpen=excluded_nonpen,
    )


async def compute_plan_dashboard(
    session: AsyncSession,
    *,
    date_from: str = "",
    date_to: str = "",
    granularity: str = "month",
    dimension: str = "test_type",
    department: str = "",
    test_type: str = "",
    kind: str = "all",
    calc: str = "actual",
) -> PlanDashboardOut:
    from_day = _parse_query_date(date_from, "开始日期")
    to_day = _parse_query_date(date_to, "结束日期")
    if from_day is not None and to_day is not None and from_day > to_day:
        raise HTTPException(400, "开始日期不能晚于结束日期")
    total_map, linked_map = await _aggregate_counts(session)
    excluded_nonpen = await _count_excluded_nonpen(session)
    records, skipped = _split_records(
        total_map, linked_map, department=department, test_type=test_type, kind=kind,
    )
    records = _filter_records(records, from_day, to_day)
    if not records:
        return _empty_out(
            granularity=granularity,
            dimension=dimension,
            calc=calc,
            range_from=from_day.isoformat() if from_day else "",
            range_to=to_day.isoformat() if to_day else "",
            skipped=skipped,
            excluded_nonpen=excluded_nonpen,
        )

    series = _series_for(records, dimension)
    min_day = min(record.day for record in records)
    max_day = max(record.day for record in records)
    buckets = _bucket_ranges(min_day, max_day, granularity, calc)
    if calc == "smooth":
        _fill_smooth(buckets, records, dimension, series)
    else:
        _fill_actual(buckets, records, dimension, series)
    out_buckets = _finalize_buckets(buckets)
    complete_periods, mean, baseline_low, baseline_high = _bucket_stats(
        out_buckets, granularity, calc,
    )
    peak_label, peak_total = _peak(out_buckets)
    total, only_penetration, linked_nonpen, missing_test_type = _record_totals(records)
    return PlanDashboardOut(
        granularity=granularity,
        dimension=dimension,
        calc=calc,
        range_from=min_day.isoformat(),
        range_to=max_day.isoformat(),
        series=series,
        buckets=out_buckets,
        total=total,
        complete_periods=complete_periods,
        mean=mean,
        baseline_low=baseline_low,
        baseline_high=baseline_high,
        peak_label=peak_label,
        peak_total=peak_total,
        recent_30d=_recent_30d(records),
        only_penetration=only_penetration,
        linked_nonpen=linked_nonpen,
        missing_test_type=missing_test_type,
        skipped=skipped,
        excluded_nonpen=excluded_nonpen,
    )
