"""报告导入业务逻辑回归测试：批次化/快照契约、部分确认幂等、跨工单隔离、重试与查重。"""
from io import BytesIO
from uuid import uuid4

import pytest
from httpx import AsyncClient

from _helpers import _build_report_docx, _wait_batch

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _cover_docx(
    system_name: str, cover_title: str, sections: list[tuple[str, bool]],
    report_date: str = "2026-12-20",
):
    doc = _build_report_docx(
        system_name, "http://10.88.0.1/test", "10.88.0.1",
        sections=[(t, "高危", "逻辑漏洞", fixed) for t, fixed in sections],
        testers=["管理员"], test_start=report_date, test_end=report_date,
    )
    doc.paragraphs[0].insert_paragraph_before(cover_title).insert_paragraph_before(system_name)
    doc.paragraphs[2].insert_paragraph_before("2026年12月20日")
    return doc


async def _upload(
    client: AsyncClient, auth: dict, filename: str, doc, *, allow_dup_file: bool = False,
) -> tuple[int, dict]:
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    resp = await client.post(
        "/api/v1/imports", headers=auth,
        params={"allow_duplicate": "true"} if allow_dup_file else None,
        files={"file": (filename, buf, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp.status_code == 200, resp.text
    bid = resp.json()["id"]
    detail = await _wait_batch(client, auth, bid)
    return bid, detail


async def _confirm(client: AsyncClient, auth: dict, bid: int, payload: dict | None = None) -> dict:
    resp = await client.post(f"/api/v1/imports/{bid}/confirm", headers=auth, json=payload or {})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _find_plan(client: AsyncClient, auth: dict, system_name: str) -> dict:
    items = (await client.get("/api/v1/testing-plans", headers=auth, params={"search": system_name})).json()["items"]
    return next(p for p in items if p["system_name"] == system_name)


async def _plan_reports(client: AsyncClient, auth: dict, system_name: str) -> list[dict]:
    resp = await client.get(
        "/api/v1/reports", headers=auth, params={"search": system_name, "size": 50},
    )
    items = resp.json()["items"]
    return [r for r in items if r.get("project_name") == system_name]


async def _vuln_by_title(client: AsyncClient, auth: dict, title: str) -> dict:
    items = (await client.get("/api/v1/vulns", headers=auth, params={"search": title})).json()["items"]
    return next(v for v in items if v["title"] == title)


async def test_retest_import_without_retest_in_filename_keeps_title_and_snapshot(
    client: AsyncClient, auth: dict,
):
    """封面为复测报告但文件名不含「复测」时，自动报告标题仍含「复测」，快照不被判为初测恒 10。"""
    system = f"CoverRetest{uuid4().hex[:6]}"
    init_doc = _cover_docx(system, "渗透测试报告", [("CoverVulA", False)], "2026-12-01")
    b0, _ = await _upload(client, auth, f"20261201{system}-report.docx", init_doc)
    await _confirm(client, auth, b0)

    rdoc = _cover_docx(system, "渗透测试复测报告", [("CoverVulA", True)], "2026-12-20")
    b1, detail = await _upload(client, auth, f"20261220{system}-report.docx", rdoc)
    assert detail["batch"]["meta_json"]["is_retest"] is True
    await _confirm(client, auth, b1)

    reports = await _plan_reports(client, auth, system)
    retest_reps = [r for r in reports if "复测" in r["title"]]
    assert len(retest_reps) == 1, reports
    states = (await client.get(f"/api/v1/reports/{retest_reps[0]['id']}/vuln-states", headers=auth)).json()
    assert states[0]["status"] == 60 and states[0]["is_retest"] is True


async def test_partial_confirm_reuses_batch_report_round_and_auto_export(client: AsyncClient, auth: dict):
    """同一报告格式批次分批勾选确认：复用同一份报告与同一份轮次，不重复建同名报告，
    全部确认完成后自动导出包含全部章节。"""
    system = f"PartialBatch{uuid4().hex[:6]}"
    doc = _cover_docx(
        system, "渗透测试复测报告",
        [("PartialVulOne", False), ("PartialVulTwo", True), ("PartialVulThree", True)],
    )
    bid, detail = await _upload(client, auth, f"20261220{system}-渗透测试复测报告.docx", doc)
    ids = [r["id"] for r in detail["records"]]

    await _confirm(client, auth, bid, {"record_ids": [ids[0]]})
    b_mid = (await client.get(f"/api/v1/imports/{bid}", headers=auth)).json()["batch"]
    assert b_mid["status"] == "parsed"

    await _confirm(client, auth, bid, {"record_ids": [ids[1], ids[2]]})
    b_after = (await client.get(f"/api/v1/imports/{bid}", headers=auth)).json()["batch"]
    assert b_after["status"] == "confirmed"

    reports = await _plan_reports(client, auth, system)
    assert len(reports) == 1, reports
    plan = await _find_plan(client, auth, system)
    assert plan["retest_round_count"] == 1, plan["retest_rounds"]

    full = (await client.get(f"/api/v1/reports/{reports[0]['id']}", headers=auth)).json()
    assert len(full["sections"]) == 3
    jobs = (await client.get(f"/api/v1/reports/{reports[0]['id']}/exports", headers=auth)).json()
    assert len(jobs) == 1 and jobs[0]["has_file"] is True


async def test_retest_import_round_prev_status_and_delete_rollback(client: AsyncClient, auth: dict):
    """导入复测完整写 prev_status_map 并绑定 round_id；删除该轮报告后漏洞精确回退到导入前状态。"""
    system = f"ImportRollback{uuid4().hex[:6]}"
    b0, _ = await _upload(client, auth, f"20261201{system}渗透测试报告.docx",
                          _cover_docx(system, "渗透测试报告", [("RollbackVul", False)], "2026-12-01"))
    await _confirm(client, auth, b0)
    before = await _vuln_by_title(client, auth, "RollbackVul")
    assert before["status"] == 10

    b1, _ = await _upload(client, auth, f"20261220{system}渗透测试复测报告.docx",
                          _cover_docx(system, "渗透测试复测报告", [("RollbackVul", True)], "2026-12-20"))
    await _confirm(client, auth, b1)
    after = await _vuln_by_title(client, auth, "RollbackVul")
    assert after["status"] == 60

    plan = await _find_plan(client, auth, system)
    rd = plan["retest_rounds"][0]
    assert rd["target_vul_ids"] == [before["id"]]
    assert rd["prev_status_map"] == {str(before["id"]): 10}
    assert rd["src_report_id"] is not None

    reports = await _plan_reports(client, auth, system)
    retest_rep = next(r for r in reports if "复测" in r["title"])
    full = (await client.get(f"/api/v1/reports/{retest_rep['id']}", headers=auth)).json()
    assert full["round_id"] == rd["id"] and full["snapshot_frozen"] is True

    resp = await client.delete(f"/api/v1/reports/{retest_rep['id']}", headers=auth)
    assert resp.status_code == 200, resp.text
    restored = (await client.get(f"/api/v1/vulns/{before['id']}", headers=auth)).json()
    assert restored["status"] == 10


async def test_multi_round_import_retest_lineage_preserves_history(client: AsyncClient, auth: dict):
    """第 2 轮导入复测沿 src_report_id 承接第 1 轮，第 2 轮报告聚合第 1、2 轮复测详情且不串平行记录。"""
    system = f"LineageImport{uuid4().hex[:6]}"
    title = "LineageVul"
    b0, _ = await _upload(client, auth, f"20261201{system}渗透测试报告.docx",
                          _cover_docx(system, "渗透测试报告", [(title, False)], "2026-12-01"))
    await _confirm(client, auth, b0)

    doc1 = _build_report_docx(
        system, "http://10.88.0.1/test", "10.88.0.1",
        sections=[(title, "高危", "逻辑漏洞", False)], status_texts=["未修复"],
    )
    b1, _ = await _upload(client, auth, f"20261210{system}渗透测试复测报告.docx", doc1)
    await _confirm(client, auth, b1)

    doc2 = _build_report_docx(
        system, "http://10.88.0.1/test", "10.88.0.1",
        sections=[(title, "高危", "逻辑漏洞", True)], status_texts=["已修复"],
    )
    # 修改复测详情文本以区分两轮
    for p in doc2.paragraphs:
        if p.text.strip() == "复测详情：已按建议整改。":
            p.text = "复测详情：第二轮确认已闭环。"
    b2, _ = await _upload(client, auth, f"20261220{system}渗透测试复测报告-1.docx", doc2)
    await _confirm(client, auth, b2)

    plan = await _find_plan(client, auth, system)
    rounds = {r["round_no"]: r for r in plan["retest_rounds"]}
    assert rounds[1]["src_report_id"] is not None
    assert rounds[2]["src_report_id"] != rounds[1]["src_report_id"]

    reports = await _plan_reports(client, auth, system)
    r2_rep = next(r for r in reports if r["title"].endswith("-1"))
    r1_rep = next(r for r in reports if "复测" in r["title"] and not r["title"].endswith("-1"))
    states2 = (await client.get(f"/api/v1/reports/{r2_rep['id']}/vuln-states", headers=auth)).json()
    assert states2[0]["status"] == 60 and "已按建议整改" in states2[0]["retest_html"]
    states1 = (await client.get(f"/api/v1/reports/{r1_rep['id']}/vuln-states", headers=auth)).json()
    assert states1[0]["status"] == 50 and "已按建议整改" in states1[0]["retest_html"]
    init_rep = next(r for r in reports if "复测" not in r["title"])
    full_plan = (await client.get(f"/api/v1/testing-plans/{plan['id']}", headers=auth)).json()
    init_brief = next(r for r in full_plan["reports"] if r["id"] == init_rep["id"])
    assert init_brief["retest_state"] == "done"


async def test_import_into_explicit_report_type_and_plan_validation(client: AsyncClient, auth: dict):
    """复测导入不能显式导入到初测报告或跨工单报告；跨工单 merge_vul_id 被拒绝且不污染对方漏洞。"""
    system_a = f"ExplicitA{uuid4().hex[:6]}"
    system_b = f"ExplicitB{uuid4().hex[:6]}"
    ba0, _ = await _upload(client, auth, f"20261201{system_a}渗透测试报告.docx",
                           _cover_docx(system_a, "渗透测试报告", [("ExplicitAInitVul", False)], "2026-12-01"))
    await _confirm(client, auth, ba0)
    reports_a = await _plan_reports(client, auth, system_a)
    init_rep_a = reports_a[0]["id"]
    plan_a = (await _find_plan(client, auth, system_a))["id"]

    # 复测导入显式指定初测报告 -> 400
    br, _ = await _upload(client, auth, f"20261220{system_a}渗透测试复测报告.docx",
                          _cover_docx(system_a, "渗透测试复测报告", [("ExplicitAInitVul", True)], "2026-12-20"))
    resp = await client.post(f"/api/v1/imports/{br}/confirm", headers=auth, json={"report_id": init_rep_a})
    assert resp.status_code == 400

    # 显式指定另一个工单的报告 -> 400
    bb0, _ = await _upload(client, auth, f"20261201{system_b}渗透测试报告.docx",
                           _cover_docx(system_b, "渗透测试报告", [("ExplicitBVul", False)], "2026-12-01"))
    await _confirm(client, auth, bb0)
    report_b = (await _plan_reports(client, auth, system_b))[0]["id"]
    resp2 = await client.post(f"/api/v1/imports/{br}/confirm", headers=auth, json={"report_id": report_b})
    assert resp2.status_code == 400

    # 跨工单手动合并 -> 400，目标漏洞等级不被改写
    vb = await _vuln_by_title(client, auth, "ExplicitBVul")
    rec_id = (await client.get(f"/api/v1/imports/{br}", headers=auth)).json()["records"][0]["id"]
    await client.post(f"/api/v1/imports/records/{rec_id}/merge", headers=auth, json={"vul_id": vb["id"]})
    resp3 = await client.post(
        f"/api/v1/imports/{br}/confirm", headers=auth,
        json={"testing_plan_id": plan_a},
    )
    assert resp3.status_code == 400, resp3.text
    vb_after = (await client.get(f"/api/v1/vulns/{vb['id']}", headers=auth)).json()
    assert vb_after["level"] == vb["level"]


async def test_batch_confirm_duplicate_message_and_allow_duplicate(client: AsyncClient, auth: dict):
    """批量确认遇到业务指纹重复时返回明确查重原因（可重试）而非通用错误；传 allow_duplicate 后可入库。"""
    system = f"BatchDup{uuid4().hex[:6]}"
    d1_doc = _cover_docx(system, "渗透测试报告", [("DupVul", False)], "2026-12-20")
    d2_doc = _cover_docx(system, "渗透测试报告", [("DupVul", False)], "2026-12-20")
    # 测试账号不同使文件字节 SHA 不同，但业务指纹（系统/日期/轮次/标题）相同
    for row in d2_doc.tables[0].rows:
        if row.cells[0].text == "被测测试账号":
            row.cells[1].text = "other_account"
    b1, _ = await _upload(client, auth, f"20261220{system}渗透测试报告.docx", d1_doc)
    await _confirm(client, auth, b1)
    b2, _ = await _upload(client, auth, f"20261220{system}渗透测试报告副本.docx",
                          d2_doc)
    r1 = await client.post("/api/v1/imports/batch-confirm", headers=auth, json={"batch_ids": [b2]})
    d1 = r1.json()
    assert d1["failed"] == 1 and "相同报告" in d1["details"][0]["detail"]

    r2 = await client.post(
        "/api/v1/imports/batch-confirm", headers=auth,
        json={"batch_ids": [b2], "allow_duplicate": True},
    )
    assert r2.json()["confirmed"] == 1, r2.text


async def test_retry_failed_restores_failed_batch_status_and_safe_file_path(client: AsyncClient, auth: dict):
    """批次含解析失败记录标记为 failed 后，重试恢复 parsed 记录会使批次回到可确认的 parsed 状态并清理计数。"""
    from app.db import async_session_maker
    from app.models import ImportBatch, ImportRecord

    tag = uuid4().hex[:6]
    doc = _cover_docx(f"RetrySys{tag}", "渗透测试报告", [(f"RetryVul{tag}", False)])
    b1, detail = await _upload(client, auth, f"20261220RetrySys{tag}渗透测试报告.docx", doc)
    # 构造 error 记录并将批次置 failed，模拟解析部分失败的历史形态
    async with async_session_maker() as session:
        batch = await session.get(ImportBatch, b1)
        rec = (await session.get(ImportRecord, detail["records"][0]["id"]))
        rec.status = "error"
        rec.parse_error = "模拟解析失败"
        batch.status = "failed"
        batch.error = "模拟解析失败"
        batch.failed = 1
        batch.success = 0
        await session.commit()
    # 原文件路径在数据库中是 storage 下的绝对路径（或跨目录路径），重试解析安全定位到文件
    resp = await client.post(f"/api/v1/imports/{b1}/retry-failed", headers=auth)
    assert resp.status_code == 200, resp.text
    assert resp.json()["resolved"] == 1
    after = (await client.get(f"/api/v1/imports/{b1}", headers=auth)).json()["batch"]
    assert after["status"] == "parsed" and after["failed"] == 0 and after["success"] == 1
    await _confirm(client, auth, b1)
