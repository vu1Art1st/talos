# AGENTS.md — Talos 项目约定与规范

本文件是仓库内唯一的项目规范入口，供所有协作者与 AI 编码工具遵循。

## 项目概述

Talos 漏洞管理平台：漏洞全生命周期管理（前身洞察 2.0 / insight2 的现代化重写）。

| 层 | 选型 |
|---|---|
| 后端 | Python 3.14（本地） / 3.12（Docker） · FastAPI · Pydantic v2 · SQLAlchemy 2.0 (async) · Alembic · arq + Redis |
| 前端 | Vue 3 (`<script setup>` + TS) · Vite · Pinia · Element Plus · TailwindCSS · ECharts · TipTap 3 |
| 数据库 | PostgreSQL 16（开发 / 测试 / 生产统一；本地由 DBngin 原生托管，见 `docs/LOCAL_DEV_SETUP.md`） |
| 部署 | Docker Compose（api / worker / frontend / postgres / redis） |

## 常用命令

```bash
# 一键本地开发（Windows / Linux-macOS，连本机 DBngin 的 PostgreSQL 16 + Redis 7，自动建 venv 与装依赖）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\dev.ps1
bash dev.sh

# 每个 clone 一次性启用仓库 Git 钩子（commit-msg 提交规范 + pre-push 门禁）
# Linux/macOS 若钩子无可执行位，先执行：chmod +x .githooks/commit-msg .githooks/pre-push
git config core.hooksPath .githooks

# 后端（始终用 backend/.venv 解释器，禁止系统 python）
cd backend
uv venv .venv --python 3.14                 # 创建/重建本地 venv（容器仍为 python:3.12-slim）
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt   # 安装/同步依赖
# 后端测试统一入口（推荐）：脚本已固化「关闭受管终端删除守卫 + 每次运行唯一 basetemp + 进程独占测试 schema」
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1   # Windows（加 -Workers 4 并行）
bash scripts/test.sh                                            # Linux / macOS（加 --workers 4 并行）
# 直接 .venv/Scripts/python -m pytest 仅限「非受管终端且确认无并发测试」时使用，见 docs/LOCAL_DEV_SETUP.md §四
.venv/Scripts/python -m uvicorn app.main:app --reload --port 27015
.venv/Scripts/python -m ruff check app scripts alembic tests   # 静态检查（配置 backend/ruff.toml）
.venv/Scripts/python -m vulture app --min-confidence 80        # 死代码检查
.venv/Scripts/python -m scripts.check_api_contract             # 前后端契约检查（OpenAPI ↔ 前端 TS 类型；不连库）

# 端到端测试（仓库根工具包：Playwright + 系统 Chrome；自动起独立 E2E 栈，见 docs/SCRIPTS.md §2.14）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\e2e.ps1     # Windows（-Headed 带界面 / -Keep 保留栈）
bash scripts/e2e.sh                                                 # Linux / macOS

# 本地垃圾清理（只清可再生：__pycache__ / 工具缓存 / frontend/dist / 测试残留；硬白名单守卫数据目录）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\clean.ps1            # 预演（加 -Apply 执行）
bash scripts/clean.sh                                                        # 预演（加 --apply 执行）

# 前端（统一 pnpm，勿用 npm/yarn —— 仓库只保留 pnpm-lock.yaml）
cd frontend
pnpm install
pnpm run dev        # http://localhost:27014，代理 /api 与 /storage 到 27015
pnpm run build
pnpm typecheck      # 类型检查（vue-tsc --noEmit，配置 tsconfig.json）
pnpm test           # vitest 单测
```

> 前端提交前门禁：`pnpm typecheck` + `pnpm test` + `pnpm run build` 三者全绿（与后端 `ruff` + `pytest` 对应）。
> **本项目不采用 CI（2026-09-22 决策）**：上述门禁一律在**本机**执行（`scripts/test.ps1` + 前端三门禁），发布前按「验收口径」逐项走；不要在仓库内新增 `.github/workflows` 等流水线配置。替代「机器强制」的手段是**仓库钩子**（`.githooks/commit-msg` 规范提交信息；`.githooks/pre-push` 执行门禁；各人首次 clone 执行一次 `git config core.hooksPath .githooks` 启用；临时跳过分别用 `git commit --no-verify` / `git push --no-verify`）。**成立前提、代价对照与重估触发条件**见 `docs/LOCAL_DEV_SETUP.md` §五。
> **`pre-push` 提速与去重（2026-12-30 起）**：门禁统一由 `scripts/gate.sh` 编排——后端全量 pytest 默认 `--workers 4` 并行（`TALOS_GATE_WORKERS` 可调），并按**工作区文件内容指纹**缓存各项门禁（后端静态+契约、后端全量 pytest、前端三门禁）的通过结果（默认 TTL 2 小时，`TALOS_GATE_CACHE_TTL` 可调）。手动跑 `test.ps1 -Workers 4` / `bash scripts/test.sh --workers 4`（不带 `-k`/文件等过滤参数）或 `bash scripts/gate.sh` 全绿后再 `git push`，已跑绿的分项直接命中缓存跳过，不重复测试；`TALOS_GATE_NO_CACHE=1 git push` 可临时禁用缓存强制全跑。**AI 工具工作流约定**：修改后若需本地 push，直接以 push 时 `pre-push` 门禁为准，不要在 push 前重复预跑同一工作区的全量测试（除非刚改完未测过，此时用 `bash scripts/gate.sh` 跑一遍即可，push 会命中缓存）。

开发态环境变量：`VP_DATABASE_URL=postgresql+asyncpg://<user>:<pass>@127.0.0.1:5432/vulnplatform`、`VP_REDIS_URL=redis://127.0.0.1:16379/0`、`VP_DISABLE_REDIS=0`、`VP_DISABLE_QUEUE=1`（后台任务进程内执行，免开 arq worker）、`VP_DEBUG=1`（dev 脚本已内置，凭据取自仓库根 `.env`）。

## Git 提交规范

- 提交标题统一为 `<emoji> <type>(scope)!: <个性化摘要>`；`scope` 可省略，摘要必须说明具体改动对象或原因，禁止 `update` / `fix bug` / `修改` 等空泛文案。
- 类型与 emoji 的唯一映射由 `.githooks/commit-msg` 维护：`feat=✨`、`fix=🐛`、`fix(security)=🔒️`、`docs=📝`、`refactor=♻️`、`test=✅`、`perf=⚡️`、`style=🎨`、`chore=🔧`、`chore(release)=🔖`、`chore(deps|dependencies)=⬆️`、`release=🚀`、`revert=⏪`、`build=📦`、`ci=👷`。
- `.githooks/commit-msg` 会自动补全或校正 emoji，并拒绝未知 type、非法 scope、空泛摘要和非规范标题；`Merge` / `Revert` / `fixup!` / `squash!` / `amend!` 等自动生成标题保持原样。
- 每个 clone 必须执行一次 `git config core.hooksPath .githooks`（Linux/macOS 另需确认 `.githooks/commit-msg` 与 `.githooks/pre-push` 有可执行位）；Git 出于安全不会自动采用仓库内钩子。该配置对 `git commit` 以及任何调用本地 Git 的工具（`gh` 本地工作流、IDE、AI 编码工具）一致生效；GitHub 网页或 API 直接生成的远程提交不经过本地钩子。

## 目录结构

```
backend/
  app/api/v1/      # 路由（auth, users, vulns, assets, reports, imports, dashboard, knowledge,
                   #   remote_testing / testing_plan / spring_action（专项三域）, nonpen, misc,
                   #   pats / open_api（个人访问令牌与开放只读 API）, audit（审计日志）, notify（通知渠道））
  app/core/        # config / deps / security / query（分页排序）/ filters（聚合筛选引擎）/ ratelimit / sanitize / timeutil / xlsx
  app/models/      # SQLAlchemy 模型
  app/schemas/     # Pydantic 模型包（common / auth / asset / vuln / knowledge / import_ / report / special / system，
                   #   对外经 schemas/__init__.py 统一重导出，调用方一律 from app.schemas import ...）
  app/services/    # 业务逻辑（状态机、docx 解析、导入入库 import_service、报告章节 report_html、
                   #   计划查询 plan_query / Excel plan_io、报告构建、导出、态势聚合 stats_service、
                   #   审计 audit_service、渠道通知 notify_service）
  app/constants.py # 全部枚举/字典与展示色值唯一来源（经 /meta 下发前端）
  app/workers/     # arq 后台任务
  alembic/         # 迁移（改模型后必须生成迁移）
  scripts/         # 运维/数据脚本（调试脚本放这里或删除，勿散落在 backend 根目录）
  tests/           # pytest 测试
frontend/
  src/api/         # axios 封装（唯一 HTTP 入口 client.ts）
  src/composables/ # 组合式函数（useListPage / useCrudDialog / useAssetSelect / useExportJobs / useDictOptions）
  src/components/  # 可复用组件（StatCard / FilterBuilder / VulnFormPanel ...）
  src/views/       # 页面视图
  src/utils/       # colors（字典展示唯一出口：meta 注册表）/ format（时间口径）/ download（blob 下载）/ chartTheme / html / tocNotice / cvss（CVSS 4.0 评分，兼容 3.1 存量）
docs/              # DESIGN_SYSTEM / DEPLOY / RELEASE / ROADMAP
```

## 后端编码规范

- **提交前静态检查必须全绿**（2026-09-17 审计引入）：`ruff check app scripts alembic tests` 与 `vulture app --min-confidence 80`。配置见 `backend/ruff.toml`：长行按**显示宽度** 120 计（CJK 记 2 列）；已按文件豁免 `app/schemas/__init__.py` 的 F401（按设计重导出）、`alembic/versions/*` 与 `scripts/seed_dev_data.py` 的 E501（迁移内容冻结 / 中文演示数据），豁免原因写在配置文件注释中。
- **Python 版本采用本地 3.14 / 容器 3.12 双口径（2026-12-07 起）**：本地后端 venv 统一由 **uv** 管理并固定为 **Python 3.14**；容器/生产仍使用 `python:3.12-slim`，Docker 基础镜像不随本地环境升级。ruff `target-version = "py312"` 保持不变，用于约束代码兼容容器运行时，禁止使用仅 3.14 可用的语法。venv 规格变更（重建 / 换版本）一律用 uv：`uv venv backend/.venv --python 3.14` + `uv pip install --python <venv 解释器> -r backend/requirements-dev.txt`。注意 Windows 解释器路径是 `.venv/Scripts/python.exe`（Linux 为 `.venv/bin/python`）；切换 venv 时旧目录保留为 `.venv.oldXXX`（已在 .gitignore 覆盖 `*.venv.*/` 模式）。
- **漏洞相关命名域（2026-09-18 修订，取代 2026-09-17 版；新代码强制）**：仓库现状并存两套写法，缺少成文规则会让新代码只能模仿。经**模型层实测校订**（旧版称"与 `import_records.vuln_id` 一致"，实测该列是 **`vul_id`**；全仓 `vul_id` 外键列 6 处、`vuln_id` 列仅 1 处）：
  - **实体域**（漏洞实体及其字段、模块、变量）新增标识符统一 **`vul_`** 前缀，新增外键列统一 **`vul_id`** —— 与现役 6 处 `vul_id` 外键列（`vuln_assets` / `vul_logs` / `vul_retest_records` / `import_records` / `report_sections` / `spring_action_vulns`）、模型 `Vul`、常量 `VUL_*` 一致；禁止新增 `vuln_id` 形式的列/字段，禁止新增 `Vuln*` 形式的实体类或 `vuln_*` 形式的实体域模块。
  - **字典域**（漏洞类型等字典）继续用 `Vuln*`：类 `VulnType`、表 `vuln_types`。字典域与实体域是两条轴，不得互相套用。
  - 常量一律 `VUL_*`（`VUL_TYPE`/`VUL_LEVEL`/`VUL_SOURCE`）。
  - **既成事实例外（保持现状，禁止在新增代码中扩散）**：表名 `vulns`（实体表）与 `vuln_assets`（关联表，其列名为 `vul_id`）；列 `remote_testings.vuln_id`；路由前缀 `/vulns` 与路由模块 `app/api/v1/vulns.py`（对外契约名，模块名与资源名一致）；Pydantic 模块 `app/schemas/vuln.py`（内部模型已是 `VulIn`/`VulOut`）；前端 `Vuln*` 族（前端命名约定 = **API 资源名**，与 `Report`/`Asset`/`Group` 同族、镜像路由 `/vulns`）。
  - 既有列名（`vul_type` / `vul_id` / `vul_edit_snapshot` / `remote_testings.vuln_id`）**保持不变**：库表列重命名须连同 Alembic 迁移一起做（见「数据库迁移（单轨）」条目），属独立专项；**当前决策：不做**（2026-09-18）。
- 字典/枚举与其展示色值只写在 `app/constants.py`，禁止在路由/服务内散落定义；改字典即全端生效（/meta 下发）。
- **聚合筛选条件树（2026-09-19，新代码强制）**：筛选条件统一为**条件树**（分组 `logic`/`not`/`children` + 规则 `field`/`op`/`value`/`not`），优先级只由嵌套层级表达。后端唯一解析/构造入口是 `app/core/filters.py` 的 `parse_filter_tree`（同时兼容历史 `{"rules": [...]}` 按 connector 左结合折叠）与 `build_tree_condition(node, leaf_builder)`——**接入方只需提供 leaf 构造器与字段白名单**（参考 `plan_query._plan_leaf_condition`），禁止各接口自写规则遍历；结构上限 `MAX_FILTER_DEPTH=5` / `MAX_FILTER_RULES=50`，非法结构 400。前端唯一实现是 `src/utils/filterTree.ts`（归一化 / 剪枝 / 序列化 / 表达式预览），编辑器为 `FilterBuilder.vue` + 递归的 `FilterGroupEditor.vue` + `FilterRuleRow.vue`，条件树类型（`FilterRule`/`FilterGroup`/`FilterNode`/`FilterFieldDef`）声明在 `src/types/index.ts`；**未填写完整的条件不参与请求但仍保留在界面**，界面须给出「实际生效条件」预览以保证所见即所查。
- 请求/响应模型写入 `app/schemas/` 对应域文件并在 `schemas/__init__.py` 重导出，禁止回填单文件或在路由文件内定义业务模型。
- 分页/排序统一走 `app/core/query.py` 的 `paginate` / `apply_sort` / `get_or_404`，不手写 limit/offset 样板；聚合筛选（filters JSON）复用 `app/core/filters.py` 引擎。
- 时间统一 `app/core/timeutil.py` 的 `now()`（UTC+8），禁止散落 `datetime.now()`。
- **数据库迁移（单轨，2026-09-21 起，改动必读）**：schema 演进的**唯一入口是 Alembic**（`backend/alembic/versions/`）。SQLite 开发库专用的 `app/db.py::_migrate_lightweight` 已随「统一 PostgreSQL 单栈」删除，**不存在第二条轨道，也没有兜底路径**——改模型后必须生成迁移，禁止只改模型不写迁移。新增 / 重命名 / 删除列须把废弃列登记到 `tests/test_schema_consistency.py::DEPRECATED_COLUMNS`（否则 PG 侧残留「NOT NULL 且无默认值」的僵尸列，任何 INSERT 直接 500，历史事故见 `remote_testings.appeal_success`）。`init_db()` 保留（全新库由 `create_all` 建表 + 内置角色/字典种子，`scripts/migrate.py` 依赖该决策做 stamp 纳管）。**禁止在 `app/` 内新增 SQLite 分支、驱动或 SQLite 默认 DSN**（守卫：`test_no_sqlite_driver_imports_in_app`、`test_default_database_url_is_postgresql`）。本地开发/测试库的搭建见 `docs/LOCAL_DEV_SETUP.md`。**单栈化的动因（结论）**：SQLite 与 PostgreSQL 的方言差异曾在**五个轴**上造成缺陷——类型/绑定严格性、外键强制、长度约束、结果集顺序确定性、DDL 能力（`ALTER COLUMN`/`USING` 转换），且这五个轴的差异在实际使用中都会给出「本地测不出」的假绿信号（发布史至少 7 例：如 `func.date(col) >= '<日期串>'` 的线上 500、删除漏洞漏置空 `remote_testings.vuln_id`、`affected_url` 定长溢出）。统一为单数据库栈后该类风险整体消失，双栈时期的跨方言守卫维护税（方言编译断言 + 双轨迁移守卫 + schema 一致性测试）随之消除——**这是「不得新增 SQLite 分支/驱动/默认 DSN」这条禁令的理由**。
- **渗透测试的时间口径（2026-09-19，改动必读）**：列表 / 统计 / 结论 / 导出共用的「时间范围」是**统计周期**，命中口径 = 初测完成 ∪ 复测发起 ∪ 复测完成 ∪ 复测报告生成 任一落入区间，唯一实现位置是 `plan_query._period_condition`（参数名沿用历史的 `first_test_from` / `first_test_to`）。**根因**：`testing_plans.retest_done_time` 与轮次 `done_time` 只在工单**全部漏洞闭环**时才写入（`vul_service.sync_plan_retest_state`，回退时还会清空），只看完成点必然漏掉「周期内发起但尚未闭环」的复测。新增任何含时间的筛选/统计前先复用该口径，**不得退化回单列过滤**。
- **DateTime 列禁止与日期字符串比较（2026-09-19 线上 500 事故，硬性）**：`func.date(col) >= '2026-09-14'` 会把日期串绑成 `VARCHAR`，PostgreSQL 无 `date >= character varying` 算子，asyncpg 抛 `UndefinedFunctionError` → 500。凡按「天」过滤 DateTime 列，一律用 `plan_query._datetime_date_range`（或同构的 `[当日 00:00, 次日 00:00)` 半开区间），既类型正确又不在列上套函数（可用索引）。守卫：`tests/test_plan_query.py::test_period_condition_uses_datetime_binds`（PostgreSQL 方言编译 + 绑定类型断言）。**推论**：即便测试库已是 PostgreSQL（2026-09-21），接口级用例也只在「恰好走到该分支且数据非空」时才暴露此类类型/绑定差异，方言级静态断言仍需保留。
- **复测标题 / 复测状态判定（唯一口径）**：标题是否含「复测」用 `plan_service.RETEST_TITLE_MARK`（Python 判定 `is_retest_report_title` 与 SQL `ilike` 共用同一常量）；报告维度三态 `none/ongoing/done` 由 `plan_service.retest_state_of` 单一函数产出（`PlanReportBrief` 与报告管理列表同口径），**禁止在前端或路由里另行推演**。报告 ←→ 复测轮次的结构化关联用 `TestingPlanRetestRound.src_report_id`（发起本轮的源报告）：**写入侧**三个入口都要落它 —— 「发起复测」（`api/v1/reports.py::retest_report` 直接传）、「报告导入复测」（`import_service` 入库收尾用 `plan_service.infer_src_report_id` 推断后补写；「手动流转至复测中」无源报告，按设计留空）；**读取侧** `plan_service.retest_triggered_report_ids` 是 `triggered` 的唯一定义处 —— 权威直连 **∪** 无源轮次按「本轮复测报告章节漏洞 ∩ 本报告章节漏洞」代偿（2026-09-22 事故：判据原先只有权威直连，而导入/存量轮次全无源报告 → 所有初测报告恒为「未发起复测」）。存量数据由 `scripts/backfill_retest_src_report.py` 回填（两条口径：source 文本、章节漏洞交集），升级流程自动执行且**失败会显式告警**。
- **复测严格批次化与结论撤销（2026-12-29 收口，新代码强制）**：进入「复测中(55)」只能由批次动作发起，唯一业务实现是 `services/retest_batch_service.py`（发起 `start_retest_batch`、提交结论 `submit_conclusion`、撤销结论 `revoke_conclusion`、作废空轮 `void_current_batch`）；单漏洞 `transition` 与 `PUT /vulns/{id}` 禁止把状态改为 55 或直接写 `retest_html`（`/fields` 与 `/{id}/status` 已下线）。同一工单最多一个进行中轮次（数据库部分唯一索引 `uq_retest_round_active_plan` 兜底，`round.target_vul_ids` 记录本轮目标集合，**只含未闭环漏洞**；生成的复测报告必须完整保留源报告全部章节，已修复/已忽略漏洞保留章节但保持原状态、不阻塞本轮闭环判定，禁止把 `target_vul_ids` 误用作报告章节过滤条件）。复测结论必须落在 `VulRetestRecord(round_id, conclusion)` 并绑定 `round_id`；误点修复或整单误闭环时走显式「撤销本次复测结论」（软撤销记录、填原因、写 `vuln_retest_revoke` 审计日志、退回 55 并重开未开启下一轮的轮次），禁止直接改删带结论的记录。前端统一复用 `VulnRetestPanel` + `RetestConclusionDialog` + `StartRetestDialog` + `VulnFormDialog`，在工单抽屉、报告编辑器、漏洞详情/列表内**就地完成**，按钮显隐以服务端下发的 `can_retest` / `retest_action` 为准。
- **报告时间点快照与分叉复测（2026-12-30 收口，新代码强制）**：报告展示/导出状态的**唯一口径**是 `services/report_snapshot.py::build_report_vuln_view` 与 `report_meta.collect_snapshot_vulns_for_export`（`/reports/{id}/vuln-states`、Word 导出、导出前检查均走此口径，禁止前端或路由自行回退读实时状态）：
  - **初测报告**（`not is_retest_report_title(title)`）：页面与导出快照恒为 `status=10 未修复`、`is_retest=False`、无复测详情、正文 `测试状态：初测`，即便漏洞实时已修复也不变；初测报告编辑器不渲染实时复测操作面板。
  - **第 N 轮复测报告**：轮次未结束（`done_time IS NULL`）显示本轮当前进度（`snapshot_frozen=False`）；轮次结束打 `done_time` 即写入 `report.retest_vul_snapshot` 并置 `snapshot_frozen=True` 冻结（`Report.round_id` 绑定所属轮次）。快照中复测详情只聚合 `src_report_id` 祖先链（含本轮，见 `_lineage_round_ids`）未撤销的记录，**不混入后续轮次或平行分支**；已冻结报告不可再提交/撤销结论。
  - **分叉复测**：从非最新主线报告发起复测时，`StartRetestDialog` 调 `GET /testing-plans/{id}/reports/{src_id}/retest-baseline-candidates` 展示「源报告基准状态 vs 当前实时状态」对照，默认勾选基准未闭环项；新轮次取递增 `round_no`、`is_branch=True`、`src_report_id` 指向源报告并生成新复测报告，**绝不修改源报告快照**；工单与漏洞实时状态只反映最新分支头。已有进行中轮次时一律 409。
  - **删除回退与改回未修复**：删除绑定了轮次的复测报告走 `rollback_round_for_deleted_report`（有下游分支子报告 400 拒绝），删除该轮结论并按 `prev_status_map` 回退状态、调 `reconcile_active_round`；无进行中轮次且工单有复测历史仍有未闭环漏洞时工单进 `65 复测未通过`（不再回 30）。漏洞显式改回 `10 未修复` 走 `reopen_to_unfixed` 撤销其未撤销结论并重建 `retest_html`。前端路由容器 `MainLayout` 以 `r.path` 为 key（同页 query 变化如抽屉开关/切标签/筛选不重挂载页面，跨路径/跨 ID 仍重挂载），`ReportEditor`/`VulnDetail` 另监听 `route.params.id` 重新加载，防跨 ID 页面残留旧状态。
- 用户输入的富文本入库前必须过 `app/core/sanitize.py` 消毒（schemas 中用 `HtmlStr` 类型别名）。
- **附件/文件路径必须经 `app/core/storage.py`（2026-09-19 安全整改，新代码强制）**：写入侧 `require_attachment_path(rel, subdir=...)`（白名单 `uploads/<子目录>/<32 位十六进制>.<扩展名>`，非法即 400），读取/删除侧 `resolve_storage_path(rel)`（拒绝绝对路径/盘符/`..`/符号链接越界/不存在，统一 404）。**禁止 `settings.storage_path / <请求体或数据库字段>` 裸拼接**——该形态曾导致任意文件读取与删除（审计 TALOS-2026-001/002）。守卫：`tests/test_source_guard.py`。注意：写入校验放在路由层而非 pydantic 字段类型上，避免 Out 模型继承后对存量脏数据在序列化时判非法（列表/详情 500）。
- **服务端出站请求必须经 `app/core/outbound.py::assert_public_url()`（2026-09-19，新代码强制）**：目标来自用户输入时（现为通知渠道 webhook）在写入与发送前各校验一次，拒绝回环/私网/链路本地/共享地址/保留段，且不跟随重定向；内网中继用 `VP_NOTIFY_HOST_ALLOWLIST` 显式放行。`app/` 内**禁止直接 `urlopen` / `requests.*`**（守卫同上）。报告导出只内嵌 storage 内已本地化图片，**不再抓取远程图片**（TALOS-2026-004）。
- **非富文本字段拼进 HTML 前必须 `html.escape()`（2026-09-19）**：`HtmlStr` 仅覆盖富文本字段；纯文本字段（如 `VulRetestRecord.title`）拼接到 HTML 字符串时须显式转义（TALOS-2026-005）。
- **图片必须经鉴权端点下发（2026-09-19 批次 E，新代码强制）**：`/storage/uploads/images/<name>` 由 `app/api/images.py` 处理，依赖 `core.deps.get_image_viewer`（Cookie `vp_img` 或 Bearer）；**禁止回退为 `StaticFiles` 挂载**（守卫：`tests/test_source_guard.py`）。路径保持不变是刻意为之：报告导出的图片本地化依赖 `/storage/` 前缀，富文本内的 src 也无法逐张改造。浏览器侧凭证在登录/刷新/改密/`GET /auth/me` 时下发（`core/security.set_image_cookie`），退出登录走 `POST /auth/logout`。
- **用户可控出站目标 / 压缩包解析 / 未改密拦截的口径**：出站见 `core/outbound.py`；上传的 docx/xlsx 解析前必须过 `core/archive.py::assert_archive_quota`（zip 炸弹）；`must_change_password` 账号由 `core/deps._enforce_password_change` 在依赖层拦截（仅放行 `/auth/*` 与 `/meta`，403 带 `X-Must-Change-Password: 1`）。refresh 令牌轮换状态统一走 `core/token_store.py`（`jti` 一次性 + 宽限期，勿在路由里另存状态）。
- **账户会话 / 邮箱与安全邮件（2026-10-04，新代码强制）**：JWT 的稳定 `sid` 对应 `user_sessions`，单会话吊销必须校验数据库会话状态；密码修改/管理员重置/邮件找回必须递增 `token_version` 并吊销全部会话。邮箱写入统一经 `core/identity.py::normalize_email()`，非空邮箱由数据库 `lower(email)` 部分唯一索引兜底；升级前先跑 `scripts/check_duplicate_user_emails.py`。邮件改绑与密码找回的单次令牌统一走 `services/account_service.py`（只存 SHA-256），邮件发送只走 `services/mail_service.py`；链接令牌必须放 fragment，不得进入服务端日志。
- **图片凭证自愈不要删（2026-09-19 生产踩坑）**：`vp_img` Cookie 只在登录/刷新/改密/`GET /auth/me` 时下发，凭 `utils/imageAuth.ts` 在图片加载失败时补发凭证并重试一次——这是「升级后旧标签页整页裂图」以及 Cookie 过期场景的唯一自愈手段，移除会让用户必须手动刷新（该文件有单测 `utils/__tests__/imageAuth.spec.ts`）。
- Excel 响应统一 `app/core/xlsx.py` 的 `xlsx_response()`。
- 不留 print 调试语句；本地排查脚本命名 `_*.py` / `tmp_*.py`（已被 .gitignore 通配覆盖，不入库）。

> **函数体量口径**：单函数 **≤ 60 行**（AST 口径 `end_lineno - lineno + 1`）为常态；超出时优先拆分。**已成文的「合理长」保留形态**（已逐项复评，**不要重复提议拆分**）：
>
> | 保留形态 | 现存例子 | 保留理由 |
> |---|---|---|
> | 建表 → 迁移 → 种子三段直线 | `db.py::init_db` | 无嵌套分支 |
> | 解析状态机主循环 | `services/docx_parser.py::parse_report_docx` / `parse_docx` | 各段共享 meta / records / 样式上下文，拆分会引入大量跨函数状态传递 |
> | 语义敏感的状态同步 | `services/vul_service.py::sync_plan_retest_state` | 工单级复测口径的唯一实现且有回归护栏，可读性收益 < 误改风险 |
> | 单批事务主流程 | `services/import_service.py::confirm_batch_internal` | 拆分点会跨越 `commit` 边界（批量需按批次独立提交/回滚） |
> | 薄编排 / 响应组装 | `workers/main.py::export_report_task`、`api/v1/reports.py::retest_report` | 编排已下沉服务层，剩余为参数校验与组装 |
> | 以参数面/文档为主 | `api/v1/vulns.py::_build_vuln_conditions` | 逻辑体已拆净；若要再压应引入 `VulFilterQuery` 数据类，而非继续切函数 |

## 前端编码规范

- HTTP 请求只用 `src/api/client.ts` 的 `client`（含 token 刷新与统一错误提示），禁止散落 axios/fetch。
- 字典名称/色值唯一来源是后端 `/meta`，前端唯一出口为 `src/utils/colors.ts` 的 meta 注册表（`applyDictMeta` 由 `fetchMeta` 注入）；禁止建立字典镜像文件、禁止视图内硬编码字典色值。纯 UI 色板（`STAT_CARD_COLORS`）与 `style.css` 的 `--tl-*` 令牌 / `brand` 色板照旧；图表配色只用 `chartTheme.ts` 的 PALETTE。
- 表单校验统一 Element Plus `rules`（`:model` + `prop` + `formRef.validate()`），错误内联展示在字段下方；跨字段规则用自定义 validator；禁止提交前 `ElMessage.warning` 弹窗式校验。
- 时间格式化只用 `src/utils/format.ts`，禁止视图内 slice/replace。
- 文件下载只用 `src/utils/download.ts` 的 `saveBlob()`。
- 列表页（分页/排序/加载）、CRUD 弹窗、资产选择器、导出任务必须复用 `src/composables/` 对应组合式函数，禁止再复制样板。
- 列表页的搜索、筛选与主操作统一使用 `FilterToolbar`；表格操作列固定在右侧并保持单行按钮，不得通过换行增加行高。
- 领域类型统一声明在 `src/types/index.ts`（工单/漏洞/报告/导出记录等），页面与 composable 不得就地复制 `any` 或另起同名接口；新增字段先在该文件补声明（字段名与后端 API 一致，snake_case）。**新增代码不得引入 `any`**：确属边界（第三方写入的结构、用户输入 JSON）用 `unknown`，或在原处写明理由保留；类型收敛**不得改变运行时数据流**（`{...base, ...detail}` 必须保留 spread，只在边界做 `?? base.x` 归一）。`pnpm typecheck` 必须保持 **0 错误**。
- **弹窗/抽屉打开函数命名统一为 `open<Target>`**（2026-09-17 审计 F-2）：`useCrudDialog` 的打开函数为 `openFormDialog`，业务侧为 `openCreateAsset` / `openWorkflow` 等；组件对外 API 可直接导出 `open`（与 `@closed` 对称）。禁止再引入 `openDialog`、`onOpen` 这类无目标或事件式命名（`onXxx` 仅用于「事件回调」语义，不作为「打开」动作名）。
- 视图/组件冒烟测试统一复用 `src/__tests__/helpers/clientMock.ts`（`clientMockFactory()` + `getMock`），禁止在各 spec 内重复书写 axios client 的 `vi.mock` 样板。
- **编辑型页面的未保存内容防护（P0-5，新代码强制）**：保存状态与离页判定统一走 `src/composables/useAutosave.ts`，状态机固定为 `saved / dirty / saving / failed / conflict`，离页判定唯一入口是 `confirmLeave()`（无修改直接放行 → 有修改先补存一次 → 仍失败再弹「继续保存 / 放弃修改 / 留在当前页」）。**路由离开、退出登录 / 切换账号（`utils/unsavedGuard.ts::confirmLeaveAll`，`auth.logout` 前置校验）、浏览器关闭标签页（`beforeunload`）三条路径必须复用同一判定**，禁止各自实现提示逻辑。保存失败不得跳全屏错误页（自行给请求加 `meta: { skipErrorPage: true }`），须保留本地输入并在界面给出状态与重试入口；409 / 版本冲突必须由用户显式选择，禁止静默覆盖他人内容。
- 状态标签统一 `tl-tag` 类 + `softStyle()` 柔和样式；表格行内允许「色点 + 文字」dot-tag 变体（等级/状态语义），色值仍走 colors.ts 字典注册表，禁止视图内硬编码。
- **Tailwind 4 主题以 CSS 为准**：品牌/强调色、语义字号、圆角、阴影与灰阶映射统一定义在 `src/style.css` 的 `@theme` 中，`tailwind.config.js` / `postcss.config.js` 已移除（经 `@tailwindcss/vite` 接入；不引入 preflight 以避免与 Element Plus 冲突）。灰阶类（`text-gray-*` / `bg-gray-*` / `border-gray-*` / `bg-white`）已映射到 `--tl-gray-*` 令牌自动适配暗黑模式，可直接使用；新增样式优先用令牌，保证明暗两态可用。
- 日期区间选择器（`el-date-picker[type=daterange]`）的根节点即 `.el-input__wrapper`，Element Plus 给该类设了 `flex-grow: 1`；放进 flex 行（`.tl-filterbar` 或自写 `flex` 容器）会被拉伸撑满、`!w-*` 失效。固定宽度必须同时写 `!grow-0`（`flex-grow: 0 !important`）。
- **来源感知返回（返回导航专项，2026-09-22 落地；原专项设计稿已删除，结论归并于此，git 历史即归档）**：返回/取消/保存后的跳转一律走 `src/composables/useNavBack.ts`（`resolveBackPath` / `goBack` / `withRedirect`），三层兜底 = 显式 `redirect` 查询参数 > 站内历史（`history.state.back`）> 安全默认页，站点内路径归一化复用 `utils/errorPage.ts::normalizeRedirect`。**禁止**裸 `router.back()`（直接粘贴 URL 进入时会退出站点）与硬编码 `router.push('/xxx')` 作为返回目标；跨页跳转需用 `withRedirect(path, from)` 透传来源。
- **页面状态外化到 URL**：抽屉等「离开即销毁」的上下文用查询参数承载（如 `?plan=<工单ID>&vuln=<漏洞ID>`，`replace` 写入不污染历史栈），使回退/刷新/分享后可恢复；同页 query 变化不得重置滚动位置。
- **滚动位置记忆**：`el-main` 为滚动容器（非 `window`），按 `route.fullPath` 记录（LRU ≤120 条）；仅**返回式导航**恢复（异步数据未就绪时用 `rAF` 重试，1200ms 超时），前进式导航一律置顶。
- 面包屑来源链由 `MainLayout.vue` 依 `resolveBackPath` 渲染（与当前标题相同或为过渡页时不渲染），色值/圆角/过渡沿用 `--tl-*` 令牌。守卫与兜底行为由 `src/composables/__tests__/useNavBack.spec.ts` 覆盖（四层兜底 + 非法 redirect）。

## UI 设计规范

风格：Linear 式极简（视觉基准 `design-demos/ui-refresh`，本地设计稿不入库），信息优先、**默认浅色**并保留明暗双模式（2026-12-15 起，取代「暗色优先」）。完整视觉、文案、Radix UI Colors、排版、对齐、形状、动效与交互验收规范见 [docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)；以下为强制摘要。

- 颜色统一使用 Radix UI Colors 的 12 级色阶：**中性表面、边框与文字用 `slate`**（2026-12-15 起，取代 `sage`），品牌与安全色用 `jade`，低危与信息色用 `sky`，风险色用 `red` / `orange` / `amber`，并按需扩充 `ruby` / `violet` / `pink` / `cyan` / `teal` / `grass`。**字典语义兜底色（普通 / 已忽略 / 暂不处理 / 未开始）仍用 `sage`** —— 中性表面与字典语义是两条轴，不得互相套用。组件内禁止新增任意十六进制、RGB、HSL、`color-mix()` 或 Tailwind 默认色；`--tl-*` 语义令牌、Element Plus、Tailwind、图表和字典色均须从 Radix 色阶映射。浅色模式标题用 `12`、正文用 `11`、辅助信息用 `10`，不得让大面积正文全部使用最高对比；暗色辅助文字用 `11`。边框用 `6` 至 `8` 级，实心背景和图表数据色用 `9` / `10` 级；等级固定按严重、高危、中危、低危、安全排序。
- **品牌渐变（2026-12-15 起）**：主按钮与登录按钮使用 `jade-8 → jade-10` 的 135° 渐变，前景用深色 `slate-12`（实测对比度 4.62:1 ~ 6.96:1，**禁止配白字**）。渐变只作为令牌定义在 `style.css`，仅这两个入口使用。
- **品牌柔和背景上的文字**用 `--tl-brand-on-soft`（`jade-12`）：导航选中项、链接悬停、判读标签、登录页副标题；实测 `jade-11` 在该背景上只有 4.10:1，达不到 4.5:1。其余品牌文字仍用 `jade-11`，保持薄荷绿辨识度。
- 字号只保留四档：辅助 12px、正文与控件 14px、标题 16px、**关键指标 20px**（统计卡数值、环形图中心数值，tabular-nums）；禁止使用四档之外或小于 12px 的字号。层级优先用 400 / 500 / 600 字重、`--tl-text-strong` / `--tl-text-1` / `--tl-text-3` 与间距表达。
- 所有边框和分隔线使用 `0.5px`。**圆角分五档**：0（页面分区、表格）、4px（标签、头像、图例项、行内悬停块）、**7px（输入框、按钮、分段控件、导航项等交互控件）**、8px（弹窗、抽屉、提示框、图标底板）、**10px（卡片、面板、工具栏）**；胶囊形只保留给进度条与分布条。嵌套表面遵循「外层圆角 = 内层圆角 + 间距」。页面分区与表格默认方角（工具栏归入卡片档）。
- **卡片、面板与工具栏允许柔和投影，悬停允许 1px 上浮**（250ms ease-out，2026-12-15 起）；浅色非登录页保持 `slate-1` 白底并使用中性黑 Alpha 投影，避免品牌色光晕叠加；表格与页面分区仍不使用阴影；禁止彩色左边线。列表表格默认启用 `stripe`，基础行、隔行、表头和悬停分别使用 `--tl-surface` / `--tl-table-stripe` / `--tl-table-head` / `--tl-table-hover`，悬停不得覆盖隔行纹理。
- 登录页是唯一品牌视觉例外，允许受控的点阵、Radix Alpha 径向色晕、装饰角、浮层阴影和品牌渐变按钮；其余页面除主按钮的品牌渐变外，禁止装饰渐变和光晕。
- 默认不使用动画；必要动效使用 `ease-out`，基础时长 250ms，禁止弹跳、回弹和循环装饰动画，并尊重 `prefers-reduced-motion`。
- 文案禁止使用 U+00B7 作为分隔符；删除复述标题、解释常识和营销化描述。操作使用「动词 + 对象」，业务术语以字典为准；每区仅一个主操作，简单选择放在用户本来就会选择的字段或行内位置。
- 表格行内等级和状态用「色点 + 文字」dot-tag 变体，不单靠颜色传义；筛选器、详情和表单仍用 `tl-tag` + `softStyle()`；kbd 风格灰签仅用于弱分类。
- 弹窗宽度三档 S=480 / M=640 / L=800；命令面板 560px 单列、不占弹窗层级（⌘K/Ctrl+K 全局唤起，支持页面跳转、动作与全局搜索，搜索结果需后端接口支持）；表单弹窗必须 `:close-on-click-modal="false"`；单场景仅一层弹窗，禁止多层嵌套。
- 删除确认：行内操作用 `el-popconfirm`，批量或危险操作用 `ElMessageBox.confirm` 且确认按钮 `el-button--danger`。
- 提交按钮必须绑定 `:loading` 防重复提交；列表和详情首屏必须有 `v-loading`，禁止空白闪现。
- 统计卡统一用 `StatCard` 组件（支持迷你趋势线变体）；空状态统一 `el-empty` + 必要的下一步文案；数字与时间用 tabular-nums（关键指标可用等宽字体），格式化仍走 `format.ts`。

## 测试规范（强制）

**位置与命名**：

| 端 | 位置 | 命名 | 运行 |
|---|---|---|---|
| 后端 | `backend/tests/` | `test_<模块>.py`（如 `test_parser.py` 对应 `services/docx_parser.py`） | `cd backend && .venv/Scripts/python -m pytest` |
| 后端（API 集成） | `backend/tests/api/` | `test_api_<领域>.py`（按领域拆分；共享 helper `_helpers.py`，模块须可单独运行） | 同上，或 `-Workers 4` 并行 |
| 前端 | 与被测模块同目录的 `__tests__/` 子目录 | `<被测模块名>.spec.ts`（如 `src/utils/__tests__/download.spec.ts`） | `cd frontend && pnpm test` |

**规则**：

- 新增功能或修 bug 时优先补测试；后端 API 变更必须同步更新**对应领域模块**（`backend/tests/api/test_api_<领域>.py`，共享 helper 在 `tests/api/_helpers.py`；原先的 4626 行单体 `test_api.py` 已于 2026-09-22 按领域拆分）。
- 测试不得依赖仓库外/外部文件（后端 docx 样例在测试内用 python-docx 现造，参考 `test_parser.py` 的 `_make_docx`）。
- 测试产物（db / 临时文件）必须由 fixture teardown 自清理（参考 `conftest.py` 的 session 收尾），禁止依赖 .gitignore 兜底。
- **改模型或迁移必须保持 `tests/test_migrations.py` 绿**：它在独立 schema 里真跑 `alembic upgrade head`，断言迁移建出的表/列与模型声明一致，并验证 `downgrade base` 能回到空 schema —— 单轨化后 Alembic 是 schema 演进的唯一路径，这是**唯一真正执行迁移**的测试（其余用例走 `create_all`）。
- 前端纯逻辑（composables / utils）为单测优先覆盖对象；组件测试按需引入 `@vue/test-utils`。

**验收口径（改动涉及运行时必做）**：

- **后端**：`ruff` + `vulture` 全绿 + **全量 pytest**（基线 **488 passed / 1 skipped**，测试库为 PostgreSQL；统一入口 `scripts/test.ps1` / `scripts/test.sh`，提速加 `-Workers 4` / `--workers 4`）+ **前后端契约检查**（`python -m scripts.check_api_contract`，不连库；「前端声明但 API 不返回」即失败）。
- **前端**：`pnpm typecheck`（**0 错误**）+ `pnpm test`（基线 **58 files / 329 passed**）+ `pnpm run build`。
- **端到端（E2E）**（涉及前端交互或前后端联调时）：`pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\e2e.ps1`（Linux/macOS 下用 `bash scripts/e2e.sh`）—— 自动起**独立 E2E 栈**（`vulnplatform_e2e` 库 + api 27016 + 前端 27017 + 独立 storage），跑 3 条黄金链路（登录 / 新建漏洞含影响URL 批量粘贴 / 报告编辑器渲染），每条都断言**控制台 0 error**。只有 3 条是**刻意**的：广度仍由分级浏览器冒烟负责，E2E 的维护成本与抖动风险不允许铺页面（取舍见 `playwright.config.ts`）。
- **容器部署验证（涉及部署到容器环境时）**：本地开发主环境为 Windows 原生 + DBngin（不使用 WSL-Kali），日常验证走本机 dev 栈与 E2E 独立栈；发布到 Docker 部署服务器（Linux）时必须重建镜像并重启：`docker compose build api worker frontend && docker compose up -d` —— 容器源码为**镜像内置**，不重建则改动不生效（导入解析与报告导出跑在 worker，务必与 api 一并重建）。
- **接口探针**：`cd backend && .venv/Scripts/python -m scripts.probe_api --base-url <地址>`（**已固化为脚本，不再手写临时脚本**；22 个关键接口清单见脚本 `ENDPOINTS`，**全部 200 视为通过**，任一失败退出码 1 并打印明细）。地址：本地开发 `http://127.0.0.1:27015`、容器经前端反代 `http://127.0.0.1:27012`、容器内直连 `http://127.0.0.1:8000`。登录必须用 **form 表单**而非 JSON（`POST /api/v1/auth/login`）；本地 dev 库账号 `admin/admin123`，容器账号以实际种子库为准（本机容器实测 `admin1/admin123`），用 `--username/--password` 覆盖。
- **浏览器冒烟**（前端改动）：Chrome DevTools 逐页检查**控制台 0 错误/警告** + 关键 DOM（表格行、抽屉步骤条等）渲染；**默认不执行写操作**，避免污染共享数据。**按影响面分级执行**（2026-09-22 起，避免每次改动都跑满 12 页）：
  - **发布前（广度）**：12 组页面 —— `/dashboard`、`/testing-plans`（含流程抽屉 6 步）、`/nonpen-plans`、`/vulns`、`/reports`、`/knowledge`、`/assets` + `/assets/groups`、`/users`、`/roles`、`/tokens`、`/notify-channels`、`/audit`（建议同时覆盖专项三域的 `/remote-testings`、`/spring-actions`）。判据：控制台 0 错误/警告 + 表格/抽屉有真实数据渲染 + 该页 XHR 全 200；
  - **日常改动（深度）**：只跑**受影响页面**（改报告编辑器 → `/reports` + `/reports/:id`；改工单 → `/testing-plans` + `/nonpen-plans`；改导入 → `/reports/imports`），其余留待发布前；
  - **纯逻辑 / 类型改动**（无 UI 行为变化）：可省略浏览器冒烟，以三门禁 + `vitest` 为准。

## 排查与调试规范（强制）

定位：把「一次排查走偏」的教训固化为可执行口径，避免在依赖源码里空转。核心是**先定性、再深挖**。

- **先定性再深挖（2026-12-20，新增工单表单校验排查）**：测试或运行时行为不符预期时，先判定属于哪一类——**产品缺陷 / 测试环境语义差异 / 本次改动引入**——再决定投入方向。判别实验优先于源码阅读，两条最省事：
  - **对照既有行为**：拿未改动的同类既有逻辑做对照。例：既有的 `system_name` 必填规则在 jsdom 下同样拦不住 → 属环境差异且早于本次改动，与业务代码无关。
  - **真实运行时确认**：单测环境（jsdom/vitest）观测不到的行为，直接在 dev server + 浏览器（或 e2e）里跑一次。能定论的问题不靠推断，更不靠通读依赖源码。
  - 定性结论出来前，**不得为迎合单测环境修改业务代码**。
- **依赖源码阅读设预算**：连续读两层依赖源码仍无定论就停手，改用最小复现脚本分别验证「库本身」与「库在框架里的集成」。每读一层都能长出新假设，读源码本身不产生结论。
- **调试产物不落进测试扫描路径**：临时脚本放系统临时目录或用 `node -e`；确需落盘时，命名不得命中 `vitest` 的 `include`（`src/**/__tests__/*.spec.ts`），且**与实验同一步删除**。禁止用 shell 重定向（`Out-File` / `>`）往仓库写文件，手工编辑一律走 `apply_patch`。
- **保持全量门禁信号**：排查期间不要长时间只跑单文件 spec；树里还有临时文件时必须跑一次全量，避免无法解析的 import 之类的问题被掩盖。
- **测试断言要匹配运行环境语义**：运行环境观测不到的行为（jsdom 下的表单校验拦截），单测只断言可稳定观测的契约（规则挂在哪些字段、validator 给出什么提示），真实运行时行为交给浏览器 / e2e，并在用例注释写明原因与验证位置。断言失败先问「这个断言依赖的环境语义成立吗」，再问「被测代码有问题吗」。
- **修实现还是修断言**：失败若暴露真实设计缺陷就改实现（例：不堆叠面积图叠加了按总量统计的均值线与常态带）；若只是断言写错或环境语义不同就改断言。

## 文档治理

- `docs/` 只保留**长期有效**的文档：`DESIGN_SYSTEM.md`（UI 视觉与交互规范）、`DEPLOY.md`（部署/备份/回滚/排障）、`LOCAL_DEV_SETUP.md`（本地开发环境搭建与排障，含 DBngin 操作与测试口径）、`RELEASE.md`（发布史，唯一真相源）、`ROADMAP.md`（未来计划）、`SCRIPTS.md`（脚本清单）、`OPEN_API_GUIDE.md`、`USER_GUIDE.md`，以及长期字典参考 `VULN_TYPE_TAXONOMY.md` 和**尚未闭环**的专项报告。
- **任务型文档**（审计报告、事故复盘、单次排查报告、批次执行记录）在满足以下三条后**删除**，删除前先归并内容：
  1. **任务闭环** —— 验收项全部打勾，或未打勾项已明确转为待办；
  2. **有价值结论已归并** —— 规范/阈值/坑 → 本文件；运维与排障操作 → `DEPLOY.md`；脚本用途 → `SCRIPTS.md`；跨会话事实 → `.codebuddy/memory/`；
  3. **引用点已修正** —— 用 `rg <文档名>` 确认无悬空引用（含代码/配置注释）。
- 删除写进当次提交信息；**git 历史即归档**（`git show <sha>:docs/<name>.md` 可取回）。
- **未闭环的专项报告不得删除**：如 `docs/SECURITY_AUDIT_*.md` 在漏洞修复 + 负责人复验完成前必须保留（它是修复行动的唯一真相源）。

## 发布约定

版本号遵循 SemVer，三处必须同步修改：`backend/app/core/config.py` 的 `APP_VERSION`、`frontend/package.json` 的 `version`、`docs/RELEASE.md`（唯一版本记录真相源，Keep a Changelog 风格）。登录页右下角版本号由 Vite 构建时从 `frontend/package.json` 注入（`vite.config.ts` 的 `__APP_VERSION__`），随前端版本号自动同步，无需单独维护。

路线与规划见 `docs/ROADMAP.md`；部署手册见 `docs/DEPLOY.md`。
