"""报告域模型：章节、报告元信息、导出任务与相似性检查。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import HtmlStr, ReportBrief
from .vuln import VulIn


class SectionIn(BaseModel):
    id: int | None = None
    order: int = 0
    title: str = ""
    content_html: HtmlStr = ""
    content_json: dict | None = None
    vul_id: int | None = None


class SectionOut(SectionIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class PlanReportBrief(ReportBrief):
    """测试计划流程中的报告摘要：附带该报告所含漏洞的闭环进度与复测状态（派生字段，不落库）。

    供工单流程抽屉区分「本报告漏洞已全部完成」与「仍有未闭环漏洞」的报告；
    闭环口径与工单复测状态判定一致（已修复 / 已忽略视为已完成）。
    """

    vul_total: int = 0  # 报告章节关联的漏洞总数
    vul_closed: int = 0  # 其中已完成（已修复/已忽略）的数量
    all_closed: bool = False  # 是否全部完成（vul_total > 0 且全部已完成）
    is_retest: bool = False  # 报告自身是否为复测报告（标题含「复测」）
    # none 未发起复测 / ongoing 复测中 / done 复测完成（见 plan_service.retest_state_of）
    retest_state: str = "none"


class ReportMetaIn(BaseModel):
    title: str
    project_name: str = ""
    customer: str = ""
    author: str = ""
    test_start: str = ""
    test_end: str = ""
    target_ip: str = ""
    test_account: str = ""  # 被测测试账号（导出模板测试目标表第 5 行）


class ReportSaveIn(ReportMetaIn):
    revision: int = 0
    sections: list[SectionIn] = []


class ReportPlanBindIn(BaseModel):
    testing_plan_id: int
    revision: int


class ReportOut(ReportMetaIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version: int = 1
    revision: int = 0
    actual_mandays: float = 0  # 实际人天（自动计算：结束日期 - 开始日期）
    testing_plan_id: int | None = None
    round_id: int | None = None
    snapshot_frozen: bool = False
    source_import_batch_id: int | None = None
    creator_id: int | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None
    sections: list[SectionOut] = []


class ReportListOut(ReportMetaIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version: int = 1
    revision: int = 0
    actual_mandays: float = 0  # 实际人天（自动计算：结束日期 - 开始日期）
    testing_plan_id: int | None = None
    round_id: int | None = None
    snapshot_frozen: bool = False
    source_import_batch_id: int | None = None
    ticket_id: str = ""  # 关联工单号（由关联渗透测试工单提供，未关联为空）
    ticket_system_name: str = ""  # 关联工单的测试系统名称
    plan_origin: str = ""  # manual / import_auto
    # none 未发起复测 / ongoing 复测中 / done 复测完成（见 plan_service.retest_state_of）
    retest_state: str = "none"
    create_time: datetime | None = None
    update_time: datetime | None = None


class ExportJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: int
    title: str = ""  # 导出时的报告名快照
    fmt: str
    status: str
    error: str = ""
    toc_auto_updated: bool = False  # 目录域是否已自动更新（当前恒为 False，前端据此提示手动更新域）
    # P1-4 模板中心：本次导出使用的模板（template_id 为空表示包内默认模板）
    template_id: int | None = None
    template_name: str = ""
    template_version: int = 0
    create_time: datetime | None = None
    finish_time: datetime | None = None
    has_file: bool = False  # 是否存在可下载的导出文件（导入自动生成的记录无实际文件）

    @model_validator(mode="before")
    @classmethod
    def _derive_has_file(_cls, data):
        # 兼容 from_attributes 的 ORM 实例与普通 dict 两种输入
        if isinstance(data, BaseModel):
            source = data.__dict__
        elif isinstance(data, dict):
            source = data
        else:
            source = getattr(data, "__dict__", {}) or {}
        has_file = bool(source.get("file_path"))
        if isinstance(data, dict):
            data["has_file"] = has_file
            return data
        return {**source, "has_file": has_file}


class DownloadTicketIn(BaseModel):
    """申请报告原生下载凭证：单文件与批量共用。"""

    job_ids: list[int] = Field(min_length=1, max_length=200)


class DownloadTicketOut(BaseModel):
    """短时下载地址：URL 只含随机 ticket，真正的凭证在 HttpOnly Cookie。"""

    url: str
    filename: str
    expires_in: int


class ExportCheckIn(BaseModel):
    """导出前重复判断请求：指定导出格式。"""

    fmt: str = "docx"


class ExportCheckOut(BaseModel):
    """导出前重复判断结果：报告内容与最近一次成功导出完全一致则 duplicate=True。

    提示信息附带重复导出的具体内容（报告标题/格式/版本）与已存在记录的时间、状态，
    供前端展示「继续导出 / 取消」确认。
    """

    duplicate: bool = False
    # 手动导出完整性提醒字段代码：author / test_period / target_ip / test_account
    missing_fields: list[str] = []
    report_id: int | None = None
    report_title: str = ""
    fmt: str = ""
    last_job_id: int | None = None
    last_time: datetime | None = None
    last_status: str = ""
    last_version: int | None = None
    last_file_name: str = ""
    last_file_size: int | None = None


class BatchExportIn(BaseModel):
    """批量导出请求。"""

    report_ids: list[int]
    fmt: str = "docx"


class BatchExportCheckIn(BaseModel):
    """批量导出前完整性检查请求。"""

    report_ids: list[int]


class ReportExportCheckOut(BaseModel):
    """单份报告的批量导出前检查结果。"""

    report_id: int
    title: str = ""
    missing_fields: list[str] = []


class ReportVulnStateOut(BaseModel):
    """报告关联漏洞的状态字段视图（报告编辑页下拉框表单与复测编辑面板用）。"""

    vul_id: int
    title: str = ""
    status: int = 10
    level: int = 30
    vul_type: int = 75
    layer: int = 10
    is_retest: bool = False
    retest_html: str = ""
    retest_json: dict | None = None
    can_edit: bool = False
    can_retest: bool = False
    retest_action: str | None = None
    active_round_id: int | None = None
    snapshot_frozen: bool = False
    display_status_label: str = ""


class RetestBatchIn(BaseModel):
    target_vul_ids: list[int] | None = None
    src_report_id: int | None = None


class RetestBaselineCandidateOut(BaseModel):
    vul_id: int
    title: str
    baseline_status: int
    baseline_status_label: str
    baseline_is_retest: bool = False
    live_status: int


class RetestBatchOut(BaseModel):
    round_id: int
    round_no: int
    report_id: int | None = None
    report_title: str = ""
    vul_ids: list[int] = Field(default_factory=list)


class VoidRetestBatchIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ReportVulnBatchCreateIn(BaseModel):
    revision: int
    vulns: list[VulIn] = Field(min_length=1)


class ReportSimilarityIn(BaseModel):
    """再次生成报告前的高度相似性检查请求。"""

    title: str = Field(min_length=1, max_length=255)
    vul_ids: list[int] = []
    testing_plan_id: int | None = None


class ReportSimilarityOut(BaseModel):
    """相似性检查结果：与历史报告在「基础信息 + 所选漏洞最后编辑时间」上完全一致即高度相似。"""

    similar: bool = False
    matched_reports: list[ReportBrief] = []
