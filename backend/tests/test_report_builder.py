"""report_builder 与报告 HTML 助手的纯函数单元测试（不依赖数据库 / 队列）。

覆盖计划测试项：
- 汇总统计仅计入未修复漏洞、已修复状态单元格绿色
- 详情「测试状态：」按漏洞最新 is_retest 重写
- 初测报告修复中显示「未修复」（复测报告维持原状态名）
- 测试目标表URL优先取工单 target_urls，为空回退资产聚合
- settings 中 w:updateFields 位于 w:hdrShapeDefaults 之前
- 封面第二行为 project_name（系统名称）
- _affected_urls_html / _vuln_section_html 多 URL 渲染
"""
from pathlib import Path

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph

from PIL import Image

from app.services.report_html import affected_urls_html as _affected_urls_html, vuln_section_html as _vuln_section_html
from app.constants import VulStatus
from app.core.config import settings
from app.core.timeutil import now as tznow
from app.services.report_builder import (
    _add_html,
    _drop_unresolvable_images,
    _localize_images,
    FIXED_STATUS_COLOR,
    IGNORED_STATUS_COLOR,
    build_report_docx,
)
from app.services import report_targets


@pytest.fixture(autouse=True)
def _stub_target_dns(monkeypatch):
    """测试目标域名解析固定为本地桩，避免单测依赖外部 DNS。"""
    monkeypatch.setattr(
        report_targets,
        "resolve_host_ips",
        lambda host: {
            "asset.example.com": ["203.0.113.20"],
            "plan.example.com": ["203.0.113.21"],
            "www.example.com": ["203.0.113.22"],
            "oa.example.com": ["203.0.113.23"],
        }.get(host, []),
    )


def _build(tmp_path, meta=None, vulns=None, sections=None, assets=None, plan_urls=None):
    meta = {"title": "报告标题", "project_name": "统一门户系统", **(meta or {})}
    out = str(tmp_path / "out.docx")
    build_report_docx(meta, vulns or [], sections or [], out, assets=assets, plan_urls=plan_urls)
    return Document(out)


def _code_block_paras(doc: Document):
    """带 pBdr 边框的代码块段落。"""
    return [
        p for p in doc.paragraphs
        if (pPr := p._p.find(qn("w:pPr"))) is not None
        and pPr.find(qn("w:pBdr")) is not None
    ]


def _shape_in_table(shape) -> bool:
    node = shape._inline
    while node is not None:
        if node.tag == qn("w:tbl"):
            return True
        node = node.getparent()
    return False


def _cell_run_colors(cell):
    return [run.font.color.rgb for p in cell.paragraphs for run in p.runs]


def test_affected_urls_html_multi_value():
    # 多 URL 以换行分隔存储，逐条转义后以 <br/> 连接
    html = _affected_urls_html("https://a.com/x\nhttps://b.com/y?a=1&b=2\n")
    assert html == "https://a.com/x<br/>https://b.com/y?a=1&amp;b=2"
    # 空值回退占位符
    assert _affected_urls_html("") == "-"
    assert _affected_urls_html(None) == "-"


def test_vuln_section_html_multi_url():
    class _V:
        is_retest = False
        level = 20
        affected_url = "https://a.com/1\nhttps://a.com/2"
        description_html = ""
        reproduce_html = ""
        solution_html = ""
        retest_html = ""

    html = _vuln_section_html(_V())
    assert "漏洞链接：</strong>https://a.com/1<br/>https://a.com/2" in html


def test_initial_summary_always_unfixed_and_retest_excludes_closed(tmp_path):
    """初测报告为出具快照恒为未修复；复测报告汇总表排除已修复/已忽略并保留闭环着色。"""
    vulns = [
        {"id": 1, "title": "高危未修复", "level": 20, "vul_type": 10,
         "status": VulStatus.UNFIXED, "is_retest": False, "display_status_label": "未修复"},
        {"id": 2, "title": "高危已修复", "level": 20, "vul_type": 10,
         "status": VulStatus.FIXED, "is_retest": True, "display_status_label": "已修复"},
        {"id": 3, "title": "中危已忽略", "level": 30, "vul_type": 55,
         "status": VulStatus.IGNORED, "is_retest": False, "display_status_label": "已忽略"},
    ]
    # 初测报告：全部显示未修复，等级统计全计入
    doc_init = _build(tmp_path, vulns=vulns, meta={"is_retest": False})
    para_init = [p.text.strip() for p in doc_init.paragraphs]
    assert any(t.startswith("高危漏洞2个") for t in para_init), para_init
    assert any(t.startswith("中危漏洞1个") for t in para_init), para_init
    t_init = doc_init.tables[6]
    assert all(r.cells[3].text.strip() == "未修复" for r in t_init.rows[1:])

    # 复测报告：只统计未闭环，已修复绿色、已忽略灰色
    doc_ret = _build(tmp_path, vulns=vulns, meta={"is_retest": True})
    para_ret = [p.text.strip() for p in doc_ret.paragraphs]
    assert any(t.startswith("高危漏洞1个") for t in para_ret), para_ret
    assert any(t.startswith("中危漏洞0个") for t in para_ret), para_ret
    t_ret = doc_ret.tables[6]
    fixed_row = next(r for r in t_ret.rows[1:] if r.cells[2].text.strip() == "高危已修复")
    ignored_row = next(r for r in t_ret.rows[1:] if r.cells[2].text.strip() == "中危已忽略")
    unfixed_row = next(r for r in t_ret.rows[1:] if r.cells[2].text.strip() == "高危未修复")
    assert FIXED_STATUS_COLOR in _cell_run_colors(fixed_row.cells[3])
    assert IGNORED_STATUS_COLOR in _cell_run_colors(ignored_row.cells[3])
    assert FIXED_STATUS_COLOR not in _cell_run_colors(unfixed_row.cells[3])


def test_repair_ordered_list_rendered_once(tmp_path):
    """复现 SSRF：修复建议有序列表不得触发整段漏洞内容重复。"""
    vulns = [{"id": 1, "title": "网站链接预检接口 SSRF", "level": 20, "vul_type": 85,
              "status": VulStatus.UNFIXED, "is_retest": False}]
    sections = [{
        "title": "网站链接预检接口 SSRF",
        "vul_id": 1,
        "content_html": (
            "<p><strong>测试状态：</strong>初测</p>"
            "<p><strong>漏洞等级：</strong>高危</p>"
            "<p><strong>漏洞证明：</strong></p><p>内网回显仅出现一次</p>"
            "<p><strong>修复建议：</strong></p>"
            "<ol><li><p>限制私网地址</p></li><li><p>禁止重定向</p></li></ol>"
        ),
    }]
    doc = _build(tmp_path, vulns=vulns, sections=sections)
    texts = [p.text.strip() for p in doc.paragraphs]

    assert texts.count("修复建议：") == 1, texts
    assert sum("内网回显仅出现一次" in t for t in texts) == 1, texts
    assert sum("限制私网地址" in t for t in texts) == 1, texts
    assert any(t.startswith("1. 限制私网地址") for t in texts), texts


def test_repair_list_after_code_block_has_single_label(tmp_path):
    """复现任意文件上传：代码块后的修复建议列表不得重复输出标签。"""
    vulns = [{"id": 1, "title": "任意类型文件上传", "level": 30, "vul_type": 60,
              "status": VulStatus.FIXED, "is_retest": True}]
    sections = [{
        "title": "任意类型文件上传",
        "vul_id": 1,
        "content_html": (
            "<p><strong>测试状态：</strong>复测</p>"
            "<p><strong>漏洞证明：</strong></p>"
            "<pre><code>POST /upload HTTP/1.1\nHost: example.com</code></pre>"
            "<p><strong>修复建议：</strong></p>"
            "<ol><li><p>校验扩展名与 MIME</p></li><li><p>对象存储禁止内联渲染</p></li></ol>"
        ),
    }]
    doc = _build(tmp_path, vulns=vulns, sections=sections)
    texts = [p.text.strip() for p in doc.paragraphs]

    assert texts.count("修复建议：") == 1, texts
    assert sum("校验扩展名与 MIME" in t for t in texts) == 1, texts
    assert sum("POST /upload HTTP/1.1" in t for t in texts) == 1, texts


def test_html_fallback_rolls_back_partial_output(monkeypatch):
    """转换器部分写入后异常：先回滚半成品，再追加一次纯文本。"""
    from app.services import report_builder

    def broken_add_html(self, html, doc):
        doc.add_paragraph("半成品")
        raise RuntimeError("converter failed")

    monkeypatch.setattr(report_builder._ReportHtmlToDocx, "add_html_to_document", broken_add_html)
    doc = Document(settings.REPORT_TEMPLATE)
    _add_html(doc, "<p>唯一正文</p>")
    texts = [p.text.strip() for p in doc.paragraphs]

    assert "半成品" not in texts
    assert texts.count("唯一正文") == 1, texts


def test_detail_test_state_rewritten_by_is_retest(tmp_path):
    # 章节快照写「初测」，但漏洞已复测，导出应改写为「复测」
    vulns = [{"id": 1, "title": "复测漏洞", "level": 20, "vul_type": 10,
              "status": VulStatus.FIXING, "is_retest": True}]
    sections = [{"title": "复测漏洞", "vul_id": 1,
                 "content_html": "<p><strong>测试状态：</strong>初测</p>"}]
    doc = _build(tmp_path, vulns=vulns, sections=sections, meta={"is_retest": True})
    body = [p.text for p in doc.paragraphs]
    assert any("测试状态：复测" in t for t in body), body
    # 修复中 + 复测 = 复测未通过（标题后缀）
    h3 = [p.text for p in doc.paragraphs if p.style.name == "Heading 3"]
    assert any(t.endswith("（复测未通过）") for t in h3), h3


# ---------- 初测报告：修复中展示为「未修复」（仅展示层，状态码不变） ----------
def test_initial_report_fixing_displayed_as_unfixed(tmp_path):
    # 初测报告（meta 无 is_retest）：关联报告后漏洞自动流转为修复中(50)，
    # 但对外交付的初测报告中状态列/详情标题统一显示「未修复」
    vulns = [{"id": 1, "title": "SQL注入", "level": 20, "vul_type": 10,
              "status": VulStatus.FIXING, "is_retest": False}]
    sections = [{"title": "SQL注入", "vul_id": 1,
                 "content_html": "<p><strong>测试状态：</strong>初测</p>"}]
    doc = _build(tmp_path, vulns=vulns, sections=sections)
    table = doc.tables[6]
    assert table.rows[1].cells[3].text.strip() == "未修复"
    h3 = [p.text for p in doc.paragraphs if p.style.name == "Heading 3"]
    assert any(t.endswith("（未修复）") for t in h3), h3


def test_retest_report_fixing_status_unchanged(tmp_path):
    # 复测报告（meta.is_retest=True）：修复中且漏洞未经历复测 → 状态名保持「修复中」
    vulns = [{"id": 1, "title": "SQL注入", "level": 20, "vul_type": 10,
              "status": VulStatus.FIXING, "is_retest": False}]
    sections = [{"title": "SQL注入", "vul_id": 1,
                 "content_html": "<p><strong>测试状态：</strong>复测</p>"}]
    doc = _build(tmp_path, meta={"is_retest": True}, vulns=vulns, sections=sections)
    table = doc.tables[6]
    assert table.rows[1].cells[3].text.strip() == "修复中"
    h3 = [p.text for p in doc.paragraphs if p.style.name == "Heading 3"]
    assert any(t.endswith("（修复中）") for t in h3), h3


# ---------- 测试目标表：工单「被测系统URL」优先，为空回退资产聚合 ----------
def test_target_table_plan_urls_priority(tmp_path):
    assets = [{"name": "资产A",
               "public_urls": [{"url": "https://asset.example.com", "tag": 10}],
               "internal_urls": ["http://10.20.1.10:8080"]}]
    # 工单 target_urls 非空：以工单为准（URL/域名均取自工单列表）
    doc = _build(tmp_path, assets=assets, plan_urls=["https://plan.example.com/app"])
    table = doc.tables[4]
    assert table.rows[1].cells[1].text.strip() == "https://plan.example.com/app"
    assert table.rows[2].cells[1].text.strip() == "plan.example.com"
    # 工单 target_urls 为空：回退沿「漏洞→资产」聚合的URL
    doc2 = _build(tmp_path, assets=assets)
    table2 = doc2.tables[4]
    assert table2.rows[1].cells[1].text.strip() == "\n".join(
        ["https://asset.example.com", "http://10.20.1.10:8080"])
    # 域名格由全部URL推导 hostname；纯 IP（10.20.1.10）不计入域名
    assert table2.rows[2].cells[1].text.strip() == "asset.example.com"


def test_target_table_affected_url_fallback_root_and_ip_split(tmp_path):
    """无工单/资产 URL 时回退影响 URL，并拆成根 URL、域名与 IP。"""
    vulns = [{
        "affected_url": (
            "https://app.example.net/login?next=/home\n"
            "http://10.20.1.10:8080/admin"
        ),
    }]
    doc = _build(tmp_path, meta={"target_ip": ""}, vulns=vulns)
    table = doc.tables[4]
    assert table.rows[1].cells[1].text.strip() == (
        "https://app.example.net/\nhttp://10.20.1.10:8080/"
    )
    assert table.rows[2].cells[1].text.strip() == "app.example.net"
    assert table.rows[3].cells[1].text.strip() == "10.20.1.10"


def test_target_table_pure_ip_and_ipv6_domains_are_empty(tmp_path):
    """纯 IPv4/IPv6 站点的域名格为空，IP 格取 URL 主机。"""
    vulns = [{
        "affected_url": "http://10.20.1.10/a\nhttp://[2001:db8::1]:8443/b",
    }]
    doc = _build(tmp_path, vulns=vulns)
    table = doc.tables[4]
    assert table.rows[1].cells[1].text.strip() == (
        "http://10.20.1.10/\nhttp://[2001:db8::1]:8443/"
    )
    assert table.rows[2].cells[1].text.strip() == ""
    assert table.rows[3].cells[1].text.strip() == "10.20.1.10\n2001:db8::1"


def test_target_table_resolves_domain_ips_and_explicit_ip_wins(tmp_path, monkeypatch):
    """IP 为空时解析域名；显式填写 IP 时不覆盖。"""
    monkeypatch.setattr(
        report_targets,
        "resolve_host_ips",
        lambda host: ["203.0.113.8", "203.0.113.9"] if host == "dns.example.net" else [],
    )
    vulns = [{"affected_url": "https://dns.example.net/path"}]
    doc = _build(tmp_path, vulns=vulns)
    assert doc.tables[4].rows[3].cells[1].text.strip() == "203.0.113.8\n203.0.113.9"

    doc2 = _build(tmp_path, meta={"target_ip": "198.51.100.10"}, vulns=vulns)
    assert doc2.tables[4].rows[3].cells[1].text.strip() == "198.51.100.10"


def test_target_table_dns_failure_and_scheme_less_root(tmp_path):
    """解析失败不抛错；无协议影响 URL 按 http 根路径生成。"""
    vulns = [{"affected_url": "unresolved.example.net/a/b?x=1"}]
    doc = _build(tmp_path, vulns=vulns)
    table = doc.tables[4]
    assert table.rows[1].cells[1].text.strip() == "http://unresolved.example.net/"
    assert table.rows[2].cells[1].text.strip() == "unresolved.example.net"
    assert table.rows[3].cells[1].text.strip() == ""


def test_cover_second_line_is_project_name(tmp_path):
    doc = _build(tmp_path, meta={"project_name": "网上营业厅"})
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "网上营业厅" in texts


def test_update_fields_precedes_compat_anchor(tmp_path):
    doc = _build(tmp_path)
    settings_el = doc.settings.element
    children = list(settings_el)
    update = settings_el.find(qn("w:updateFields"))
    assert update is not None
    # updateFields 必须排在 hdrShapeDefaults / compat / rsids 等锚点之前
    anchor_tags = {qn(t) for t in (
        "w:hdrShapeDefaults", "w:footnotePr", "w:endnotePr",
        "w:compat", "w:rsids", "m:mathPr", "w:themeFontLang",
    )}
    anchors = [i for i, c in enumerate(children) if c.tag in anchor_tags]
    if anchors:
        assert children.index(update) < min(anchors)


def test_code_block_width_14cm_and_left_aligned(tmp_path):
    # 代码块显示宽度统一 14cm（左右缩进均分、块体居中），内容保持左对齐
    sections = [{
        "title": "代码块章节",
        "vul_id": None,
        "content_html": "<pre><code>print('hello')\nfor i in range(3):\n    print(i)</code></pre>",
    }]
    doc = _build(tmp_path, sections=sections)
    paras = _code_block_paras(doc)
    assert paras, "导出文档中未找到代码块段落"
    section = doc.sections[-1]
    content_w = int(section.page_width) - int(section.left_margin) - int(section.right_margin)
    target = int(Cm(14))
    for para in paras:
        left = int(para.paragraph_format.left_indent)
        right = int(para.paragraph_format.right_indent)
        # 左右缩进对称（水平居中）
        assert abs(left - right) <= 635, f"左右缩进不对称 {left}/{right} EMU"
        width = content_w - left - right
        # docx 缩进按 twip（1twip=635EMU）存储，允许 2 twip 舍入误差
        assert abs(width - target) <= 1270, f"代码块宽度 {width} EMU，目标 {target} EMU"
        # 块体居中靠对称缩进实现，内容不居中（保持左对齐）
        assert para.alignment != WD_ALIGN_PARAGRAPH.CENTER


def test_code_block_line_spacing_kept(tmp_path):
    # 章节行距统一 1.5 时跳过代码块，保持紧凑 1.0 行距
    sections = [{
        "title": "代码",
        "vul_id": None,
        "content_html": "<pre>line1\nline2</pre>",
    }]
    doc = _build(tmp_path, sections=sections)
    paras = _code_block_paras(doc)
    assert paras
    for para in paras:
        assert para.paragraph_format.line_spacing == 1.0


def test_body_image_centered_and_width_14cm(tmp_path):
    # 正文图片统一 14cm 宽且所在段落水平居中（跳过封面表格内图片）
    img = tmp_path / "shot.png"
    Image.new("RGB", (800, 600), "white").save(img)
    sections = [{
        "title": "图片章节",
        "vul_id": None,
        "content_html": f'<p><img src="{img}"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    body_shapes = [s for s in doc.inline_shapes if not _shape_in_table(s)]
    assert body_shapes, "未找到正文图片"
    for shape in body_shapes:
        node = shape._inline
        while node is not None and node.tag != qn("w:p"):
            node = node.getparent()
        assert Paragraph(node, doc).alignment == WD_ALIGN_PARAGRAPH.CENTER
        assert abs(int(shape.width) - int(Cm(14))) <= 1, f"图片宽度 {shape.width} EMU，目标 {int(Cm(14))} EMU"


# ---------- 复测封面标题 ----------
def test_mixed_text_and_image_paragraph_not_centered(tmp_path):
    # 回归：正文与图片混排时，文字段落不能被图片居中逻辑带偏。
    img = tmp_path / "mix.png"
    Image.new("RGB", (800, 600), "white").save(img)
    sections = [{
        "title": "混排图片章节",
        "vul_id": None,
        "content_html": f'<p>图片上一行文字<img src="{img}"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    text_para = next((p for p in doc.paragraphs if "图片上一行文字" in p.text), None)
    assert text_para is not None
    assert text_para.alignment != WD_ALIGN_PARAGRAPH.CENTER


def test_cover_retest_title(tmp_path):
    # 复测报告：首页第三行标题自动变更为「渗透测试复测报告」
    doc = _build(tmp_path, meta={"project_name": "统一门户系统", "is_retest": True})
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "渗透测试复测报告" in texts
    assert "渗透测试报告" not in texts


def test_cover_retest_title_with_customer(tmp_path):
    # 设置了客户时不得提前中断封面遍历：复测标题与系统名均须替换（回归：曾因 break 跳过后续占位）
    doc = _build(tmp_path, meta={
        "project_name": "统一门户系统", "customer": "测试客户", "is_retest": True,
    })
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "测试客户" in texts
    assert "统一门户系统" in texts
    assert "渗透测试复测报告" in texts
    assert "标准名称（邮件、台账）-系统名称（网页）" not in texts


def test_cover_normal_title_unchanged(tmp_path):
    # 初测报告：封面标题保持「渗透测试报告」
    doc = _build(tmp_path, meta={"project_name": "统一门户系统"})
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "渗透测试报告" in texts
    assert "渗透测试复测报告" not in texts


# ---------- 版本变更记录：时间=报告自身日期、修改人=发起导出账号 ----------
def test_version_records_use_export_time_and_generator(tmp_path):
    meta = {
        "project_name": "统一门户系统",
        "author": "报告作者甲",
        "generator": "导出账号乙",
        "report_records": [
            {"is_retest": False, "creator_name": "报告作者甲", "date": ""},
            {"is_retest": True, "creator_name": "轮次创建人", "date": ""},
        ],
    }
    doc = _build(tmp_path, meta=meta)
    table = doc.tables[1]
    rows = table.rows[2:4]  # 表头 r0/r1，数据行 V1.0 + V2.0
    dates = [r.cells[0].text.strip() for r in rows]
    modifiers = [r.cells[4].text.strip() for r in rows]
    today = tznow().strftime("%Y-%m-%d")
    assert all(d == today for d in dates), dates
    assert all(m == "导出账号乙" for m in modifiers), modifiers


def test_version_records_each_version_own_export_date(tmp_path):
    # 各版记录时间取各自对应报告自身的日期，不得被最后一次导出时间覆盖
    meta = {
        "project_name": "统一门户系统",
        "author": "报告作者甲",
        "generator": "导出账号乙",
        "report_records": [
            {"is_retest": False, "creator_name": "报告作者甲", "date": "2026-08-01"},
            {"is_retest": True, "creator_name": "轮次创建人", "date": "2026-08-07"},
        ],
    }
    doc = _build(tmp_path, meta=meta)
    table = doc.tables[1]
    rows = table.rows[2:4]  # V1.0 + V2.0
    dates = [r.cells[0].text.strip() for r in rows]
    versions = [r.cells[1].text.strip() for r in rows]
    assert dates == ["2026-08-01", "2026-08-07"], dates
    assert versions == ["V1.0", "V2.0"], versions


def test_version_records_fallback_when_dates_empty(tmp_path):
    # 报告 date 缺失（空串）：回退当前导出时间（today）
    meta = {
        "project_name": "统一门户系统",
        "author": "报告作者甲",
        "report_records": [
            {"is_retest": False, "creator_name": "报告作者甲", "date": "2026-08-01"},
            {"is_retest": True, "creator_name": "轮次创建人", "date": ""},
        ],
    }
    doc = _build(tmp_path, meta=meta)
    table = doc.tables[1]
    rows = table.rows[2:4]
    dates = [r.cells[0].text.strip() for r in rows]
    today = tznow().strftime("%Y-%m-%d")
    assert dates[0] == "2026-08-01"
    assert dates[1] == today, dates


def test_version_records_count_matches_retest_reports(tmp_path):
    # 回归：版本号严格按复测报告数量输出，与复测轮次/幽灵数据无关。
    # 仅 2 份复测报告（同创建人）→ V1.0 / V2.0 / V2.1，不得虚增到 V2.5
    meta = {
        "project_name": "统一门户系统",
        "report_records": [
            {"is_retest": False, "creator_name": "甲", "date": "2026-07-21"},
            {"is_retest": True, "creator_name": "乙", "date": "2026-07-28"},
            {"is_retest": True, "creator_name": "乙", "date": "2026-08-04"},
        ],
    }
    doc = _build(tmp_path, meta=meta)
    table = doc.tables[1]
    versions = [r.cells[1].text.strip() for r in table.rows[2:5]]
    notes = [r.cells[2].text.strip() for r in table.rows[2:5]]
    assert versions == ["V1.0", "V2.0", "V2.1"], versions
    assert notes == ["初测创建", "复测创建", "复测更新"], notes


def test_version_records_creator_change_bumps_major(tmp_path):
    # 复测报告创建人与上一份不同 → 主版本 +1（V3.0）
    meta = {
        "project_name": "统一门户系统",
        "report_records": [
            {"is_retest": False, "creator_name": "甲", "date": ""},
            {"is_retest": True, "creator_name": "乙", "date": ""},
            {"is_retest": True, "creator_name": "丙", "date": ""},
        ],
    }
    doc = _build(tmp_path, meta=meta)
    table = doc.tables[1]
    versions = [r.cells[1].text.strip() for r in table.rows[2:5]]
    assert versions == ["V1.0", "V2.0", "V3.0"], versions


# ---------- 测试时间与人员：参测人员首行取发起导出账号，其余取报告作者 ----------
def test_schedule_table_first_row_generator(tmp_path):
    # 发起人不在作者中：首行取 generator，其余按作者顺序
    doc = _build(tmp_path, meta={"project_name": "X", "author": "张三、李四", "generator": "王博宇"})
    table = doc.tables[5]
    names = [r.cells[0].text.strip() for r in table.rows[4:] if r.cells[0].text.strip()]
    assert names == ["王博宇", "张三", "李四"]


def test_schedule_table_generator_in_author_no_dup(tmp_path):
    # 发起人与作者重复：不重复，发起人仍为首行
    doc = _build(tmp_path, meta={"project_name": "X", "author": "王博宇、李四", "generator": "王博宇"})
    table = doc.tables[5]
    names = [r.cells[0].text.strip() for r in table.rows[4:] if r.cells[0].text.strip()]
    assert names == ["王博宇", "李四"]


def test_schedule_table_expand_rows_beyond_3(tmp_path):
    # 发起人 + 3 作者 = 4 人，模板仅 3 行，应自动克隆新增 1 行
    doc = _build(tmp_path, meta={"project_name": "X", "author": "张三、李四、王五", "generator": "赵六"})
    table = doc.tables[5]
    names = [r.cells[0].text.strip() for r in table.rows[4:] if r.cells[0].text.strip()]
    assert names == ["赵六", "张三", "李四", "王五"]
    # 发起人缺失时首行取报告作者
    doc2 = _build(tmp_path, meta={"project_name": "X", "author": "张三、李四"})
    table2 = doc2.tables[5]
    names2 = [r.cells[0].text.strip() for r in table2.rows[4:] if r.cells[0].text.strip()]
    assert names2 == ["张三", "李四"]


def test_schedule_table_auto_testers_keep_stored_order(tmp_path):
    """新报告名单在创建时固定，导出不得再把导出发起账号插到首行。"""
    doc = _build(tmp_path, meta={
        "project_name": "X",
        "author": "邢博宇、刘子帅、许宁安",
        "generator": "薛田泽",
        "auto_testers": True,
    })
    table = doc.tables[5]
    names = [r.cells[0].text.strip() for r in table.rows[4:] if r.cells[0].text.strip()]
    assert names == ["邢博宇", "刘子帅", "许宁安"]


# ---------- 无漏洞报告：风险问题汇总以 \ 填充 ----------
def test_no_vuln_summary_backslash_fill(tmp_path):
    doc = _build(tmp_path, meta={"project_name": "X"})
    table = doc.tables[6]
    row = table.rows[1]
    assert [c.text for c in row.cells] == ["\\", "\\", "\\", "\\"]


# ---------- 图片导出：缺失图片不产生 <image:> 链接占位 ----------
def test_missing_image_removed_not_placeholder(tmp_path):
    sections = [{
        "title": "缺失图片章节",
        "vul_id": None,
        "content_html": '<p>正文内容<img src="/storage/uploads/images/not_exist_xyz.png"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    body = [p.text for p in doc.paragraphs]
    assert not any(t.strip().startswith("<image:") for t in body), body
    assert any("正文内容" in t for t in body), body


# ---------- 图片导出回归：/storage/ 真实图片必须本地化并嵌入 ----------
def test_storage_image_localized_and_embedded(tmp_path, monkeypatch):
    """回归：v1.1.0 _localize_images 取错正则分组（group(1) 是引号）且 repl 返回 src="..."
    导致 /storage/ 图片全部丢失。真实存在的 storage 图片必须本地化并内嵌到 docx。"""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    img_dir = tmp_path / "uploads" / "images"
    img_dir.mkdir(parents=True)
    Image.new("RGB", (800, 600), "white").save(img_dir / "ab12cd34.png")
    sections = [{
        "title": "图片章节",
        "vul_id": None,
        "content_html": '<p>正文<img src="/storage/uploads/images/ab12cd34.png"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    body_shapes = [s for s in doc.inline_shapes if not _shape_in_table(s)]
    assert body_shapes, "未找到正文图片：/storage/ 图片未被本地化嵌入 docx"


def test_localize_images_keeps_img_tag_and_matches_real_file(tmp_path, monkeypatch):
    """回归：本地化后必须保留完整 <img> 标签（此前 repl 返回 src="..." 丢 <img 与 >），
    且 src 指向 storage 下真实存在的文件。"""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    img_dir = tmp_path / "uploads" / "images"
    img_dir.mkdir(parents=True)
    Image.new("RGB", (10, 10), "white").save(img_dir / "a1b2c3.png")
    out = _localize_images('<img src="/storage/uploads/images/a1b2c3.png">')
    assert out.startswith("<img "), out
    assert out.endswith(">"), out
    local_src = out[out.find('src="') + 5:out.rfind('"')]
    assert Path(local_src).is_file(), out


# ---------- 测试目标表：被测系统域名过滤纯 IP ----------
def test_target_table_domains_filter_ip(tmp_path):
    """被测系统域名：URL 的 hostname 为纯 IP 时不展示，仅保留真实域名。"""
    assets = [{
        "name": "纯IP系统",
        "public_urls": [],
        "internal_urls": ["https://www.example.com", "10.20.1.10", "https://oa.example.com"],
    }]
    doc = _build(tmp_path, assets=assets)
    table4 = doc.tables[4]
    assert "10.20.1.10" in table4.rows[1].cells[1].text  # 被测系统URL仍含 IP
    assert table4.rows[2].cells[1].text.strip() == "www.example.com\noa.example.com"


# ---------- 封面/版本记录日期：优先取报告时间 ----------
def test_cover_and_version_date_use_report_time(tmp_path):
    """封面日期与版本变更记录日期：meta.report_time 优先（导入报告=标题日期），而非当前时间。"""
    from datetime import datetime

    meta = {
        "project_name": "统一门户系统",
        "report_time": datetime(2026, 7, 1, 14, 0),
        "author": "测试作者",
        "testers": [],
        "report_records": [{"is_retest": False, "creator_name": "测试作者", "date": "2026-07-01"}],
    }
    doc = _build(tmp_path, meta=meta)
    # 封面日期：2026年07月01日
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert any("2026年07月01日" in t for t in texts), texts
    # 版本变更记录 V1.0 日期
    table1 = doc.tables[1]
    cells = [c.text.strip() for c in table1.rows[2].cells]
    assert cells[0] == "2026-07-01", cells


# ---------- 复测详情单一权威源：章节正文不内嵌，导出统一按漏洞字段追加一次 ----------
def test_vuln_section_html_excludes_retest():
    """章节快照不再内嵌复测详情（避免与复测详情面板重复、且快照不会随复测更新）。"""
    class _V:
        is_retest = True
        level = 20
        affected_url = "http://a.com/x"
        description_html = "<p>描述</p>"
        reproduce_html = ""
        solution_html = ""
        retest_html = "<p>复测内容</p>"

    html = _vuln_section_html(_V())
    assert "复测详情" not in html
    assert "复测内容" not in html
    assert "描述" in html


def test_strip_embedded_retest():
    """历史内嵌段剥离：默认丢弃末尾段；提供 retest_html 时保留其后手工追加内容。"""
    from app.services.report_html import strip_embedded_retest

    assert strip_embedded_retest("") == ""
    assert strip_embedded_retest("<p>正文</p>") == "<p>正文</p>"
    legacy = "<p>正文</p><p><strong>复测详情：</strong></p><p>旧复测</p>"
    assert strip_embedded_retest(legacy) == "<p>正文</p>"
    # 精确边界：复测段之后仍有手工追加内容时只删除复测段本身
    with_tail = "<p>正文</p><p><strong>复测详情：</strong></p><p>旧复测</p><p>补充说明</p>"
    assert strip_embedded_retest(with_tail, "<p>旧复测</p>") == "<p>正文</p><p>补充说明</p>"


def test_export_retest_detail_single_and_latest(tmp_path):
    """回归：章节快照内嵌旧复测详情时，导出只保留漏洞字段中的最新复测详情一份。"""
    vulns = [{
        "id": 1, "title": "明文传输", "level": 40, "vul_type": 10, "status": 60,
        "affected_url": "", "is_retest": True, "retest_html": "<p>最新复测结论</p>",
    }]
    sections = [{
        "title": "明文传输", "vul_id": 1,
        "content_html": (
            "<p><strong>测试状态：</strong>初测</p><p><strong>漏洞描述：</strong></p><p>正文</p>"
            "<p><strong>复测详情：</strong></p><p>旧复测内容</p>"
        ),
    }]
    doc = _build(tmp_path, vulns=vulns, sections=sections, meta={"is_retest": True})
    texts = [p.text for p in doc.paragraphs]
    assert sum(1 for t in texts if "复测详情" in t) == 1, texts
    blob = "\n".join(texts)
    assert "最新复测结论" in blob
    assert "旧复测内容" not in blob


def test_export_retest_detail_appended_when_absent(tmp_path):
    """章节快照不含复测详情时，导出仍须追加漏洞字段的复测详情（缺失会丢内容）。"""
    vulns = [{
        "id": 1, "title": "越权", "level": 20, "vul_type": 10, "status": 60,
        "affected_url": "", "is_retest": True, "retest_html": "<p>复测已修复</p>",
    }]
    sections = [{"title": "越权", "vul_id": 1, "content_html": "<p>正文</p>"}]
    doc = _build(tmp_path, vulns=vulns, sections=sections, meta={"is_retest": True})
    blob = "\n".join(p.text for p in doc.paragraphs)
    assert "复测详情" in blob
    assert "复测已修复" in blob


# ---------- SSRF 修复：远程图片/CSS 不再交由 HTML 转换器抓取 ----------
def test_drop_unresolvable_images_removes_remote_urls(tmp_path, monkeypatch):
    """_drop_unresolvable_images 只保留本地已存在文件：远程 http(s) 一律移除。"""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    local = tmp_path / "uploads" / "images" / "keep.png"
    local.parent.mkdir(parents=True)
    Image.new("RGB", (4, 4), "white").save(local)

    assert _drop_unresolvable_images('<img src="http://169.254.169.254/latest/meta-data/">') == ""
    assert _drop_unresolvable_images('<img src="https://example.com/a.png">') == ""
    assert _drop_unresolvable_images('<p>x<img src="/storage/uploads/images/missing.png"></p>') == "<p>x</p>"
    assert "<img" in _drop_unresolvable_images(f'<img src="{local}">')


def test_remote_image_dropped_from_export(tmp_path, monkeypatch):
    """回归：远程图片不得进入导出文档（此前会由 HTML 转换器出站抓取）。"""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    sections = [{
        "title": "远程图片章节", "vul_id": None,
        "content_html": '<p>正文<img src="http://100.64.0.1/probe.png"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    assert not [s for s in doc.inline_shapes if not _shape_in_table(s)], "远程图片不应被嵌入导出文档"
    body = [p.text for p in doc.paragraphs]
    assert not any(t.strip().startswith("<image:") for t in body), body
    assert any("正文" in t for t in body), body


def test_external_css_is_dropped_before_export(tmp_path, monkeypatch):
    """回归：新库支持外部 CSS，但 Talos 导出边界必须剥离 link/style，禁止出站。"""
    calls: list[str] = []

    def fake_urlopen(url, *args, **kwargs):
        calls.append(str(url))
        raise RuntimeError("external CSS must not be fetched")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    sections = [{
        "title": "CSS 安全章节",
        "vul_id": None,
        "content_html": (
            '<link rel="stylesheet" href="http://169.254.169.254/meta.css">'
            "<style>p { color: red; }</style><p>CSS 正文</p>"
        ),
    }]
    doc = _build(tmp_path, sections=sections)

    assert calls == []
    assert any(p.text.strip() == "CSS 正文" for p in doc.paragraphs)


def test_absolute_self_url_image_still_embedded(tmp_path, monkeypatch):
    """指向本平台自身的绝对 URL（生产存量形态）仍本地化并嵌入，修复不损版式。"""
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    img_dir = tmp_path / "uploads" / "images"
    img_dir.mkdir(parents=True)
    name = "9fefc627bf1b4926b6fb4cf13aef7a4d.png"
    Image.new("RGB", (20, 20), "red").save(img_dir / name)
    sections = [{
        "title": "绝对URL图片", "vul_id": None,
        "content_html": f'<p>图<img src="http://1.15.101.44:27012/storage/uploads/images/{name}"></p>',
    }]
    doc = _build(tmp_path, sections=sections)
    assert [s for s in doc.inline_shapes if not _shape_in_table(s)], (
        "指向本平台自身的绝对 URL 图片应仍被本地化嵌入"
    )
