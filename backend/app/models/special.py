"""专项管理：远程检测 / 测试计划 / 春耕行动。"""
from datetime import datetime

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Table, Text,
    UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.constants import NONPEN_ITEMS
from app.core.ticket_id import derive_ticket_id
from app.core.timeutil import now
from app.db import Base
from app.models.business import Asset, Vul
from app.models.user import User

# 工单ID（显示编号）的数据库表达式：与 `core.ticket_id.derive_ticket_id` 严格同口径 ——
# 手动指定值优先；否则 receive_time(YYYY-MM-DD) 去掉横线取前 8 位 + '-' + ticket_seq，
# 两者皆无则 NULL（NULL 不参与唯一索引，故「无编号」的记录可任意多条）。
# 该表达式用于两个工单表的唯一索引，是「并发写入也不会产生重复工单ID」的数据库级兜底
# （P0-2：仅靠请求前查询无法防止两个并发请求同时通过校验）。
_TICKET_NO_EXPR = (
    "coalesce(nullif(ticket_id_manual, ''), "
    "case when receive_time <> '' and ticket_seq <> 0 "
    "then substr(replace(receive_time, '-', ''), 1, 8) || '-' || cast(ticket_seq as varchar) end)"
)

# 漏扫基线「仅可进行」的 SQL 侧判定用表达式索引（P0-4）。
# 与 `services/plan_query.nonpen_actionable_condition` **必须逐字一致**：表达式索引只有在
# 查询表达式与索引表达式结构相同时才会被规划器采信（键名内联为字面量，走参数的写法无效）。
# 三个键各自建索引后，`(a) OR (b) OR (c)` 可由 BitmapOr 组合多个索引扫描。
_NONPEN_ITEM_STATUS_INDEXES = tuple(
    (f"ix_nonpen_plans_item_{key}", f"(items -> '{key}' ->> 'status')") for key in NONPEN_ITEMS
)

# 春耕行动-漏洞多对多关联表
spring_action_vulns = Table(
    "spring_action_vulns",
    Base.metadata,
    Column("spring_action_id", ForeignKey("spring_actions.id", ondelete="CASCADE"), primary_key=True),
    Column("vul_id", ForeignKey("vulns.id"), primary_key=True),
    UniqueConstraint("spring_action_id", "vul_id", name="uq_spring_action_vul"),
)

# 测试计划-测试人员（认领者）多对多关联表
testing_plan_testers = Table(
    "testing_plan_testers",
    Base.metadata,
    Column("testing_plan_id", ForeignKey("testing_plans.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    # 仅记录本次改动后的新认领顺序；历史关联保持 NULL，读取时按 user_id 兜底排序
    Column("claim_order", Integer, nullable=True),
    UniqueConstraint("testing_plan_id", "user_id", name="uq_testing_plan_tester"),
    UniqueConstraint("testing_plan_id", "claim_order", name="uq_testing_plan_tester_order"),
)


class RemoteTesting(Base):
    """远程检测记录（2026-08-14 按通报口径重构，2026-09-11 关联资产台账与漏洞库）。

    表单项对应通报列表：通报时间 / 系统名称 / 部门 / 资产归属 / 被通报单位 / 是否外部项目 /
    漏洞名称 / 漏洞类型 / 申诉状态 / 申诉报告(附件) / 申诉方式。
    申诉报告不再关联报告中心，改为附件上传（appeal_file_* 字段）。

    关联口径（2026-09-11）：
    - asset_id 指向资产台账，系统名称与部门由所选资产带出（仍可手工修正）；
    - vuln_id 指向漏洞库，漏洞名称与漏洞类型派生展示；录入新漏洞时由 API 创建后回填。
    - vuln_name / vuln_type 为历史文本快照，关联漏洞存在时不再作为展示来源，仅兜底旧数据。
    """

    __tablename__ = "remote_testings"

    id: Mapped[int] = mapped_column(primary_key=True)
    notice_time: Mapped[str] = mapped_column(String(32), default="")  # 通报时间（YYYY-MM）
    system_name: Mapped[str] = mapped_column(String(128), index=True)
    department: Mapped[str] = mapped_column(String(128), default="")  # 部门（选资产自动带出）
    asset_belong: Mapped[str] = mapped_column(String(128), default="")  # 资产归属
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True, index=True)  # 关联资产台账
    notified_unit: Mapped[str] = mapped_column(String(128), default="")  # 被通报单位
    is_external: Mapped[bool] = mapped_column(Boolean, default=False)  # 是否外部项目
    vuln_name: Mapped[str] = mapped_column(String(255), default="")  # 漏洞名称（历史文本快照）
    vuln_type: Mapped[str] = mapped_column(String(64), default="")  # 漏洞类型（历史文本快照）
    vuln_id: Mapped[int | None] = mapped_column(ForeignKey("vulns.id"), nullable=True, index=True)  # 关联漏洞库
    # 申诉状态：''未申诉 / success申诉成功 / fail申诉失败
    appeal_status: Mapped[str] = mapped_column(String(16), default="")
    appeal_method: Mapped[str] = mapped_column(String(64), default="")  # 申诉方式
    appeal_file_name: Mapped[str] = mapped_column(String(255), default="")  # 申诉报告附件原始文件名
    appeal_file_path: Mapped[str] = mapped_column(String(512), default="")  # 附件存储相对路径（storage/ 下）
    appeal_file_size: Mapped[int] = mapped_column(Integer, default=0)  # 附件大小（字节）
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, default=now)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    asset: Mapped[Asset | None] = relationship(lazy="selectin")
    vuln: Mapped[Vul | None] = relationship(lazy="selectin")


class TestingPlan(Base):
    """测试计划。status 见 constants.TESTING_PLAN_STATUS。"""

    __tablename__ = "testing_plans"
    # 显示编号（手动值或接收日期+当日序号）在库内唯一：并发创建时由数据库兜底拒绝重复
    __table_args__ = (Index("uq_testing_plans_ticket_no", text(_TICKET_NO_EXPR), unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    system_name: Mapped[str] = mapped_column(String(128), index=True)
    plan_name: Mapped[str] = mapped_column(String(128), default="")  # 测试计划名称，与测试系统区分
    test_type: Mapped[str] = mapped_column(String(64), default="")
    # 高频筛选字段索引（P0-4）：部门 / 接收时间 / 状态是列表与统计的主要过滤维度
    department: Mapped[str] = mapped_column(String(128), default="", index=True)
    receive_time: Mapped[str] = mapped_column(String(32), default="", index=True)
    ticket_time: Mapped[str] = mapped_column(String(32), default="")  # 工单提起时间
    ticket_seq: Mapped[int] = mapped_column(Integer, default=0)  # 当日录入次序，配合 receive_time 生成 ticket_id
    ticket_id_manual: Mapped[str] = mapped_column(String(64), default="")  # 手动指定的工单ID，优先于自动生成
    # 工单来源：manual 人工创建；import_auto 报告导入时按系统名隐式创建（可被重新关联后清理）
    origin: Mapped[str] = mapped_column(String(16), default="manual", server_default="manual")
    source_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    first_test_done_time: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[int] = mapped_column(Integer, default=10, index=True)
    retest_notice_time: Mapped[str] = mapped_column(String(32), default="")
    retest_done_time: Mapped[str] = mapped_column(String(32), default="")
    stat_critical: Mapped[int] = mapped_column(Integer, default=0)
    stat_high: Mapped[int] = mapped_column(Integer, default=0)
    stat_medium: Mapped[int] = mapped_column(Integer, default=0)
    stat_low: Mapped[int] = mapped_column(Integer, default=0)
    est_mandays: Mapped[float] = mapped_column(Float, default=0)  # 预估人天
    actual_mandays: Mapped[float] = mapped_column(Float, default=0)  # 实际人天
    # 实际人天手动修正标志：修正后不再被初测报告自动覆盖；取消修正后恢复自动计算
    actual_mandays_override: Mapped[bool] = mapped_column(Boolean, default=False)
    asset_ids: Mapped[list | None] = mapped_column(JSON, default=list)  # 关联资产ID数组，前置至计划编制
    target_urls: Mapped[list | None] = mapped_column(JSON, default=list)  # 被测系统URL，报告「测试目标」优先数据源
    detail: Mapped[str] = mapped_column(Text, default="")  # 测试人员、数据来源等
    # 无漏洞闭环：确认「测试通过（未发现安全漏洞）」时记录的测试结论，重开计划时保留以便追溯
    no_vul_conclusion: Mapped[str] = mapped_column(Text, default="")
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, default=now)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    testers: Mapped[list[User]] = relationship(
        secondary=testing_plan_testers,
        lazy="selectin",
        order_by=(
            testing_plan_testers.c.claim_order.asc().nulls_first(),
            testing_plan_testers.c.user_id.asc(),
        ),
    )
    vuls: Mapped[list[Vul]] = relationship(
        primaryjoin="Vul.testing_plan_id == TestingPlan.id",
        foreign_keys="Vul.testing_plan_id",
        viewonly=True,
        lazy="selectin",
    )
    retest_rounds: Mapped[list["TestingPlanRetestRound"]] = relationship(
        back_populates="plan",
        order_by="TestingPlanRetestRound.round_no",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    # 反向展示已关联报告（Report.testing_plan_id 外键）。删除计划时在 API 层解除外键，故 viewonly。
    reports: Mapped[list["Report"]] = relationship(  # noqa: F821
        primaryjoin="Report.testing_plan_id == TestingPlan.id",
        foreign_keys="Report.testing_plan_id",
        viewonly=True,
        order_by="Report.id",
        lazy="selectin",
    )

    @property
    def tester_ids(self) -> list[int]:
        return [u.id for u in self.testers]

    @property
    def retest_round_count(self) -> int:
        return len(self.retest_rounds)

    @property
    def ticket_id(self) -> str:
        """工单ID：优先返回手动指定值；否则按需求接收日期自动生成 YYYYMMDD-N。"""
        return derive_ticket_id(self.ticket_id_manual, self.receive_time, self.ticket_seq)


class TicketSeqCounter(Base):
    """工单当日序号计数器（P0-2 并发加固）。

    为什么需要独立表：`ticket_seq` 原先按「查询当日最大序号 + 1」分配，两个并发请求会读到
    同一个最大值，从而分配出重复序号（进而生成重复工单ID）。本表以 `receive_date` 为主键，
    分配时用 `INSERT ... ON CONFLICT DO UPDATE SET last_seq = GREATEST(...) + 1 RETURNING`
    单条语句完成「加锁 + 自增 + 取值」，`testing_plans` 与 `nonpen_plans` 共用同一行，
    保证同日编号分配**原子且单调**（跨表也不重号）。

    last_seq 只增不减：删除工单后序号不复用（与既有「自动分配仅单调递增」口径一致）。
    """

    __tablename__ = "ticket_seq_counters"

    receive_date: Mapped[str] = mapped_column(String(32), primary_key=True)  # YYYY-MM-DD
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class TestingPlanRetestRound(Base):
    """测试计划复测轮次记录：每次发起复测新增一轮，全部漏洞闭环后打完成点。

    report_id 记录触发该轮次的复测报告：删除该报告时回退对应轮次，保证复测轮数与报告一致。
    """

    __tablename__ = "testing_plan_retest_rounds"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("testing_plans.id", ondelete="CASCADE"), index=True)
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, index=True,
    )  # 触发轮次的复测报告ID，删除该报告时回退对应轮次
    src_report_id: Mapped[int | None] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, index=True,
    )  # 发起本轮的**源报告**（初测报告）ID：供报告维度判定「该报告是否已发起复测」
    round_no: Mapped[int] = mapped_column(Integer, default=1)
    is_branch: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    target_vul_ids: Mapped[list | None] = mapped_column(JSON, default=list)
    prev_status_map: Mapped[dict | None] = mapped_column(JSON, default=dict)
    start_time: Mapped[datetime] = mapped_column(DateTime, default=now)
    done_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(255), default="")  # 触发来源，如报告发起/手动流转
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    __table_args__ = (
        Index(
            "uq_retest_round_active_plan",
            "plan_id",
            unique=True,
            postgresql_where=text("done_time IS NULL"),
        ),
    )

    plan: Mapped[TestingPlan] = relationship(back_populates="retest_rounds")


class NonpenPlan(Base):
    """漏扫基线工单：主机/Web/基线扫描类测试，与测试计划平级、独立统计。

    - 工单ID（ticket_id）与测试计划共享当日序号序列：ticket_seq / ticket_id_manual
      语义与 TestingPlan 完全一致（手动指定优先，否则 receive_time 日期 + 当日序号）。
    - items 为 JSON 容器：{key: {status, first_times, retest_times}}，三类测试项
      （baseline/host/web）独立流转：未开始→初测中→初测完成→复测中→复测完成，
      任意阶段可忽略（ignored，取消忽略回未开始且次数清零）；未勾选项 status='ignored'。
    - testing_plan_id 非空表示由「测试计划」联动创建（列表展示「联动」角标）：
      编辑公共字段与来源测试计划双向同步，删除任一方互相级联。
    - 不关联漏洞/报告/人天，保持扫描类业务逻辑独立。
    """

    __tablename__ = "nonpen_plans"
    # 与 testing_plans 同口径的显示编号唯一索引（两表各自唯一 + 共享当日序号序列 = 全局不重复）
    # + 「仅可进行」的 items 表达式索引（P0-4）
    __table_args__ = (
        Index("uq_nonpen_plans_ticket_no", text(_TICKET_NO_EXPR), unique=True),
        *(Index(name, text(expr)) for name, expr in _NONPEN_ITEM_STATUS_INDEXES),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_name: Mapped[str] = mapped_column(String(128), default="")  # 计划名称，与测试系统区分
    system_name: Mapped[str] = mapped_column(String(128), index=True)
    test_type: Mapped[str] = mapped_column(String(64), default="")
    department: Mapped[str] = mapped_column(String(128), default="")
    ticket_time: Mapped[str] = mapped_column(String(32), default="")  # 工单提起时间
    receive_time: Mapped[str] = mapped_column(String(32), default="")  # 需求接收时间
    ticket_seq: Mapped[int] = mapped_column(Integer, default=0)  # 当日序号（与测试计划共享序列）
    ticket_id_manual: Mapped[str] = mapped_column(String(64), default="")  # 手动指定工单ID
    asset_ids: Mapped[list | None] = mapped_column(JSON, default=list)  # 关联资产ID数组
    items: Mapped[dict | None] = mapped_column(JSON, default=dict)  # 测试项状态与次数容器
    testing_plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("testing_plans.id"), nullable=True, index=True,
    )  # 联动来源测试计划ID
    detail: Mapped[str] = mapped_column(Text, default="")  # 详细描述
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, default=now)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    @property
    def ticket_id(self) -> str:
        """工单ID：优先返回手动指定值；否则按需求接收日期自动生成 YYYYMMDD-N（与测试计划同序列）。"""
        return derive_ticket_id(self.ticket_id_manual, self.receive_time, self.ticket_seq)

    @property
    def linked(self) -> bool:
        """是否由测试计划联动创建（列表展示「联动」角标）。"""
        return self.testing_plan_id is not None

    @property
    def actionable(self) -> bool:
        """「可进行」判定：存在至少一个非忽略测试项处于可测试状态（未开始/初测中/复测中）。
        初测完成不视作可进行——测试人员在等待业务系统提交复测，无测试人员可执行的操作。"""
        for state in (self.items or {}).values():
            if state.get("status") in ("not_started", "testing", "retesting"):
                return True
        return False


class SpringAction(Base):
    """春耕行动记录。"""

    __tablename__ = "spring_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_no: Mapped[str] = mapped_column(String(128), index=True)  # 原始报告编号
    system_name: Mapped[str] = mapped_column(String(128), default="")
    year: Mapped[str] = mapped_column(String(8), default="")  # 年度，如 2026
    phase: Mapped[str] = mapped_column(String(64), default="")  # 阶段，如 第一阶段
    asset_reason: Mapped[str] = mapped_column(String(255), default="")  # 资产认定原因
    appeal_success: Mapped[bool] = mapped_column(Boolean, default=False)
    est_score_deduction: Mapped[float] = mapped_column(Float, default=0)  # 预估扣分数值
    score_deduction: Mapped[float] = mapped_column(Float, default=0)  # 最终扣分数值
    doc_no: Mapped[str] = mapped_column(String(128), default="")  # 对应公文文号
    report_file_name: Mapped[str] = mapped_column(String(255), default="")  # 原始报告附件原始文件名
    report_file_path: Mapped[str] = mapped_column(String(512), default="")  # 原始报告附件存储相对路径（storage/ 下）
    report_file_size: Mapped[int] = mapped_column(Integer, default=0)  # 原始报告附件大小（字节）
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, default=now)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    vuls: Mapped[list[Vul]] = relationship(secondary=spring_action_vulns, lazy="selectin")

    @property
    def vul_ids(self) -> list[int]:
        return [v.id for v in self.vuls]
