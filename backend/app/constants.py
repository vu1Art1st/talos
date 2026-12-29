"""业务字典与漏洞状态机，语义沿用洞察2.0（logic/define.py）。"""
from enum import IntEnum

# Word (.docx) 文件的标准 MIME 类型，供上传校验与导出响应统一引用
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class VulStatus(IntEnum):
    """漏洞状态码。IntEnum 成员与其整数值相等，数据库仍存整数，历史比较不受影响。"""
    UNFIXED = 10   # 未修复
    IGNORED = 20   # 已忽略
    DEFERRED = 35  # 暂不处理
    FIXING = 50    # 修复中
    RETESTING = 55  # 复测中
    FIXED = 60     # 已修复
    # 关于 DEFERRED=35 的说明：历史遗留值，与洞察2.0保持一致。
    # 优化建议：若未来可做数据迁移，可改为 DEFERRED=30 以保持10步进。


class PlanStatus(IntEnum):
    """测试计划状态码。"""
    UNTESTED = 10      # 未测试
    TESTING = 20       # 初测中
    WAIT_RETEST = 30   # 初测完成（等待业务系统提交复测）
    RETEST_APPLY = 40  # 提请复测
    RETESTING = 50     # 复测中
    RETEST_DONE = 60   # 复测完成
    RETEST_FAILED = 65 # 复测未通过
    PASSED = 70        # 测试通过（测试完成且确认未发现安全漏洞，无漏洞闭环终态）


VUL_TYPE = {
    10: "SQL注入漏洞",
    15: "XSS跨站漏洞",
    20: "命令执行漏洞",
    25: "代码执行漏洞",
    30: "文件包含漏洞",
    35: "任意文件操作",
    40: "权限绕过",
    45: "逻辑漏洞",
    50: "存在后门",
    55: "信息泄露",
    60: "文件上传",
    65: "弱口令",
    70: "威胁情报",
    75: "其他",
    # 2026-10-06 按 OWASP Top 10 补全：此前 LDAP/NoSQL/XPath 注入只能塞进「SQL注入」、
    # SSRF/DoS/加密/组件漏洞只能塞进「威胁情报 / 逻辑漏洞 / 其他」，被迫归类即失真。
    80: "其他注入",       # OWASP A03：LDAP / NoSQL / XPath 注入、CRLF / Host 头注入、XXE
    85: "服务端请求伪造",  # OWASP A10：SSRF
    90: "拒绝服务",       # OWASP API4：资源耗尽型拒绝服务
    95: "加密缺陷",       # OWASP A02：明文传输、弱 TLS
    100: "组件已知漏洞",   # OWASP A06：使用含已知漏洞的组件
}

VUL_LEVEL = {10: "严重", 20: "高危", 30: "中危", 40: "低危", 50: "安全"}

# 报告导出文案：渗透测试报告模板使用「超危」口径，仅展示层映射，字典不变
VUL_LEVEL_EXPORT = {10: "超危", 20: "高危", 30: "中危", 40: "低危", 50: "安全"}

VUL_STATUS = {
    VulStatus.UNFIXED: "未修复",
    VulStatus.IGNORED: "已忽略",
    VulStatus.DEFERRED: "暂不处理",
    VulStatus.FIXING: "修复中",
    VulStatus.RETESTING: "复测中",
    VulStatus.FIXED: "已修复",
}

# 状态机：当前状态 -> 允许流转到的状态（人工流转；进入复测中严格批次化）
# 未修复 --关联生成报告(自动)--> 修复中 --发起复测批次(唯一入口)--> 复测中
# 复测中 --测试人员手动--> 已修复 / 复测未通过(回修复中) / 已忽略 / 暂不处理
# 注意：进入复测中(55)一律由发起复测批次动作完成，单漏洞流转不允许进入 55。
VUL_TRANSITIONS = {
    VulStatus.UNFIXED: {VulStatus.IGNORED, VulStatus.DEFERRED, VulStatus.FIXING},
    VulStatus.IGNORED: {VulStatus.UNFIXED},
    VulStatus.DEFERRED: {VulStatus.UNFIXED, VulStatus.FIXING},
    VulStatus.FIXING: {VulStatus.IGNORED, VulStatus.DEFERRED},
    VulStatus.RETESTING: {VulStatus.IGNORED, VulStatus.DEFERRED, VulStatus.FIXING, VulStatus.FIXED},
    VulStatus.FIXED: {VulStatus.UNFIXED},
}

BATCH_ONLY_TARGETS = {VulStatus.RETESTING}
RETEST_CONCLUSIONS = {"fixed": VulStatus.FIXED, "unfixed": VulStatus.FIXING}

# 测试计划状态机：当前状态 -> 允许流转到的状态
# 未测试 --开始初测--> 初测中 --初测完成--> 初测完成 --提请复测--> 提请复测
# 提请复测 --确认复测--> 复测中 --全部漏洞闭环--> 复测完成
# 复测中 --全部漏洞完成复测且仍有未闭环--> 复测未通过 --再次发起复测--> 复测中
# 初测完成/提请复测 --报告发起复测--> 复测中（报告联动）
# 复测完成 --漏洞重新打开--> 复测中
# 初测中 --确认无漏洞--> 测试通过（无漏洞闭环，无需复测）
# 测试通过 --补录/关联新漏洞--> 初测中（自动重开）
PLAN_TRANSITIONS = {
    PlanStatus.UNTESTED: {PlanStatus.TESTING, PlanStatus.PASSED},
    PlanStatus.TESTING: {PlanStatus.WAIT_RETEST, PlanStatus.PASSED},
    PlanStatus.WAIT_RETEST: {PlanStatus.RETEST_APPLY, PlanStatus.RETESTING},  # 提请复测或报告直接发起复测
    PlanStatus.RETEST_APPLY: {PlanStatus.RETESTING},
    PlanStatus.RETESTING: {PlanStatus.RETEST_DONE, PlanStatus.RETEST_FAILED},
    PlanStatus.RETEST_DONE: {PlanStatus.RETESTING},  # 漏洞回退时重新打开
    PlanStatus.RETEST_FAILED: {PlanStatus.RETESTING},  # 再次收到复测需求并发起复测
    PlanStatus.PASSED: {PlanStatus.TESTING},  # 无漏洞确认后补录漏洞时重新打开
}

# 站内编辑页强制修改工单状态时要求输入的确认文本（后端兜底校验，不依赖前端）
PLAN_FORCE_STATUS_CONFIRM = "我确认修改"

# 进入某状态时需要打点的时间字段（漏洞状态）
STATUS_TIMESTAMP = {
    VulStatus.FIXING: "notice_time",
    VulStatus.RETESTING: "notice_time",  # 复测中也记录通知时间，方便追踪复测周期
    VulStatus.IGNORED: "fix_time",
    VulStatus.DEFERRED: "fix_time",
    VulStatus.FIXED: "fix_time",
}

# 漏洞来源（2026-08-14 重构）：仅记录单独录入漏洞时的来源；关联渗透测试工单的漏洞
# 来源恒为「渗透测试工单」（由 testing_plan_id 派生展示，不落库），不在此枚举。
VUL_SOURCE = {
    10: "工信部远程检测",
    20: "春耕行动",
    30: "集团众测",
    40: "集团ASM远程检测",
    50: "数智事业部远程检测",
}

VUL_LAYER = {10: "代码", 20: "运维"}

ASSET_SEC_LEVEL = {10: "安全一级", 20: "安全二级", 30: "安全三级", 40: "其他"}
ASSET_STATUS = {10: "线上", 20: "上线前", 30: "下线"}
URL_TAG = {10: "互联网", 20: "办公网"}

# 测试计划当前状态
TESTING_PLAN_STATUS = {
    PlanStatus.UNTESTED: "未测试",
    PlanStatus.TESTING: "初测中",
    PlanStatus.WAIT_RETEST: "初测完成",
    PlanStatus.RETEST_APPLY: "提请复测",
    PlanStatus.RETESTING: "复测中",
    PlanStatus.RETEST_DONE: "复测完成",
    PlanStatus.RETEST_FAILED: "复测未通过",
    PlanStatus.PASSED: "测试通过",
}

# RBAC 权限目录：按功能模块分组，label 为中文名，desc 说明其控制的菜单 / 操作。
# PERMISSIONS 为其扁平化 key 列表（权限校验与 /meta 下发保持兼容）。
PERMISSION_CATALOG = [
    {"key": "dashboard:view", "label": "安全态势", "group": "态势总览", "desc": "查看安全态势总览"},
    {"key": "asset:manage", "label": "资产管理", "group": "资产与组织", "desc": "维护资产台账与组织架构"},
    {"key": "vuln:submit", "label": "漏洞提交", "group": "漏洞管理", "desc": "提交新漏洞"},
    {"key": "vuln:audit", "label": "漏洞审核", "group": "漏洞管理", "desc": "审核漏洞状态流转"},
    {"key": "vuln:manage", "label": "漏洞管理", "group": "漏洞管理", "desc": "漏洞全量增删改查"},
    {"key": "import:manage", "label": "报告导入", "group": "报告中心", "desc": "Word 报告导入入库"},
    {"key": "report:manage", "label": "报告管理", "group": "报告中心", "desc": "报告生成、编辑与导出"},
    {"key": "special:manage", "label": "专项管理", "group": "专项工作", "desc": "渗透/漏扫工单、远程检测、春耕行动"},
    {"key": "user:manage", "label": "用户与权限", "group": "系统管理", "desc": "管理用户、角色与权限配置"},
    {"key": "system:manage", "label": "系统管理", "group": "系统管理", "desc": "审计日志与通知渠道"},
]

PERMISSIONS = [p["key"] for p in PERMISSION_CATALOG]

# P2-1 数据范围：拥有 * 的角色始终为 all；其余角色按此字段限制业务对象可见集合。
DATA_SCOPES = {
    "all": "全部数据",
    "department": "本组织数据",
    "own": "本人数据",
    "none": "无业务数据",
}

# 审计动作（F7 登录与操作审计）：login_ 前缀为登录事件，其余为敏感操作；
# 经 /meta 下发供审计查询页筛选下拉使用，新增动作必须在此登记
AUDIT_ACTIONS = {
    "login_success": "登录成功",
    "login_failure": "登录失败",
    "login_locked": "登录锁定",
    "logout": "退出登录",
    "password_change": "修改密码",
    "profile_update": "修改个人资料",
    "avatar_change": "更换头像",
    "message_prefs_update": "修改消息偏好",
    "email_change_request": "申请更换邮箱",
    "email_change_complete": "完成更换邮箱",
    "session_revoke": "吊销登录会话",
    "password_reset_request": "申请重置密码",
    "password_reset_complete": "完成重置密码",
    "user_create": "创建用户",
    "user_update": "编辑用户",
    "user_delete": "删除用户",
    "role_update": "角色变更",
    "vuln_create": "创建漏洞",
    "vuln_push": "远程推送漏洞",
    "vuln_image_upload": "远程上传漏洞图片",
    "vuln_delete": "删除漏洞",
    "vuln_transition": "漏洞流转",
    "vuln_retest_conclusion": "提交复测结论",
    "vuln_retest_revoke": "撤销复测结论",
    "retest_batch_void": "作废复测批次",
    "plan_transition": "工单流转",
    "plan_claim": "工单认领",
    "plan_create": "创建工单",
    "plan_update": "编辑工单",
    "report_export": "导出报告",
    "report_delete": "删除报告",
    "report_rebind_plan": "重新关联报告工单",
    "import_confirm": "导入入库",
    "knowledge_delete": "删除知识库条目",
    "pat_create": "创建访问令牌",
    "pat_revoke": "吊销访问令牌",
    "notify_update": "通知渠道变更",
    # 专项域审计（2026-09-19 安全整改）：原专项域 CRUD 与附件下载均无审计，路径越界事件无迹可查
    "spring_action_change": "春耕行动变更",
    "remote_testing_change": "远程检测变更",
    "attachment_download": "下载专项附件",
    # P1-1 SLA 修复时限：策略变更与历史重算必须留痕（默认只影响未来新漏洞）
    "sla_config_update": "SLA 配置变更",
    "sla_policy_update": "SLA 策略变更",
    "sla_recalculate": "SLA 历史重算",
    "sla_extend": "SLA 延期",
    # P1-3 外部通知投递可观测：暂停/恢复/重放均为管理动作，需留痕
    "notify_delivery_replay": "重放通知投递",
    # P1-4 报告模板中心：发布 / 停用 / 回滚必须记入审计
    "template_publish": "发布报告模板",
    "template_activate": "启用报告模板版本",
    "template_delete": "删除报告模板",
    # P1-7 运营看板视图
    "dashboard_view_save": "保存看板视图",
    "dashboard_view_delete": "删除看板视图",
}

# 预置头像：《绝区零》官方 x.x 版本角色头像（静态资源，经 /storage/avatars/ 鉴权下发）
# id 即资源相对路径，实际文件位于 app/assets/avatars/<id>.webp；value 为前端展示名
AVATAR_PRESETS = {
    "zzz/3.2/01": "3.2 克拉蕾01",
    "zzz/3.2/02": "3.2 克拉蕾02",
    "zzz/3.2/03": "3.2 洛克茜01",
    "zzz/3.2/04": "3.2 洛克茜02",
    "zzz/3.1/01": "3.1 希格莉德01",
    "zzz/3.1/02": "3.1 希格莉德02",
    "zzz/3.1/03": "3.1 蕾米埃尔01",
    "zzz/3.1/04": "3.1 蕾米埃尔02",
    "zzz/3.0/01": "3.0 佩洛伊斯01",
    "zzz/3.0/02": "3.0 佩洛伊斯02",
    "zzz/3.0/03": "3.0 维琳娜01",
    "zzz/3.0/04": "3.0 维琳娜02",
    "zzz/3.0/05": "3.0 诺姆01",
    "zzz/3.0/06": "3.0 诺姆02",
    "zzz/2.8/01": "2.8 星徽·比利01",
    "zzz/2.8/02": "2.8 星徽·比利02",
    "zzz/2.8/03": "2.8 普罗米娅01",
    "zzz/2.8/04": "2.8 普罗米娅02",
    "zzz/2.7/01": "2.7 南宫羽01",
    "zzz/2.7/02": "2.7 南宫羽02",
    "zzz/2.7/03": "2.7 希希芙01",
    "zzz/2.7/04": "2.7 希希芙02",
    "zzz/2.6/01": "2.6 千夏01",
    "zzz/2.6/02": "2.6 千夏02",
    "zzz/2.6/03": "2.6 爱芮01",
    "zzz/2.6/04": "2.6 爱芮02",
    "zzz/2.5/01": "2.5 叶瞬光01",
    "zzz/2.5/02": "2.5 叶瞬光02",
    "zzz/2.5/03": "2.5 照01",
    "zzz/2.5/04": "2.5 照02",
    "zzz/2.4/01": "2.4 琉音01",
    "zzz/2.4/02": "2.4 琉音02",
    "zzz/2.4/03": "2.4 般岳01",
    "zzz/2.4/04": "2.4 般岳02",
    "zzz/2.3/01": "2.3 伊德海莉01",
    "zzz/2.3/02": "2.3 伊德海莉02",
    "zzz/2.3/03": "2.3 卢西娅01",
    "zzz/2.3/04": "2.3 卢西娅02",
    "zzz/2.3/05": "2.3 狛野真斗01",
    "zzz/2.3/06": "2.3 狛野真斗02",
    "zzz/2.2/01": "2.2 「席德」01",
    "zzz/2.2/02": "2.2 「席德」02",
    "zzz/2.2/03": "2.2 奥菲丝&amp;「鬼火」01",
    "zzz/2.2/04": "2.2 奥菲丝&amp;「鬼火」02",
    "zzz/2.1/01": "2.1 柚叶01",
    "zzz/2.1/02": "2.1 柚叶02",
    "zzz/2.1/03": "2.1 爱丽丝01",
    "zzz/2.1/04": "2.1 爱丽丝02",
    "zzz/2.0/01": "2.0 仪玄01",
    "zzz/2.0/02": "2.0 仪玄02",
    "zzz/2.0/03": "2.0 橘福福01",
    "zzz/2.0/04": "2.0 橘福福02",
    "zzz/2.0/05": "2.0 潘引壶01",
    "zzz/2.0/06": "2.0 潘引壶02",
    "zzz/1.7/01": "1.7 ⾬果01",
    "zzz/1.7/02": "1.7 ⾬果02",
    "zzz/1.7/03": "1.7 薇薇安01",
    "zzz/1.7/04": "1.7 薇薇安02",
    "zzz/1.6/01": "1.6 扳机01",
    "zzz/1.6/02": "1.6 扳机02",
    "zzz/1.6/03": "1.6 波可娜01",
    "zzz/1.6/04": "1.6 波可娜02",
    "zzz/1.6/05": "1.6 零号·安比01",
    "zzz/1.6/06": "1.6 零号·安比02",
    "zzz/1.5/01": "1.5 伊芙琳01",
    "zzz/1.5/02": "1.5 伊芙琳02",
    "zzz/1.5/03": "1.5 耀嘉音01",
    "zzz/1.5/04": "1.5 耀嘉音02",
    "zzz/1.4/01": "1.4 星见雅01",
    "zzz/1.4/02": "1.4 星见雅02",
    "zzz/1.4/03": "1.4 浅羽悠真01",
    "zzz/1.4/04": "1.4 浅羽悠真02",
    "zzz/1.3/01": "1.3 月城柳01",
    "zzz/1.3/02": "1.3 月城柳02",
    "zzz/1.3/03": "1.3 莱特01",
    "zzz/1.3/04": "1.3 莱特02",
}

# 通知渠道类型（F3）：webhook 走 httpx 出站 POST，邮件复用 SMTP 任务
NOTIFY_CHANNEL_TYPES = {
    "wecom": "企业微信",
    "dingtalk": "钉钉",
    "email": "邮件",
}

# 可订阅的通知事件：触发点见各路由成功响应后的 notify_service.emit 调用
NOTIFY_EVENTS = {
    "vuln_created": "漏洞创建",
    "plan_claimed": "工单认领",
    "vuln_transition": "漏洞状态流转",
    "retest_completed": "复测完成",
    # P1-1 SLA：到期前提醒与逾期升级（由 worker 的 sla_scan_task 触发，幂等键防重复）
    "sla_due_soon": "SLA 即将到期",
    "sla_overdue": "SLA 已逾期",
}


# ---------- P1-3 外部通知投递状态（投递记录展示与筛选） ----------
NOTIFY_DELIVERY_STATUS_NAME = {
    "pending": "待投递",
    "success": "已送达",
    "failed": "待重试",
    "dead": "死信",
}
NOTIFY_DELIVERY_STATUS_COLOR = {
    "pending": "amber",
    "success": "jade",
    "failed": "amber",
    "dead": "red",
}


# ---------- P1-2 站内消息与个人待办 ----------
# 站内信类型（Message.msg_type）：前端按类型筛选与着色
MESSAGE_TYPES = {
    "vuln": "漏洞",
    "plan": "工单",
    "report": "报告",
    "import": "导入",
    "sla": "SLA",
    "system": "系统",
}

# 个人待办聚合分类（dashboard/todos 聚合，派生不落库）
TODO_TYPES = {
    "plan_unclaimed": "待认领工单",
    "my_vulns": "我提交的漏洞",
    "retest": "待复测",
    "import_pending": "待确认导入",
    "sla_due": "SLA 临期",
    "sla_overdue": "SLA 逾期",
    "plan_in_progress": "进行中工单",
    "plan_completed": "已完成工单",
}


# ---------- P1-6 个人访问令牌 scope ----------
# 存量令牌与新建令牌默认 full（= 现状能力：读全开、写仍受角色 RBAC 约束），避免回归。
PAT_SCOPES = {
    "read": "只读",
    "plan_write": "工单读写",
    "vuln_write": "漏洞推送",
    "admin_read": "管理只读",
    "full": "读写（含工单写与管理只读）",
}
PAT_DEFAULT_SCOPE = "full"
# 「读」能力集合：所有 scope 均可读
PAT_READ_SCOPES = ("read", "plan_write", "vuln_write", "admin_read", "full")
# 「工单写」能力集合
PAT_PLAN_WRITE_SCOPES = ("plan_write", "full")
# 「远程漏洞推送」能力集合
PAT_VULN_WRITE_SCOPES = ("vuln_write", "full")
# 「管理只读」能力集合
PAT_ADMIN_READ_SCOPES = ("admin_read", "full")


# ---------- P1-4 报告模板中心 ----------
REPORT_TEMPLATE_TYPES = {
    "penetration": "渗透测试报告",
    "retest": "复测报告",
    "all": "通用模板",
}


# ---------- P1-1 SLA 修复时限 ----------
# 计时日口径：自然日 / 工作日（工作日排除周末与配置的节假日）
SLA_DAY_BASIS = {"natural": "自然日", "workday": "工作日"}

# SLA 派生状态（展示与筛选；判定函数统一在 services/sla_service.py）
SLA_STATES = {
    "none": "未设置",
    "ok": "正常",
    "due_soon": "即将到期",
    "overdue": "已逾期",
    "closed": "已闭环",
}
SLA_STATE_COLORS = {
    "none": "sage",
    "ok": "jade",
    "due_soon": "amber",
    "overdue": "red",
    "closed": "sage",
}


# ---------- P1-7 运营看板视图 ----------
DASHBOARD_VIEW_SCOPES = {"personal": "个人视图", "department": "部门默认视图"}


# ---------- P1-5 导入结果口径（结果报告与重复候选） ----------
IMPORT_OUTCOME_NAME = {
    "created": "新增",
    "updated": "更新",
    "merged": "合并",
    "skipped": "跳过",
    "failed": "失败",
}

# Word 导入模板中「漏洞信息表格」的行标签 -> 字段映射
# 标签命名与报告模板「风险问题详情」章节保持一致（漏洞链接/漏洞证明），
# 同时保留旧模板标签（影响URL/复现步骤）作为兼容别名
IMPORT_LABEL_MAP = {
    "漏洞名称": "title",
    "漏洞等级": "level",
    "漏洞类型": "vul_type",
    "漏洞链接": "affected_url",
    "影响URL": "affected_url",
    "影响url": "affected_url",
    "漏洞描述": "description_html",
    "漏洞证明": "reproduce_html",
    "复现步骤": "reproduce_html",
    "修复建议": "solution_html",
}

VUL_LEVEL_REVERSE = {v: k for k, v in VUL_LEVEL.items()}
VUL_TYPE_REVERSE = {v: k for k, v in VUL_TYPE.items()}


# ---------- 界面展示 Radix 色族与展示名（/meta 下发，前端唯一色源，改此处即全端生效） ----------
# 屏幕展示口径；Word 导出与浏览器打印的色板在 services/report_builder.py 独立维护（打印色与屏幕色语义不同）
VUL_LEVEL_COLOR = {
    10: "red",  # 严重 红
    20: "orange",  # 高危 橙
    30: "amber",  # 中危 琥珀
    40: "sky",  # 低危 蓝
    50: "jade",  # 安全 翡翠绿
}

VUL_STATUS_COLOR = {
    VulStatus.UNFIXED: "red",    # 未修复 红
    VulStatus.FIXING: "amber",     # 修复中 琥珀
    VulStatus.RETESTING: "sky",  # 复测中 蓝
    VulStatus.FIXED: "jade",      # 已修复 翡翠绿
    VulStatus.IGNORED: "sage",    # 已忽略 灰绿
    VulStatus.DEFERRED: "sage",   # 暂不处理 灰绿
}

VUL_TYPE_COLOR = {  # 色相分散便于区分；灰色固定留给「其他」，动态新增类型（code≥1000）由前端兜底灰色
    10: "red",   # SQL注入 红
    15: "amber",   # XSS跨站 琥珀
    20: "red",   # 命令执行 深红
    25: "violet",   # 代码执行 紫
    30: "pink",   # 文件包含 品红
    35: "blue",   # 任意文件操作 蓝
    40: "amber",   # 权限绕过 琥珀
    45: "sky",   # 逻辑漏洞 天蓝
    50: "red",   # 存在后门 红
    55: "jade",   # 信息泄露 翠绿
    60: "amber",   # 文件上传 琥珀
    65: "violet",   # 弱口令 紫
    70: "teal",   # 威胁情报 青绿
    75: "sage",   # 其他 灰绿
    80: "pink",   # 其他注入 品红
    85: "cyan",   # 服务端请求伪造 青
    90: "orange",   # 拒绝服务 橙
    95: "blue",   # 加密缺陷 蓝
    100: "grass",  # 组件已知漏洞 绿色
}

TESTING_PLAN_STATUS_COLOR = {
    PlanStatus.UNTESTED: "sage",
    PlanStatus.TESTING: "amber",
    PlanStatus.WAIT_RETEST: "sky",
    PlanStatus.RETEST_APPLY: "red",
    PlanStatus.RETESTING: "amber",
    PlanStatus.RETEST_DONE: "jade",
    PlanStatus.RETEST_FAILED: "ruby",
    PlanStatus.PASSED: "jade",
}

ASSET_STATUS_COLOR = {
    10: "jade",  # 线上 翡翠绿
    20: "amber",  # 上线前 琥珀
    30: "sage",  # 下线 灰
}

URL_TAG_COLOR = {
    10: "sky",  # 互联网 蓝
    20: "sage",  # 办公网 灰
}

# Word 导入批次 / 记录状态展示（imports 与 workers 的状态字符串）
IMPORT_BATCH_STATUS_NAME = {
    "pending": "排队中", "parsing": "解析中", "parsed": "待确认",
    "confirmed": "已入库", "failed": "解析失败",
}
IMPORT_BATCH_STATUS_COLOR = {
    "pending": "sage", "parsing": "amber", "parsed": "sky",
    "confirmed": "jade", "failed": "red",
}
IMPORT_RECORD_STATUS_NAME = {
    "parsed": "待确认", "error": "解析异常", "confirmed": "已入库", "discarded": "已丢弃",
}
IMPORT_RECORD_STATUS_COLOR = {
    "parsed": "sky", "error": "amber", "confirmed": "jade", "discarded": "sage",
}

# 导出任务状态展示（workers/export_report_task 的状态字符串）
EXPORT_JOB_STATUS_NAME = {
    "pending": "生成中", "running": "生成中", "done": "已完成", "failed": "失败",
}
EXPORT_JOB_STATUS_COLOR = {
    "pending": "amber", "running": "amber", "done": "jade", "failed": "red",
}


# 非渗透测试项（key -> (名称, 说明)）：与测试计划平级的扫描类测试
NONPEN_ITEMS = {
    "baseline": ("基线扫描", "配置基线 / 安全基线核查"),
    "host": ("主机漏洞扫描", "服务 / 端口 / 补丁漏洞"),
    "web": ("Web漏洞扫描", "Web 应用 / 接口漏洞"),
}

# 非渗透测试项独立流转状态：未开始→初测中→初测完成→复测中→复测完成，任意阶段可忽略
NONPEN_ITEM_STATUS = {
    "not_started": "未开始",
    "testing": "初测中",
    "wait_retest": "初测完成",
    "retesting": "复测中",
    "retest_done": "复测完成",
    "ignored": "忽略",
}

# 测试项状态 → 允许的操作（后端流转校验 + 前端按钮渲染共用；元组有序，即前端按钮渲染顺序）
NONPEN_ITEM_ACTIONS = {
    "not_started": ("start", "ignore"),                    # 开始初测 / 忽略
    "testing": ("done", "direct_done", "ignore"),          # 完成初测(→初测完成) / 直接完成(→复测完成) / 忽略
    "wait_retest": ("start_retest", "ignore"),             # 发起复测 / 忽略
    "retesting": ("pass", "fail", "ignore"),               # 复测通过 / 复测未通过(退回初测完成) / 忽略
    "retest_done": ("reset",),                             # 置回未开始
    "ignored": ("unignore",),                              # 取消忽略（次数清零，回未开始）
}

# 操作名 -> 中文展示（前端按钮文案与后端错误提示共用）
NONPEN_ITEM_ACTION_NAMES = {
    "start": "开始初测",
    "done": "初测完成",
    "direct_done": "直接完成",
    "start_retest": "发起复测",
    "pass": "复测通过",
    "fail": "复测未通过",
    "reset": "置回未开始",
    "ignore": "忽略",
    "unignore": "取消忽略",
}

# 状态 -> Radix 语义色族（明/暗双主题由 Radix 变量切换）
NONPEN_ITEM_COLORS = {
    "not_started": "sage",
    "testing": "sky",
    "wait_retest": "amber",
    "retesting": "amber",
    "retest_done": "jade",
    "ignored": "sage",
}
