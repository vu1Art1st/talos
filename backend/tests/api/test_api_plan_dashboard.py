"""工单看板 API 聚合口径测试（按专属部门隔离共享测试库）。"""
from httpx import AsyncClient
import pytest


async def _create_plan(
    client: AsyncClient,
    auth: dict,
    *,
    system_name: str,
    department: str,
    ticket_time: str,
    test_type: str = "",
    receive_time: str = "",
    linked: bool = False,
) -> dict:
    body: dict = {
        "system_name": system_name,
        "department": department,
        "ticket_time": ticket_time,
        "test_type": test_type,
        "receive_time": receive_time,
    }
    if linked:
        body.update(create_nonpen=True, nonpen_test_items=["baseline"])
    resp = await client.post("/api/v1/testing-plans", headers=auth, json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _dashboard(client: AsyncClient, auth: dict, **params) -> dict:
    resp = await client.get(
        "/api/v1/testing-plans/dashboard", headers=auth, params=params,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_plan_dashboard_week_partial_and_date_boundaries(
    client: AsyncClient, auth: dict,
):
    dept = "看板周桶专用部门"
    for index, ticket_time in enumerate(
        ("2026-01-07", "2026-01-13", "2026-01-14", "2026-01-19", "2026-01-24"),
        start=1,
    ):
        await _create_plan(
            client, auth,
            system_name=f"周桶系统-{index}",
            department=dept,
            ticket_time=ticket_time,
            test_type="系统变更",
        )
    await _create_plan(
        client, auth,
        system_name="周桶系统-空日期",
        department=dept,
        ticket_time="",
        test_type="系统变更",
    )
    await _create_plan(
        client, auth,
        system_name="周桶系统-非法日期",
        department=dept,
        ticket_time="2026/01/10",
        test_type="系统变更",
    )

    data = await _dashboard(
        client, auth,
        department=dept,
        granularity="week",
        dimension="test_type",
        calc="actual",
    )
    assert data["range_from"] == "2026-01-07"
    assert data["range_to"] == "2026-01-24"
    assert data["total"] == 5
    assert data["skipped"] == 2
    assert [bucket["key"] for bucket in data["buckets"]] == [
        "2026-01-05", "2026-01-12", "2026-01-19",
    ]
    assert [bucket["partial"] for bucket in data["buckets"]] == [True, False, True]
    assert [bucket["total"] for bucket in data["buckets"]] == [1, 2, 2]
    assert data["complete_periods"] == 1
    assert data["mean"] == 2
    assert data["baseline_low"] == 0
    assert data["baseline_high"] == 4.828427

    filtered = await _dashboard(
        client, auth,
        department=dept,
        granularity="week",
        dimension="test_type",
        date_from="2026-01-13",
        date_to="2026-01-19",
    )
    assert filtered["range_from"] == "2026-01-13"
    assert filtered["range_to"] == "2026-01-19"
    assert filtered["total"] == 3
    assert [bucket["total"] for bucket in filtered["buckets"]] == [2, 1]
    assert all(bucket["partial"] for bucket in filtered["buckets"])

    bad = await client.get(
        "/api/v1/testing-plans/dashboard",
        headers=auth,
        params={"department": dept, "date_from": "2026-02-30"},
    )
    assert bad.status_code == 400
    reversed_range = await client.get(
        "/api/v1/testing-plans/dashboard",
        headers=auth,
        params={"department": dept, "date_from": "2026-02-02", "date_to": "2026-02-01"},
    )
    assert reversed_range.status_code == 400


async def test_plan_dashboard_linked_nonpen_and_structure_filters(
    client: AsyncClient, auth: dict,
):
    dept = "看板结构专用部门"
    await _create_plan(
        client, auth,
        system_name="结构系统-联动A",
        department=dept,
        ticket_time="2026-02-02",
        test_type="系统变更",
        receive_time="2026-02-02",
        linked=True,
    )
    await _create_plan(
        client, auth,
        system_name="结构系统-仅渗透",
        department=dept,
        ticket_time="2026-02-03",
        test_type="",
    )
    await _create_plan(
        client, auth,
        system_name="结构系统-联动B",
        department=dept,
        ticket_time="2026-02-04",
        test_type="加电上线",
        receive_time="2026-02-04",
        linked=True,
    )
    pure = await client.post(
        "/api/v1/nonpen-plans",
        headers=auth,
        json={
            "system_name": "纯漏扫系统",
            "department": dept,
            "test_type": "系统变更",
            "ticket_time": "2026-02-02",
            "receive_time": "2026-02-02",
            "test_items": ["baseline"],
        },
    )
    assert pure.status_code == 200, pure.text

    data = await _dashboard(
        client, auth,
        department=dept,
        granularity="month",
        dimension="test_type",
    )
    assert data["total"] == 3
    assert data["linked_nonpen"] == 2
    assert data["only_penetration"] == 1
    assert data["missing_test_type"] == 1
    assert data["excluded_nonpen"] >= 1
    assert {item["name"]: item["total"] for item in data["series"]} == {
        "系统变更": 1,
        "未填写": 1,
        "加电上线": 1,
    }

    only = await _dashboard(
        client, auth, department=dept, granularity="month", kind="only",
    )
    assert (only["total"], only["only_penetration"], only["linked_nonpen"]) == (1, 1, 0)
    linked = await _dashboard(
        client, auth, department=dept, granularity="month", kind="linked",
    )
    assert (linked["total"], linked["only_penetration"], linked["linked_nonpen"]) == (2, 0, 2)

    missing = await _dashboard(
        client, auth,
        department=dept,
        granularity="month",
        test_type="未填写",
    )
    assert missing["total"] == 1
    assert missing["missing_test_type"] == 1
    system_change = await _dashboard(
        client, auth,
        department=dept,
        granularity="month",
        test_type="系统变更",
    )
    assert system_change["total"] == 1


async def test_plan_dashboard_smooth_conserves_total_and_marks_day_edges(
    client: AsyncClient, auth: dict,
):
    dept = "看板平滑专用部门"
    for index, ticket_time in enumerate(("2026-01-01", "2026-01-20", "2026-02-15"), start=1):
        await _create_plan(
            client, auth,
            system_name=f"平滑系统-{index}",
            department=dept,
            ticket_time=ticket_time,
            test_type="系统变更",
        )

    smooth = await _dashboard(
        client, auth,
        department=dept,
        granularity="day",
        dimension="test_type",
        calc="smooth",
    )
    assert smooth["total"] == 3
    assert sum(bucket["total"] for bucket in smooth["buckets"]) == pytest.approx(3, abs=1e-5)
    series_total = smooth["series"][0]["total"]
    bucket_series_total = sum(
        bucket["counts"].get("系统变更", 0) for bucket in smooth["buckets"]
    )
    assert bucket_series_total == pytest.approx(series_total, abs=1e-5)
    assert smooth["buckets"][0]["partial"] is True
    assert smooth["buckets"][-1]["partial"] is True
    assert smooth["buckets"][14]["partial"] is False
    assert smooth["buckets"][-15]["partial"] is False
    assert smooth["recent_30d"] == 2

    actual = await _dashboard(
        client, auth,
        department=dept,
        granularity="day",
        dimension="test_type",
        calc="actual",
    )
    assert all(not bucket["partial"] for bucket in actual["buckets"])
    assert sum(bucket["total"] for bucket in actual["buckets"]) == 3
