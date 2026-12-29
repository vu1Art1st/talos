"""API 集成测试：复测链路。

复测链路：工单级复测完成判定、无更新拦截、轮次记录与回退、复测记录同步到漏洞、漏
洞状态守卫、二轮复测必须新增记录。

原 tests/test_api.py（4626 行单体）按领域拆分而来：用例源码逐字未改，
仅按领域重新归位；共享夹具见 tests/conftest.py，共享 helper 见 tests/api/_helpers.py。
"""
import re
import pytest
from httpx import AsyncClient

from _helpers import _get_plan, _user_with_perms

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_retest_keeps_fixed_vuln_status(client: AsyncClient, auth: dict):
    """发起复测仅对未修复漏洞生效：已修复(60)漏洞保持原状态，不重新进入复测中。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "复测筛选测试工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    resp = await client.post("/api/v1/assets", headers=auth, json={"name": "复测筛选测试系统"})
    asset_id = resp.json()["id"]
    resp = await client.post(
        "/api/v1/vulns/batch", headers=auth,
        json={
            "asset_ids": [asset_id],
            "vulns": [
                {"title": "筛选漏洞A", "level": 20, "testing_plan_id": plan_id},
                {"title": "筛选漏洞B", "level": 30, "testing_plan_id": plan_id},
            ],
        },
    )
    vul_a, vul_b = [v["id"] for v in resp.json()]

    # 生成报告 → 修复中(50)；首次发起复测 → 复测中(55)
    resp = await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "复测筛选报告", "vul_ids": [vul_a, vul_b], "testing_plan_id": plan_id},
    )
    assert resp.status_code == 200, resp.text
    report_id = resp.json()["id"]
    resp = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert resp.status_code == 200, resp.text

    # A 已修复（携带复测详情）
    resp = await client.post(
        f"/api/v1/vulns/{vul_a}/transition", headers=auth,
        json={"status": 60, "retest_html": "<p>复测通过</p>"},
    )
    assert resp.status_code == 200
    assert (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()["status"] == 60

    # 再次发起复测：已有进行中轮次时不新建轮次，返回既有复测报告；已修复 A 保持 60
    rounds_before = (await _get_plan(client, auth, plan_id))["retest_round_count"]
    resp = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    assert (await _get_plan(client, auth, plan_id))["retest_round_count"] == rounds_before
    assert (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()["status"] == 60
    assert (await client.get(f"/api/v1/vulns/{vul_b}", headers=auth)).json()["status"] == 55

    # 全部漏洞已修复后再次发起复测：不生成新复测报告，漏洞保持已修复
    resp = await client.post(
        f"/api/v1/vulns/{vul_b}/transition", headers=auth,
        json={"status": 60, "retest_html": "<p>复测通过</p>"},
    )
    assert resp.status_code == 200
    resp = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert resp.status_code == 400, resp.text
    assert "没有可进入复测的漏洞" in resp.json()["detail"]
    assert (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()["status"] == 60
    assert (await client.get(f"/api/v1/vulns/{vul_b}", headers=auth)).json()["status"] == 60

async def test_retest_blocked_without_update(client: AsyncClient, auth: dict):
    """复测报告生成防重：漏洞状态/内容未更新时再次发起复测被阻止（不新增报告、不增加轮次）；
    状态有更新后允许再次发起复测，同日标题重复自动追加 -1 后缀。"""
    resp = await client.post(
        "/api/v1/testing-plans", headers=auth,
        json={"system_name": "复测防重系统", "test_type": "渗透测试"},
    )
    assert resp.status_code == 200, resp.text
    plan_id = resp.json()["id"]
    resp = await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    assert resp.status_code == 200, resp.text
    resp = await client.post("/api/v1/assets", headers=auth, json={"name": "复测防重资产"})
    asset_id = resp.json()["id"]
    resp = await client.post(
        "/api/v1/vulns/batch", headers=auth,
        json={"asset_ids": [asset_id], "vulns": [
            {"title": "防重漏洞A", "level": 20, "testing_plan_id": plan_id},
            {"title": "防重漏洞B", "level": 30, "testing_plan_id": plan_id},
        ]},
    )
    assert resp.status_code == 200, resp.text
    vul_a, vul_b = [v["id"] for v in resp.json()]

    # 生成初测报告 → 漏洞进入修复中(50)
    resp = await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "防重系统渗透测试报告", "vul_ids": [vul_a, vul_b], "testing_plan_id": plan_id},
    )
    assert resp.status_code == 200, resp.text
    src_report = resp.json()["id"]

    # 第一次发起复测 → 生成复测报告 R1，漏洞进入复测中(55)
    resp = await client.post(f"/api/v1/reports/{src_report}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    r1_id = resp.json()["id"]
    assert (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()["status"] == 55

    # 进行中轮次未变化再次发起复测 → 幂等返回既有复测报告，不新增报告、不增加轮次
    resp = await client.post(f"/api/v1/reports/{src_report}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == r1_id
    plan = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    assert len(plan["reports"]) == 2
    assert plan["retest_round_count"] == 1

    # 处理复测：A 已修复、B 未处理时本轮未结束，不允许再次发起复测
    resp = await client.post(
        f"/api/v1/vulns/{vul_a}/transition", headers=auth,
        json={"status": 60, "retest_html": "<p>复测通过</p>"},
    )
    assert resp.status_code == 200
    resp = await client.post(f"/api/v1/reports/{src_report}/retest", headers=auth)
    assert resp.status_code == 200, resp.text  # 幂等返回当前批次复测报告
    assert resp.json()["id"] == r1_id
    assert (await _get_plan(client, auth, plan_id))["retest_round_count"] == 1

    # B 提交复测未通过结论 → 本轮全部形成结论（一轮通过、一轮未通过）→ 本轮结束（65）
    resp = await client.post(
        f"/api/v1/vulns/{vul_b}/transition", headers=auth,
        json={"status": 50, "retest_html": "<p>复测仍存在</p>"},
    )
    assert resp.status_code == 200, resp.text
    assert (await _get_plan(client, auth, plan_id))["status"] == 65

    # 上一轮已结束且本轮复测未通过：再次发起复测开启新一轮
    resp = await client.post(f"/api/v1/reports/{src_report}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    r2_id = resp.json()["id"]
    assert r2_id != r1_id
    # 同日标题重复 → 自动追加 -1 后缀
    assert resp.json()["title"].endswith("-1")

    # 最终：1 初测报告 + 2 复测报告；复测轮数 2
    plan = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    assert len(plan["reports"]) == 3
    assert plan["retest_round_count"] == 2

async def test_retest_round_tracking(client: AsyncClient, auth: dict):
    """复测轮次统计：禁止手动改状态隐式开轮、批次发起开轮、有进行中轮次不重复开轮、闭环打完成点。"""
    resp = await client.post(
        "/api/v1/testing-plans", headers=auth,
        json={"system_name": "轮次系统", "department": "轮次部门"},
    )
    plan_id = resp.json()["id"]
    assert resp.json()["retest_round_count"] == 0
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)

    plan = await _get_plan(client, auth, plan_id)
    body = {k: plan[k] for k in (
        "system_name", "test_type", "department", "receive_time", "first_test_done_time",
        "status", "retest_notice_time", "retest_done_time",
        "stat_critical", "stat_high", "stat_medium", "stat_low", "target_urls", "detail",
    )}

    # 初测完成 → 手动直接改状态到复测中被拒绝（严格批次化）
    resp = await client.put(
        f"/api/v1/testing-plans/{plan_id}", headers=auth, json={**body, "status": 30},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.put(
        f"/api/v1/testing-plans/{plan_id}", headers=auth, json={**body, "status": 50},
    )
    assert resp.status_code == 400, resp.text
    assert (await _get_plan(client, auth, plan_id))["retest_round_count"] == 0

    # 报告实际发起复测：结束上一轮并强制开新轮
    resp = await client.post("/api/v1/assets", headers=auth, json={"name": "轮次资产"})
    asset_id = resp.json()["id"]
    resp = await client.post(
        "/api/v1/vulns/batch", headers=auth,
        json={
            "asset_ids": [asset_id],
            "vulns": [
                {"title": "轮次漏洞A", "level": 20, "testing_plan_id": plan_id},
                {"title": "轮次漏洞B", "level": 30, "testing_plan_id": plan_id},
            ],
        },
    )
    vul_a, vul_b = [v["id"] for v in resp.json()]
    resp = await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "轮次报告", "vul_ids": [vul_a, vul_b], "testing_plan_id": plan_id},
    )
    report_id = resp.json()["id"]
    resp = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    plan = await _get_plan(client, auth, plan_id)
    assert plan["retest_round_count"] == 1
    rounds = plan["retest_rounds"]
    assert rounds[0]["round_no"] == 1 and rounds[0]["done_time"] is None
    assert "轮次报告" in rounds[0]["source"]

    # 进行中轮次内重复发起：幂等返回当前轮复测报告，不新增强制轮次
    resp = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert resp.status_code == 200, resp.text
    plan = await _get_plan(client, auth, plan_id)
    assert plan["retest_round_count"] == 1

    # 部分闭环后想开启下一批：因上一轮仍有未处理目标，返回 409，不强行挤掉进行中轮次
    await client.post(
        f"/api/v1/vulns/{vul_a}/transition", headers=auth,
        json={"status": 60, "retest_html": "<p>复测通过</p>"},
    )
    # 未通过结论计入未闭环：A 修复、B 复测未通过 → 本轮结束且仍有未闭环，整单进入复测未通过(65)
    b_res = await client.post(
        f"/api/v1/vulns/{vul_b}/transition", headers=auth,
        json={"status": 50, "retest_html": "<p>复测仍存在</p>"},
    )
    assert b_res.status_code == 200, b_res.text
    plan = await _get_plan(client, auth, plan_id)
    assert plan["status"] == 65
    assert plan["retest_rounds"][0]["done_time"] is not None
    # 若 A 修复、B 被显式忽略（status 20，在状态机允许集合内），整单闭环进入复测完成，供下方看板用例断言
    # 新开第 2 轮把 B 忽略：55 状态下允许 transition 到 20（忽略/暂不处理不需复测结论内容）
    r2 = await client.post(f"/api/v1/reports/{report_id}/retest", headers=auth)
    assert r2.status_code == 200, r2.text
    ign = await client.post(f"/api/v1/vulns/{vul_b}/transition", headers=auth, json={"status": 20})
    assert ign.status_code == 200, ign.text
    plan = await _get_plan(client, auth, plan_id)
    assert plan["status"] == 60
    assert plan["retest_rounds"][1]["done_time"] is not None

async def test_dashboard_by_department(client: AsyncClient, auth: dict):
    """安全态势部门维度：提测次数 / 发现漏洞（含手填补充） / 修复率 / 占用人天（实际人天求和）。

    **归属本模块**（2026-09-22 拆分时从原 test_api.py 的看板段移来）：断言使用的「轮次部门」
    数据由本模块前一个用例 `test_retest_round_tracking` 造出 —— 属**同模块内的顺序依赖**，
    请勿单独把它挪到别的模块（挪走即 StopIteration）。
    """
    # 无关联漏洞的计划：发现数取手填统计，修复率为空；占用人天取实际人天
    resp = await client.post(
        "/api/v1/testing-plans", headers=auth,
        json={"system_name": "看板系统", "department": "看板部门",
              "stat_high": 2, "stat_low": 1, "actual_mandays": 3.5},
    )
    assert resp.status_code == 200, resp.text

    stats = (await client.get("/api/v1/dashboard/stats", headers=auth)).json()
    assert "by_department" in stats
    dept = next(d for d in stats["by_department"] if d["department"] == "看板部门")
    assert dept["plans"] == 1
    assert dept["vulns"] == 3
    assert dept["fixed"] == 0
    assert dept["fix_rate"] is None
    assert dept["mandays"] == 3.5
    # 高危及以上取手填严重(0)+高危(2)；手填统计无状态概念，全部计为未闭环
    assert dept["high"] == 2
    assert dept["open"] == 3

    # 有关联漏洞的计划（test_retest_round_tracking：高危A 已修复 + 中危B 已忽略）
    dept2 = next(d for d in stats["by_department"] if d["department"] == "轮次部门")
    assert dept2["plans"] == 1
    assert dept2["vulns"] == 2
    assert dept2["fixed"] == 1
    assert dept2["fix_rate"] == 50.0
    assert isinstance(dept2["mandays"], (int, float))
    # 高危及以上仅高危A；未闭环 = 2 − 已修复1 − 已忽略1 = 0
    assert dept2["high"] == 1
    assert dept2["open"] == 0

async def test_delete_retest_report_rolls_back_round_and_conclusion(client: AsyncClient, auth: dict):
    """删除复测报告回退该轮轮次与复测结论：由该结论推成的已修复状态被撤回，联动重算工单状态。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "轮次回退系统", "department": "轮次回退部门"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    asset_id = (await client.post("/api/v1/assets", headers=auth, json={"name": "轮次回退资产"})).json()["id"]
    vul_a = (await client.post(
        "/api/v1/vulns/batch", headers=auth,
        json={"asset_ids": [asset_id], "vulns": [{"title": "回退漏洞A", "level": 20, "testing_plan_id": plan_id}]},
    )).json()[0]["id"]
    src_report = (await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "轮次回退报告", "vul_ids": [vul_a], "testing_plan_id": plan_id},
    )).json()["id"]

    r1 = (await client.post(f"/api/v1/reports/{src_report}/retest", headers=auth)).json()
    plan = await _get_plan(client, auth, plan_id)
    assert plan["retest_round_count"] == 1
    round_id = plan["retest_rounds"][0]["id"]
    # 提交已修复结论
    sub = await client.post(
        f"/api/v1/vulns/{vul_a}/retest-conclusions", headers=auth,
        json={"round_id": round_id, "conclusion": "fixed", "content_html": "<p>误点已修复</p>"},
    )
    assert sub.status_code == 200, sub.text
    assert (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()["status"] == 60
    assert (await _get_plan(client, auth, plan_id))["status"] == 60

    # 删除这份复测报告 → 回退第 1 轮与结论，漏洞不再是已修复，工单回到初测完成
    assert (await client.delete(f"/api/v1/reports/{r1['id']}", headers=auth)).status_code == 200
    plan = await _get_plan(client, auth, plan_id)
    assert plan["retest_round_count"] == 0
    va = (await client.get(f"/api/v1/vulns/{vul_a}", headers=auth)).json()
    assert va["status"] in (50, 10)
    assert "误点已修复" not in (va["retest_html"] or "")
    assert plan["status"] in (30, 65)

async def test_retest_record_sync_to_vul(client: AsyncClient, auth: dict):
    """复测记录增/改/删同步聚合到 Vul.retest_html（详情页/报告读取口径）。"""
    resp = await client.post(
        "/api/v1/vulns", headers=auth, json={"title": "复测同步漏洞", "level": 20},
    )
    vul_id = resp.json()["id"]

    # 新增一条记录：retest_html 同步为记录内容（标题格式「复测记录yymmdd」）
    resp = await client.post(
        f"/api/v1/vulns/{vul_id}/retests", headers=auth,
        json={"content_html": "<p>第一次复测仍存在</p>", "content_json": None},
    )
    assert resp.status_code == 200, resp.text
    rec1_id = resp.json()["id"]
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert re.search(r"复测记录\d{6}：", vul["retest_html"])
    assert "第一次复测仍存在" in vul["retest_html"]

    # 第二条记录：同日新增，标题追加 -1 后缀
    resp = await client.post(
        f"/api/v1/vulns/{vul_id}/retests", headers=auth,
        json={"content_html": "<p>第二次复测已修复</p>", "content_json": None},
    )
    rec2_id = resp.json()["id"]
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert re.search(r"复测记录\d{6}：", vul["retest_html"])
    assert re.search(r"复测记录\d{6}-1：", vul["retest_html"])
    assert "第一次复测仍存在" in vul["retest_html"]
    assert "第二次复测已修复" in vul["retest_html"]

    # 自定义标题优先于自动日期标题（手动编辑复测标题对应实际复测时间）
    resp = await client.put(
        f"/api/v1/vulns/{vul_id}/retests/{rec2_id}", headers=auth,
        json={"title": "复测记录250815", "content_html": "<p>第二次复测已修复</p>", "content_json": None},
    )
    assert resp.status_code == 200, resp.text
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert "<strong>复测记录250815：</strong>" in vul["retest_html"]
    assert "第二次复测已修复" in vul["retest_html"]

    # 清空自定义标题后回退为自动日期标题（同日追加 -1 后缀）
    resp = await client.put(
        f"/api/v1/vulns/{vul_id}/retests/{rec2_id}", headers=auth,
        json={"title": None, "content_html": "<p>第二次复测已修复</p>", "content_json": None},
    )
    assert resp.status_code == 200, resp.text
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert re.search(r"复测记录\d{6}-1：", vul["retest_html"])
    assert "<strong>复测记录250815：</strong>" not in vul["retest_html"]

    # 更新记录：聚合内容跟随变化
    resp = await client.put(
        f"/api/v1/vulns/{vul_id}/retests/{rec2_id}", headers=auth,
        json={"content_html": "<p>第二次复测部分修复</p>", "content_json": None},
    )
    assert resp.status_code == 200, resp.text
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert "第二次复测部分修复" in vul["retest_html"]
    assert "第二次复测已修复" not in vul["retest_html"]

    # 删除一条：回到单条内容（标题不带 -N 后缀）
    resp = await client.delete(f"/api/v1/vulns/{vul_id}/retests/{rec2_id}", headers=auth)
    assert resp.status_code == 200
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert re.search(r"复测记录\d{6}：", vul["retest_html"])
    assert not re.search(r"复测记录\d{6}-\d：", vul["retest_html"])
    assert "第一次复测仍存在" in vul["retest_html"]

    # 全部删除：retest_html 清空
    resp = await client.delete(f"/api/v1/vulns/{vul_id}/retests/{rec1_id}", headers=auth)
    assert resp.status_code == 200
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert not vul["retest_html"]

async def test_retest_failed_back_to_fixing(client: AsyncClient, auth: dict):
    """复测未通过打回：批次进入 55 → 提交未通过结论后 status=50 且 is_retest=true。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "复测打回工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    vul_id = (await client.post(
        "/api/v1/vulns", headers=auth,
        json={"title": "复测打回漏洞", "level": 20, "testing_plan_id": plan_id},
    )).json()["id"]
    assert (await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth, json={"target_vul_ids": [vul_id]},
    )).status_code == 200
    # 复测未通过回修复中：必须填写复测详情
    resp = await client.post(
        f"/api/v1/vulns/{vul_id}/transition", headers=auth,
        json={"status": 50, "retest_html": "<p>复测发现仍可利用</p>"},
    )
    assert resp.status_code == 200, resp.text

    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert vul["status"] == 50
    assert vul["is_retest"] is True

async def test_vuln_status_retest_guard(client: AsyncClient, auth: dict):
    """复测结论校验：修复中不可直接变已修复；复测中→已修复/复测未通过必须填写复测内容。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "复测守卫工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    resp = await client.post(
        "/api/v1/vulns", headers=auth, json={"title": "复测守卫漏洞", "level": 20, "testing_plan_id": plan_id},
    )
    vul_id = resp.json()["id"]
    # 进入修复中
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 50})
    assert resp.status_code == 200

    # 自由改状态 fields 接口已下线 → 404；表单 PUT 携带 status 也被忽略
    resp = await client.patch(f"/api/v1/vulns/{vul_id}/fields", headers=auth, json={"status": 60})
    assert resp.status_code == 404
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 60})
    assert resp.status_code == 400

    # 单漏洞直接流转进入复测中 → 拒绝
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 55})
    assert resp.status_code == 400
    assert (await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth, json={},
    )).status_code == 200

    # 复测中→已修复但未填写复测内容 → 拒绝
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 60})
    assert resp.status_code == 400

    # 复测中→复测未通过（回修复中）但未填写复测详情 → 拒绝
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 50})
    assert resp.status_code == 400

    # 填写复测内容后可正常闭环
    resp = await client.post(
        f"/api/v1/vulns/{vul_id}/transition", headers=auth,
        json={"status": 60, "retest_html": "<p>复测已修复</p>"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == 60

async def test_second_round_retest_requires_new_record(client: AsyncClient, auth: dict):
    """二轮复测不得误用首轮历史复测记录放行：本轮无新记录时禁止切换为已修复/复测未通过。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "二轮复测守卫工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    vul_id = (await client.post(
        "/api/v1/vulns", headers=auth,
        json={"title": "二轮复测守卫漏洞", "level": 20, "testing_plan_id": plan_id},
    )).json()["id"]

    # 首轮：批次进入 55 → 提交「复测未通过」结论（漏洞回修复中且带首轮历史 retest_html）
    r1 = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth, json={},
    )
    assert r1.status_code == 200, r1.text
    assert (await client.post(
        f"/api/v1/vulns/{vul_id}/retest-conclusions", headers=auth,
        json={"round_id": r1.json()["round_id"], "conclusion": "unfixed", "content_html": "<p>首轮复测仍存在</p>"},
    )).status_code == 200
    assert (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()["retest_html"]

    # 二轮：针对未修复漏洞发起新一轮；即便漏洞已有首轮历史 retest_html，也不能误放行本轮结论
    r2 = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"target_vul_ids": [vul_id]},
    )
    assert r2.status_code == 200, r2.text
    vul = (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()
    assert vul["status"] == 55

    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 60})
    assert resp.status_code == 400
    resp = await client.post(f"/api/v1/vulns/{vul_id}/transition", headers=auth, json={"status": 50})
    assert resp.status_code == 400
    resp = await client.patch(f"/api/v1/vulns/{vul_id}/fields", headers=auth, json={"status": 60})
    assert resp.status_code == 404

    # 本轮提交复测结论 → 放行
    resp = await client.post(
        f"/api/v1/vulns/{vul_id}/retest-conclusions", headers=auth,
        json={"round_id": r2.json()["round_id"], "conclusion": "fixed", "content_html": "<p>二轮复测通过</p>"},
    )
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"/api/v1/vulns/{vul_id}", headers=auth)).json()["status"] == 60

async def test_create_retest_record_with_status(client: AsyncClient, auth: dict):
    """批次内提交结论时同步调整漏洞状态：选结论须填内容，已修复/复测未通过均生效。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "复测结论联动工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    vul1, vul2 = [
        (await client.post(
            "/api/v1/vulns", headers=auth,
            json={"title": f"结论联动漏洞-{t}", "level": 20, "testing_plan_id": plan_id},
        )).json()["id"]
        for t in ("A", "B")
    ]
    batch = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"target_vul_ids": [vul1, vul2]},
    )
    assert batch.status_code == 200, batch.text
    round_id = batch.json()["round_id"]

    # 空内容拒绝
    resp = await client.post(
        f"/api/v1/vulns/{vul1}/retest-conclusions", headers=auth,
        json={"round_id": round_id, "conclusion": "fixed", "content_html": "<p></p>"},
    )
    assert resp.status_code == 422, resp.text
    resp = await client.post(
        f"/api/v1/vulns/{vul1}/retest-conclusions", headers=auth,
        json={"round_id": round_id, "conclusion": "fixed", "content_html": "<p>本次复测通过</p>"},
    )
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"/api/v1/vulns/{vul1}", headers=auth)).json()["status"] == 60

    # 第二个漏洞复测未通过 → 回修复中；本轮全部形成结论后工单进入复测未通过(65)
    resp = await client.post(
        f"/api/v1/vulns/{vul2}/retest-conclusions", headers=auth,
        json={"round_id": round_id, "conclusion": "unfixed", "content_html": "<p>复测仍存在</p>"},
    )
    assert resp.status_code == 200, resp.text
    vul2_detail = (await client.get(f"/api/v1/vulns/{vul2}", headers=auth)).json()
    assert vul2_detail["status"] == 50
    assert vul2_detail["is_retest"] is True
    assert (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()["status"] == 65

    # 撤回「已修复」结论（未开启下一轮，可撤）：重开本轮、工单退回复测中、fix_time 清空、HTML 剔除
    rec = await client.get(f"/api/v1/vulns/{vul1}/retests", headers=auth)
    rec_id = rec.json()[0]["id"]
    rv = await client.post(
        f"/api/v1/vulns/{vul1}/retest-conclusions/{rec_id}/revoke", headers=auth,
        json={"reason": "误点了已修复，截图尚未核对"},
    )
    assert rv.status_code == 200, rv.text
    v1_after = (await client.get(f"/api/v1/vulns/{vul1}", headers=auth)).json()
    assert v1_after["status"] == 55 and v1_after["fix_time"] is None
    assert "本次复测通过" not in v1_after["retest_html"]
    plan_after = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    # 因 vul2 结论仍有效，本轮只有 vul1 被重开为待处理，轮次重新处于进行中
    assert plan_after["status"] == 50
    assert plan_after["retest_rounds"][-1]["done_time"] is None

    # 当前轮已重开进行中，不能再发起新轮；本轮提交完后再开下一轮则不可撤旧轮
    r_dup = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"target_vul_ids": [vul2]},
    )
    assert r_dup.status_code == 409


async def test_retest_revoke_permissions_audit_and_report_vulns_batch(client: AsyncClient, auth: dict):
    """严格批次化与撤销：权限边界、审计日志、跨工单转移守卫、报告内录入并加入章节。"""
    plan_a = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "收口权限工单甲"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_a}/claim", headers=auth)
    plan_b = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "收口权限工单乙"},
    )).json()["id"]
    claimer_b = await _user_with_perms(
        client, auth, "batch_owner_b",
        ["special:manage", "vuln:submit", "vuln:audit", "report:manage"],
    )
    other = await _user_with_perms(
        client, auth, "batch_other_user", ["vuln:submit", "vuln:audit", "report:manage"],
    )
    await client.post(f"/api/v1/testing-plans/{plan_b}/claim", headers=claimer_b)

    vul_b = (await client.post(
        "/api/v1/vulns", headers=claimer_b,
        json={"title": "乙工单漏洞", "level": 20, "testing_plan_id": plan_b},
    )).json()["id"]

    # 非认领的其他用户（即便有 vuln:audit + report:manage）不能发起该工单批次
    resp = await client.post(
        f"/api/v1/testing-plans/{plan_b}/retest-batches", headers=other, json={},
    )
    assert resp.status_code == 403, resp.text

    # 认领者发起批次并提交结论
    b1 = (await client.post(
        f"/api/v1/testing-plans/{plan_b}/retest-batches", headers=claimer_b, json={},
    )).json()
    sub = await client.post(
        f"/api/v1/vulns/{vul_b}/retest-conclusions", headers=claimer_b,
        json={"round_id": b1["round_id"], "conclusion": "fixed", "content_html": "<p>已验证修复</p>"},
    )
    assert sub.status_code == 200, sub.text
    rec_id = sub.json()["id"]

    # 非认领且无 * 的审核者不能撤销；批量复测结论也不能直接 PUT/DELETE 绕过撤销
    rv_forbid = await client.post(
        f"/api/v1/vulns/{vul_b}/retest-conclusions/{rec_id}/revoke", headers=other,
        json={"reason": "越权测试"},
    )
    assert rv_forbid.status_code == 403, rv_forbid.text
    assert (await client.put(
        f"/api/v1/vulns/{vul_b}/retests/{rec_id}", headers=claimer_b,
        json={"content_html": "<p>偷偷改结论</p>"},
    )).status_code == 400
    assert (await client.delete(
        f"/api/v1/vulns/{vul_b}/retests/{rec_id}", headers=claimer_b,
    )).status_code == 400

    # 认领人撤销成功并写入审计日志与 VulLog
    rv_ok = await client.post(
        f"/api/v1/vulns/{vul_b}/retest-conclusions/{rec_id}/revoke", headers=claimer_b,
        json={"reason": "误点已修复"},
    )
    assert rv_ok.status_code == 200, rv_ok.text
    logs = (await client.get(f"/api/v1/vulns/{vul_b}/logs", headers=auth)).json()
    assert any(l["action"] == "撤销复测结论" and "误点已修复" in l["content"] for l in logs)
    audit_items = (await client.get(
        "/api/v1/audit/logs", headers=auth, params={"category": "operation"},
    )).json()["items"]
    assert any(i["action"] == "vuln_retest_revoke" for i in audit_items)

    # 跨工单转移默认拒绝，显式 transfer=true 且认领双方才可转移
    attach = await client.post(
        f"/api/v1/testing-plans/{plan_a}/attach-vulns", headers=auth,
        json={"vul_ids": [vul_b]},
    )
    assert attach.status_code == 400, attach.text
    assert (await client.get(f"/api/v1/vulns/{vul_b}", headers=auth)).json()["testing_plan_id"] == plan_b

    # 报告编辑器「录入漏洞并加入报告」：单事务追加章节并自增 revision
    src = (await client.post(
        "/api/v1/reports/from-vulns", headers=claimer_b,
        json={"title": "乙工单渗透测试报告", "vul_ids": [vul_b], "testing_plan_id": plan_b},
    )).json()
    add = await client.post(
        f"/api/v1/reports/{src['id']}/vulns/batch", headers=claimer_b,
        json={"revision": src["revision"], "vulns": [{"title": "报告内新录漏洞", "level": 30}]},
    )
    assert add.status_code == 200, add.text
    added = add.json()
    assert added["revision"] == src["revision"] + 1
    assert len(added["sections"]) == len(src["sections"]) + 1
    new_sec = added["sections"][-1]
    assert new_sec["vul_id"] is not None
    # 旧 revision 再提交 → 409，且不重复建漏洞
    conflict = await client.post(
        f"/api/v1/reports/{src['id']}/vulns/batch", headers=claimer_b,
        json={"revision": src["revision"], "vulns": [{"title": "不应创建的漏洞"}]},
    )
    assert conflict.status_code == 409
    found = (await client.get(
        "/api/v1/vulns", headers=auth, params={"search": "不应创建的漏洞"},
    )).json()
    assert found["total"] == 0


async def test_retest_report_keeps_fixed_vuln_sections(client: AsyncClient, auth: dict):
    """新一轮复测报告完整保留源报告全部章节（含已修复漏洞），已修复漏洞状态不被重置。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "复测报告保留已修复工单"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    vul_ids = [
        (await client.post(
            "/api/v1/vulns", headers=auth,
            json={"title": t, "level": 20, "testing_plan_id": plan_id},
        )).json()["id"]
        for t in ("已修复漏洞-保留", "首轮未过漏洞-复测")
    ]
    src = (await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "保留已修复渗透测试报告", "vul_ids": vul_ids, "testing_plan_id": plan_id},
    )).json()

    # 第 1 轮：A 修复、B 未通过 → 工单 65（复测未通过）
    r1 = await client.post(f"/api/v1/reports/{src['id']}/retest", headers=auth)
    assert r1.status_code == 200, r1.text
    b1 = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    rd1 = b1["retest_rounds"][-1]["id"]
    assert (await client.post(
        f"/api/v1/vulns/{vul_ids[0]}/retest-conclusions", headers=auth,
        json={"round_id": rd1, "conclusion": "fixed", "content_html": "<p>首轮已修复</p>"},
    )).status_code == 200
    assert (await client.post(
        f"/api/v1/vulns/{vul_ids[1]}/retest-conclusions", headers=auth,
        json={"round_id": rd1, "conclusion": "unfixed", "content_html": "<p>首轮未修复</p>"},
    )).status_code == 200
    a_before = (await client.get(f"/api/v1/vulns/{vul_ids[0]}", headers=auth)).json()
    assert a_before["status"] == 60 and a_before["fix_time"] is not None

    # 第 2 轮：由源报告兼容入口再次发起（源报告含已修复 A 与未过 B）
    r2 = await client.post(f"/api/v1/reports/{src['id']}/retest", headers=auth)
    assert r2.status_code == 200, r2.text
    r2_report = r2.json()
    sec_vul_ids = {s["vul_id"] for s in r2_report["sections"]}
    assert sec_vul_ids == set(vul_ids), "复测报告章节必须保留已修复漏洞，不能只保留未通过漏洞"
    assert len(r2_report["sections"]) == len(src["sections"])

    a_after = (await client.get(f"/api/v1/vulns/{vul_ids[0]}", headers=auth)).json()
    b_after = (await client.get(f"/api/v1/vulns/{vul_ids[1]}", headers=auth)).json()
    assert a_after["status"] == 60 and a_after["fix_time"] == a_before["fix_time"]
    assert b_after["status"] == 55

    # B 本轮通过 → 本轮目标全部闭环（已修复 A 不在本轮目标中但状态为已修复），工单进入复测完成(60)
    plan_mid = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    rd2 = next(r for r in plan_mid["retest_rounds"] if r["done_time"] is None)
    assert set(rd2["target_vul_ids"]) == {vul_ids[1]}
    assert (await client.post(
        f"/api/v1/vulns/{vul_ids[1]}/retest-conclusions", headers=auth,
        json={"round_id": rd2["id"], "conclusion": "fixed", "content_html": "<p>二轮已修复</p>"},
    )).status_code == 200
    plan_end = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    assert plan_end["status"] == 60

    # 第 3 轮：全部漏洞已修复，无未闭环漏洞可复测 → 400 不生成空复测报告
    before_reports = len(plan_end["reports"])
    r3 = await client.post(f"/api/v1/reports/{src['id']}/retest", headers=auth)
    assert r3.status_code == 400
    plan_end2 = (await client.get(f"/api/v1/testing-plans/{plan_id}", headers=auth)).json()
    assert len(plan_end2["reports"]) == before_reports

async def _vuln_states(client: AsyncClient, auth: dict, report_id: int) -> dict[int, dict]:
    resp = await client.get(f"/api/v1/reports/{report_id}/vuln-states", headers=auth)
    assert resp.status_code == 200, resp.text
    return {r["vul_id"]: r for r in resp.json()}


async def test_report_snapshot_isolation_and_branch_flow(client: AsyncClient, auth: dict):
    """第 N 轮复测报告冻结后不被后续轮次污染；初测恒未修复；旧轮分叉按源快照预选且不改源报告。"""
    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "快照分叉系统"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    va = (await client.post(
        "/api/v1/vulns", headers=auth, json={"title": "分叉漏洞A", "level": 20, "testing_plan_id": plan_id},
    )).json()["id"]
    vb = (await client.post(
        "/api/v1/vulns", headers=auth, json={"title": "分叉漏洞B", "level": 30, "testing_plan_id": plan_id},
    )).json()["id"]
    src_id = (await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "快照分叉渗透测试报告", "vul_ids": [va, vb], "testing_plan_id": plan_id},
    )).json()["id"]

    # 第 1 轮：A 已修复、B 未通过 → 轮次结束冻结
    r1_resp = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth, json={"src_report_id": src_id},
    )
    assert r1_resp.status_code == 200, r1_resp.text
    r1 = r1_resp.json()
    rd1 = r1["round_id"]
    for vid, conc, txt in ((va, "fixed", "首轮A已修复"), (vb, "unfixed", "首轮B未通过")):
        assert (await client.post(
            f"/api/v1/vulns/{vid}/retest-conclusions", headers=auth,
            json={"round_id": rd1, "conclusion": conc, "content_html": f"<p>{txt}</p>"},
        )).status_code == 200
    assert (await _get_plan(client, auth, plan_id))["status"] == 65
    r1_rep = (await client.get(f"/api/v1/reports/{r1['report_id']}", headers=auth)).json()
    assert r1_rep["snapshot_frozen"] is True and r1_rep["round_id"] == rd1

    # 第 2 轮（主线）：只测 B，仍不通过 → R2 快照中 A=60、B=复测未通过，且 B 复测详情含两轮
    r2 = (await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"src_report_id": r1["report_id"], "target_vul_ids": [vb]},
    )).json()
    rd2 = r2["round_id"]
    assert (await client.post(
        f"/api/v1/vulns/{vb}/retest-conclusions", headers=auth,
        json={"round_id": rd2, "conclusion": "unfixed", "content_html": "<p>二轮B仍未通过</p>"},
    )).status_code == 200

    # 从第 1 轮分叉发起第 3 轮：不传 target_vul_ids，按第 1 轮快照预选（仅 B）
    candidates = (await client.get(
        f"/api/v1/testing-plans/{plan_id}/reports/{r1['report_id']}/retest-baseline-candidates",
        headers=auth,
    )).json()
    by_vid = {c["vul_id"]: c for c in candidates}
    assert by_vid[va]["baseline_status"] == 60 and by_vid[va]["live_status"] == 60
    assert by_vid[vb]["baseline_status"] == 50 and by_vid[vb]["baseline_status_label"] == "复测未通过"
    assert by_vid[vb]["live_status"] == 50

    r3_resp = await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"src_report_id": r1["report_id"]},
    )
    assert r3_resp.status_code == 200, r3_resp.text
    r3 = r3_resp.json()
    assert r3["round_no"] == 3 and set(r3["vul_ids"]) == {vb}
    plan3 = await _get_plan(client, auth, plan_id)
    rd3 = next(r for r in plan3["retest_rounds"] if r["id"] == r3["round_id"])
    assert rd3["is_branch"] is True and rd3["src_report_id"] == r1["report_id"]

    # 有进行中轮次时不能另起分支；存在下游分支时删除第 1 轮报告被拒绝
    assert (await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth,
        json={"src_report_id": r2["report_id"], "target_vul_ids": [vb]},
    )).status_code == 409
    assert (await client.delete(f"/api/v1/reports/{r1['report_id']}", headers=auth)).status_code == 400

    # 第 3 轮里把 B 测为已修复 → 第 1、2 轮报告快照与初测快照均不改变
    assert (await client.post(
        f"/api/v1/vulns/{vb}/retest-conclusions", headers=auth,
        json={"round_id": r3["round_id"], "conclusion": "fixed", "content_html": "<p>三轮B已修复</p>"},
    )).status_code == 200
    assert (await _get_plan(client, auth, plan_id))["status"] == 60

    r1_view = await _vuln_states(client, auth, r1["report_id"])
    assert r1_view[va]["status"] == 60
    assert r1_view[vb]["status"] == 50
    assert r1_view[vb]["display_status_label"] == "复测未通过"
    assert "首轮B未通过" in r1_view[vb]["retest_html"]
    assert "三轮B已修复" not in r1_view[vb]["retest_html"]

    r2_view = await _vuln_states(client, auth, r2["report_id"])
    assert r2_view[vb]["status"] == 50
    assert "二轮B仍未通过" in r2_view[vb]["retest_html"]
    assert "三轮B已修复" not in r2_view[vb]["retest_html"]

    init_view = await _vuln_states(client, auth, src_id)
    assert init_view[va]["status"] == 10 and init_view[vb]["status"] == 10
    assert init_view[va]["retest_html"] == "" and init_view[vb]["retest_html"] == ""
    assert init_view[va]["is_retest"] is False and init_view[vb]["can_retest"] is False

    # 将 A 显式改回未修复(10)：实时档案撤回最新结论，但历史第 1 轮报告快照仍保持 60
    assert (await client.post(
        f"/api/v1/vulns/{va}/transition", headers=auth, json={"status": 10, "comment": "误点撤回"},
    )).status_code == 200
    va_live = (await client.get(f"/api/v1/vulns/{va}", headers=auth)).json()
    assert va_live["status"] == 10 and "首轮A已修复" not in (va_live["retest_html"] or "")
    assert (await _vuln_states(client, auth, r1["report_id"]))[va]["status"] == 60


async def test_initial_report_docx_snapshot_has_no_retest_content(client: AsyncClient, auth: dict, tmp_path):
    """初测报告导出走快照口径：全部显示未修复、无复测详情、测试状态为初测（即便漏洞实时已修复）。"""
    from docx import Document

    from app.db import async_session_maker
    from app.models import Report
    from app.services import report_meta
    from app.services.report_builder import build_report_docx

    plan_id = (await client.post(
        "/api/v1/testing-plans", headers=auth, json={"system_name": "初测导出快照系统"},
    )).json()["id"]
    await client.post(f"/api/v1/testing-plans/{plan_id}/claim", headers=auth)
    va = (await client.post(
        "/api/v1/vulns", headers=auth,
        json={"title": "初测导出漏洞A", "level": 20, "testing_plan_id": plan_id},
    )).json()["id"]
    src_id = (await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": "初测导出渗透测试报告", "vul_ids": [va], "testing_plan_id": plan_id},
    )).json()["id"]
    # 初测报告内容中即便人为保留了「测试状态：复测」，导出也应纠正为「初测」
    detail = (await client.get(f"/api/v1/reports/{src_id}", headers=auth)).json()
    secs = detail["sections"]
    for s in secs:
        s["content_html"] = "<p><strong>测试状态：</strong>复测</p><p>正文</p>"
    put = await client.put(
        f"/api/v1/reports/{src_id}", headers=auth,
        json={
            "title": detail["title"], "project_name": detail["project_name"], "customer": detail["customer"],
            "author": detail["author"], "test_start": detail["test_start"], "test_end": detail["test_end"],
            "target_ip": detail["target_ip"], "test_account": detail["test_account"],
            "revision": detail["revision"],
            "sections": [
                {"order": i, "title": s["title"], "content_html": s["content_html"], "vul_id": s["vul_id"]}
                for i, s in enumerate(secs)
            ],
        },
    )
    assert put.status_code == 200, put.text

    r1 = (await client.post(
        f"/api/v1/testing-plans/{plan_id}/retest-batches", headers=auth, json={"src_report_id": src_id},
    )).json()
    assert (await client.post(
        f"/api/v1/vulns/{va}/retest-conclusions", headers=auth,
        json={"round_id": r1["round_id"], "conclusion": "fixed", "content_html": "<p>导出快照复测已通过</p>"},
    )).status_code == 200

    async with async_session_maker() as session:
        rep = await session.get(Report, src_id)
        exp_secs, exp_vuls, exp_assets, is_retest = await report_meta.collect_snapshot_vulns_for_export(session, rep)
    assert is_retest is False
    assert exp_vuls[0]["status"] == 10 and exp_vuls[0]["retest_html"] == ""
    out = tmp_path / "initial_snapshot.docx"
    build_report_docx(
        {"title": "初测导出渗透测试报告", "project_name": "初测导出快照系统", "is_retest": False},
        exp_vuls, exp_secs, str(out), assets=exp_assets,
    )
    doc = Document(str(out))
    h3 = [p.text for p in doc.paragraphs if p.style.name == "Heading 3"]
    assert any("（未修复）" in t for t in h3), h3
    body = "\n".join(p.text for p in doc.paragraphs)
    assert "复测详情" not in body
    assert "测试状态：初测" in body and "测试状态：复测" not in body
