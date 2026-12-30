<div align="center">
  <img src="frontend/public/favicon.svg" width="72" height="72" alt="Talos Logo" />
  <h1>Talos</h1>
  <p><strong>现代化、可自托管的漏洞全生命周期管理平台</strong></p>
  <p>
    从漏洞提交、分派与修复跟踪，到多轮复测、SLA 治理与 Word 报告交付，<br />
    将安全测试团队、资产负责人和整改人员放进同一条工作流。
  </p>
  <p>
    <a href="https://github.com/vu1Art1st/talos/releases"><img src="https://img.shields.io/github/v/release/vu1Art1st/talos?display_name=tag&amp;label=version&amp;color=10b981" alt="Release" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-22c55e" alt="License: MIT" /></a>
    <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12%20%2F%203.14-3776AB?logo=python&amp;logoColor=white" alt="Python 3.12 / 3.14" /></a>
    <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0E7490?logo=fastapi&amp;logoColor=white" alt="FastAPI" /></a>
    <a href="https://vuejs.org/"><img src="https://img.shields.io/badge/Vue_3-42B883?logo=vuedotjs&amp;logoColor=white" alt="Vue 3" /></a>
    <a href="https://www.postgresql.org/"><img src="https://img.shields.io/badge/PostgreSQL_16-336791?logo=postgresql&amp;logoColor=white" alt="PostgreSQL 16" /></a>
    <a href="#快速部署docker-compose"><img src="https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&amp;logoColor=white" alt="Docker Compose" /></a>
  </p>
  <p>
    <a href="#快速部署docker-compose">快速部署</a> |
    <a href="#核心能力">核心能力</a> |
    <a href="docs/USER_GUIDE.md">用户手册</a> |
    <a href="docs/OPEN_API_GUIDE.md">开放 API</a> |
    <a href="docs/DEPLOY.md">部署运维</a> |
    <a href="docs/ROADMAP.md">路线图</a>
  </p>
  <p>
    <strong>简体中文</strong> | <a href="README_EN.md">English</a>
  </p>
</div>

---

## 为什么选 Talos

安全测试的结果往往散落在 Word、Excel 和群聊里：报告解析靠手工复制，修复状态靠反复追问，复测轮次与报告版本对不上。Talos 把这条链路收敛到一个平台中，并且**开发、测试与生产统一使用 PostgreSQL**，减少环境差异带来的线上意外。

- **面向闭环而非台账**：漏洞状态机与工单、报告、复测轮次联动，操作全程留痕。
- **为报告交付而设计**：Word 模板报告解析入库、富文本在线协作编辑、模板化 DOCX 导出都在平台内完成。
- **既管漏洞，也管工单与指标**：渗透测试、漏扫基线、远程检测、专项行动独立流转，并统一进入 SLA 与态势指标。
- **可接入自动化系统**：个人访问令牌（PAT）+ 细粒度 scope + 幂等写入，支持远程 Agent 直接推送 Markdown 漏洞与截图。

> Talos（塔罗斯）取名自希腊神话中守卫克里特岛的青铜巨人——守卫严密，却因一处脚踝弱点而倒下。安全工作亦是如此：找到并修复那一个致命漏洞。

## 核心能力

| 模块 | 能做什么 |
|---|---|
| **漏洞全生命周期** | 未修复 → 修复中 → 复测中 → 已修复主流程，支持已忽略、暂不处理、重新打开与复测未通过回退；多轮复测记录、批量 Excel 导出（单次最多 20,000 条）、条件树筛选与数据范围权限 |
| **CVSS 与模板库** | 内嵌 CVSS 4.0 计算器（11 项基础指标实时评分、自动同步等级、兼容存量 3.1 向量，支持整句向量粘贴识别）；按 OWASP Top 10 分类的漏洞模板库，支持 JSON 导出后再导入 |
| **报告中心** | 初测/复测 Word 报告解析（含图片提取）、SHA-256 与业务指纹双重查重、预览确认后批量入库；TipTap 在线编辑（3 秒防抖自动保存、乐观锁冲突保护、跨路由/登出/关页离页补存）；版本化 DOCX 导出与报告模板管理 |
| **测试工单与专项工作** | 渗透测试工单（含月度/周度/日度趋势看板）、漏扫基线工单、远程检测通报与申诉、专项行动公文独立管理；报告测试目标、账号、周期与参测人员按「工单 → 资产」链路自动带出 |
| **资产、组织与 SLA** | 资产与漏洞多对多关联，公网/内网 URL 自动带入工单与报告；组织分组与负责人同步；按等级配置修复时限（自然日/工作日），统一计算临期、逾期与平均修复时长 |
| **运营态势与协作** | 安全态势看板（修复率、SLA、复测积压、报告未交付、部门整改排名与个人/部门视图）；工单提交趋势看板；个人待办工作台、站内消息中心与全局命令面板（`Ctrl+K` / `⌘K` 搜索漏洞、资产、工单、报告） |
| **安全与管理** | RBAC 角色权限 + 数据范围（全部/部门/本人），JWT 会话管理（改密/重置即吊销全部会话），邮箱找回密码与改绑验证，登录与敏感操作审计日志 |
| **通知与开放 API** | 企业微信 / 钉钉 Webhook、SMTP 邮件通知（6 类事件含 SLA 到期与逾期，投递记录可追踪、失败可重试）；PAT 细粒度授权、按令牌限流、开放只读与工单/漏洞写入接口 |

## 快速部署（Docker Compose）

### 1. 准备环境

- 已安装 Docker Engine / Docker Desktop 与 Docker Compose 插件。
- 开放主机 **27012** 端口（前端 Nginx 默认映射 `27012:8080`，如需修改请编辑 `docker-compose.yml` 的 `ports`）。

### 2. 配置并启动

```bash
git clone https://github.com/vu1Art1st/talos.git
cd talos

cp .env.example .env
# 生成 64 位十六进制密钥：openssl rand -hex 32
# 编辑 .env，至少填写：
#   VP_SECRET_KEY      JWT 签名密钥（>=32 字符强随机值，未设置会拒绝启动）
#   POSTGRES_PASSWORD  PostgreSQL 口令（未设置会拒绝启动）

docker compose up -d --build
```

> Windows PowerShell 可用 `Copy-Item .env.example .env` 复制配置文件。数据库表结构、内置角色、字典与 `admin` 账号会在首次启动时自动创建。

### 3. 获取初始密码并验证

未设置 `VP_INITIAL_ADMIN_PASSWORD` 时，系统会随机生成初始口令并**只在日志中打印一次**，首次登录强制修改：

```bash
docker compose logs api | grep "初始密码"
curl -fsS http://127.0.0.1:27012/api/health/ready
```

浏览器打开 `http://localhost:27012`（远程服务器请替换为服务器 IP 或域名）。前端 Nginx 已将 `/api` 与 `/storage` 同源反代到后端，无需对外暴露后端 8000 端口。API 文档默认关闭；调试时如需开启 `/api/docs`，可在 `docker-compose.yml` 的 `api.environment` 中加入 `VP_DEBUG: "1"`（生产环境不要开启）。

> [!IMPORTANT]
> 生产环境请保持 `VP_DEBUG=false`，使用强随机 `VP_SECRET_KEY` 和数据库口令，并定期备份数据卷 `pg_data` 与 `storage_data`。启用 HTTPS 后设置 `VP_COOKIE_SECURE=true`；配置密码找回或邮箱改绑时，同时设置 `VP_PUBLIC_BASE_URL`（公网访问地址）和 SMTP 参数。
>
> 首次 `docker compose up -d` 会先自动运行一次性 `migrate` 服务完成 Alembic 建表与迁移，成功后 `api` 和各 `worker` 才会启动；`api` 启动时只写入内置角色、字典与初始管理员，不再执行 `create_all`。

### 日常运维

| 操作 | 命令 / 说明 |
|---|---|
| 一键升级 | `bash scripts/upgrade.sh`（备份 → 拉代码 → 重建镜像 → 停旧 api/worker → 一次性 `migrate` 迁移与回填 → 拉起新版全量服务） |
| 手动迁移数据库 | `bash scripts/migrate.sh`（在启动新版本 API 前执行 Alembic 迁移） |
| 备份 / 恢复 | `bash scripts/backup.sh` / `bash scripts/restore.sh backups/<时间戳>` |
| 健康检查 | `GET /api/health/live`（进程存活）、`GET /api/health/ready`（依赖就绪）、`GET /api/health/metrics`（Prometheus 指标） |

完整环境变量、反向代理（`VP_TRUSTED_PROXY_HOPS`）、备份恢复演练和排障步骤见 [部署与运维手册](docs/DEPLOY.md)。

## 本地开发

本地开发连接宿主机原生运行的 **PostgreSQL 16（5432）** 与 **Redis 7（16379）**，后台任务在 API 进程内执行（无需单独启动 worker）。推荐用 [DBngin](https://dbngin.com/) 或本机服务托管数据库。

**前置要求**：

- Python **3.14**（推荐用 [uv](https://astral.sh/uv/) 管理；代码兼容容器内的 Python 3.12）
- Node.js `^22.22.2` 或 `>=24.15.0`、pnpm `11.6.0`
- PostgreSQL 16 与 Redis 7 已启动，并按 [本地环境搭建指南](docs/LOCAL_DEV_SETUP.md) 建好角色及 UTF8 编码的 `vulnplatform`、`vulnplatform_test` 数据库；`.env` 中已填写相同的 `POSTGRES_PASSWORD`

**一键启动**（自动建虚拟环境、安装依赖、预检端口、执行数据库迁移并启动前后端）：

```bash
# Windows（推荐 PowerShell 7）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\dev.ps1

# Linux / macOS
bash dev.sh
```

| 服务 | 默认地址 | 说明 |
|---|---|---|
| 前端（Vite） | `http://localhost:27014` | 本地账号 `admin` / `admin123`（仅本地开发） |
| 后端 API | `http://localhost:27015` | 代理前缀 `/api/v1` |
| API 文档 | `http://localhost:27014/api/docs` | 开发脚本默认开启 `VP_DEBUG=1` |

按 `Ctrl+C` 停止前后端。自定义端口：Windows 用 `-FrontendPort 27020 -BackendPort 27021`，bash 用 `FRONTEND_PORT=27020 BACKEND_PORT=27021 bash dev.sh`。

<details>
<summary><strong>手动分步启动（不使用一键脚本）</strong></summary>

```bash
# 1. 后端（先复制 .env.example 为 .env 并配置数据库口令）
cd backend
uv venv .venv --python 3.14
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
# Linux / macOS：解释器路径改为 .venv/bin/python
```

配置环境变量后执行迁移并启动 API（Windows PowerShell 示例）：

```powershell
$env:VP_DATABASE_URL = "postgresql+asyncpg://vulnplatform:<密码>@127.0.0.1:5432/vulnplatform"
$env:VP_REDIS_URL = "redis://127.0.0.1:16379/0"
$env:VP_SECRET_KEY = "<至少32位随机字符串>"
$env:VP_INITIAL_ADMIN_PASSWORD = "admin123"
$env:VP_DISABLE_QUEUE = "1"
$env:VP_DEBUG = "1"
.venv/Scripts/python.exe -m scripts.migrate
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 27015
```

另开终端启动前端：

```bash
cd frontend
pnpm install
pnpm run dev
```

</details>

## 测试与质量门禁

本项目不使用云端 CI，质量门禁在本机执行。后端测试统一走脚本入口，以隔离临时目录和测试 schema：

```bash
# 后端全量测试（可加 -Workers 4 / --workers 4 并行）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1
bash scripts/test.sh

# 后端静态检查、死代码检查与前后端契约检查（在 backend/ 目录下）
.venv/Scripts/python -m ruff check app scripts alembic tests
.venv/Scripts/python -m vulture app --min-confidence 80
.venv/Scripts/python -m scripts.check_api_contract

# 前端三门禁（在 frontend/ 目录下）
pnpm typecheck
pnpm test
pnpm run build

# 端到端测试：自动拉起独立全栈环境，在仓库根目录执行
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\e2e.ps1
bash scripts/e2e.sh
```

## 开放 API 与自动化集成

开放 API 只接受 `tlp_` 前缀的个人访问令牌（在 Web「右上角头像 → 访问令牌」创建，明文仅展示一次），Base URL 为 `{站点地址}/api/v1/open`。令牌支持 5 档 scope（`read`、`plan_write`、`vuln_write`、`admin_read`、`full`），按令牌限流（默认 120 次/分钟），写接口支持 `Idempotency-Key` 幂等键。

```bash
curl -H "Authorization: Bearer tlp_your_token_here" \
  "http://localhost:27012/api/v1/open/vulns?page=1&size=20"
```

支持查询漏洞、态势、渗透测试与漏扫基线工单，创建/更新两类工单，以及远程 Agent 向指定工单推送 Markdown 漏洞与图片（接口要求令牌账号为目标工单认领者）。完整端点、scope 矩阵与 Python/JS 示例见 [开放 API 指南](docs/OPEN_API_GUIDE.md)。

## 架构与技术栈

```mermaid
flowchart LR
    U[浏览器 / 开放 API 调用方] -->|同源 HTTPS / HTTP| N[Frontend Nginx :27012]
    N -->|静态资源| S[Vue 3 SPA]
    N -->|/api 反向代理| A[FastAPI API]
    N -->|/storage 鉴权反代| A
    A -->|鉴权通过 X-Accel-Redirect 回包| N
    N -->|internal 内部路径直接读文件<br/>不占用 API 进程| D[(存储卷 storage_data)]

    A --> P[(PostgreSQL 16<br/>唯一业务事实源)]
    A -->|Refresh Token 轮换与限流<br/>Redis 故障 fail-closed 503| R[(Redis 7)]
    A -->|轻任务：通知投递 / 安全邮件| RL[ARQ 轻量队列 arq:queue]
    A -->|重任务：Word 解析 / DOCX 导出| RH[ARQ 重任务队列 arq:queue:heavy]
    RL --> WL[ARQ Worker 轻任务池<br/>含 SLA / 重试回收等 cron]
    RH --> WH[ARQ Worker 重任务池]
    WL --> P
    WH --> P & D
    WL -->|出站隔离：互不挤占并发槽| EXT[SMTP / 企微 / 钉钉 Webhook]

    M[Migrate 一次性迁移容器<br/>Alembic 串行执行，成功后才启动 API/Worker] -.-> P

    subgraph 运维与自愈闭环
        HC[容器 Healthcheck<br/>API /live + Worker 心跳键]
        MET[Prometheus 指标<br/>队列积压 / 超租约任务 / 磁盘与备份龄期]
        BK[一致性备份<br/>storage 先暂存 → pg_dump → 增量补齐]
    end
    HC -.-> A & WL & WH
    MET -.-> R & P
    BK -.-> P & D
```

| 层 | 选型 |
|---|---|
| 后端 | Python 3.12（Docker）/ 3.14（本地），FastAPI，Pydantic v2，SQLAlchemy 2.0 (async)，Alembic |
| 数据库与任务 | PostgreSQL 16（全环境统一），Redis 7，ARQ **轻重分离双队列**（Word 解析与 DOCX 导出在重队列，通知与邮件在轻队列，DB CAS 抢占互斥 + 单一重试轨） |
| 前端 | Vue 3（`<script setup>` + TypeScript），Vite 8，Pinia，Element Plus，Tailwind CSS 4，ECharts，TipTap 3，Radix Colors |
| 文档处理 | python-docx（解析）、html4docx + Pygments（DOCX 导出）、File Viewer（浏览器内预览与打印，无需 LibreOffice） |
| 部署 | Docker Compose 服务：`postgres`、`redis`、一次性 `migrate`、`api`、`worker-light`、`worker`（重任务）与 `frontend`；仅前端映射宿主端口，数据持久化在 `pg_data` 和 `storage_data` |

**架构健壮性设计（v3.1.0 起）：**

- **迁移原子先行**：`migrate` 一次性服务在 `api` / `worker` 启动前执行 Alembic（PostgreSQL advisory lock 串行化）；生产 API 启动**不再执行 `create_all`**，只幂等补齐内置角色、字典与种子账号，彻底消除「应用启动抢建表」与「旧代码在新结构上边跑边迁移」的竞争窗口。`upgrade.sh` 在迁移前先停掉旧 `api` / `worker` 容器，迁移与回填全部在旧实例退出后执行。
- **队列轻重隔离与执行互斥**：通知 Webhook / SMTP 等慢出站请求只在轻任务队列执行，不会挤占报告解析与导出并发。任务进入执行体前使用数据库条件更新（CAS）原子抢占租约，ARQ 队列层不再叠加二次重试（统一由业务退避 + 周期扫描调度），杜绝同一解析/导出任务被双进程并发执行产生重复数据；识别到 `job_id` 入队去重返回 `None` 时不会静默丢任务。
- **会话与限流 fail-closed**：显式 `VP_DISABLE_REDIS=true` 的单机开发/测试允许进程内内存降级；配置了 Redis 但运行中 Redis 不可达时，Refresh Token 轮换与限流计数**拒绝请求并返回 503**（绝不回退本地内存导致多实例间令牌可重放或限流失效）。
- **图片鉴权与下发解耦**：图片 URL 与富文本引用保持 `/storage/uploads/images/<name>` 不变，鉴权与引用可见性校验仍在 FastAPI 内完成；通过前端 Nginx 访问时由 `X-Accel-Redirect` 跳转 Nginx `internal` 路径直接发文件（`frontend` 容器只读挂载 `storage_data`），直连 API 自动回退 `FileResponse`；报告 Word 导出仍直接本地化 storage 文件，不受图片下发方式影响。
- **导入确认不阻塞**：导入文件流式落盘并计算 SHA-256（分块读写、原子改名，文件记录 storage 相对路径），启用队列后自动 DOCX 导出投递重任务队列异步生成（无队列模式保持同步即时生成）。
- **健康自愈与可观测闭环**：`api`、`worker-light`、`worker`（重任务）与 `frontend` 均配置 Docker `healthcheck`（API `/api/health/live` 与各 Worker 独立 Redis 心跳键）；`/api/health/metrics` 新增 ARQ 轻/重队列积压深度与超租约任务指标；错误响应与前端提示/错误页透出 `X-Request-Id`（请求追踪号）便于按号检索后端日志。
- **DB 与文件一致性备份**：利用「先落盘文件、后写数据库引用」的业务不变量，备份改为「先同步文件到暂存区 → 再 `pg_dump` → 增量补齐窗口内新落盘文件 → 打包」，避免原先 `pg_dump` 与 `tar` 并行读取产生的跨时间切片引用缺失。

<details>
<summary><strong>目录结构</strong></summary>

```text
├── backend/
│   ├── app/
│   │   ├── api/v1/       # REST 路由与开放 API（/open）
│   │   ├── core/         # 配置、安全、权限依赖、筛选引擎、限流、消毒、存储、出站校验
│   │   ├── models/       # SQLAlchemy 模型
│   │   ├── schemas/      # Pydantic 模型包（统一由 schemas/__init__.py 导出）
│   │   ├── services/     # 状态机、Word 解析/生成、导入入库、报告构建、SLA、通知、审计
│   │   ├── workers/      # ARQ 后台任务
│   │   └── constants.py  # 字典、枚举、权限与色值唯一来源（通过 /meta 下发）
│   ├── alembic/          # 唯一数据库 schema 迁移入口
│   ├── scripts/          # 迁移纳管、数据回填、种子同步与运维脚本
│   └── tests/            # pytest 单元与 API 集成测试
├── frontend/src/         # api / components / composables / router / stores / utils / views
├── docs/                 # 用户、部署、开发、开放 API、设计、发布与路线文档
├── scripts/              # 部署、升级、备份恢复、测试、E2E 与清理脚本
├── dev.ps1 / dev.sh      # 一键本地开发
└── docker-compose.yml    # 容器编排
```

</details>

## 文档与资源

| 文档 | 内容 |
|---|---|
| [用户手册](docs/USER_GUIDE.md) | 各业务模块操作步骤、字段说明与权限对照 |
| [部署与运维手册](docs/DEPLOY.md) | 首次部署、升级、备份恢复、HTTPS/反代与故障排查 |
| [本地开发环境搭建](docs/LOCAL_DEV_SETUP.md) | DBngin、UTF8 建库 SQL、工具链版本与测试口径 |
| [开放 API 指南](docs/OPEN_API_GUIDE.md) | PAT 认证、scope、接口参数、幂等与代码示例 |
| [脚本清单](docs/SCRIPTS.md) | 仓库运维与数据脚本的用途和调用方式 |
| [UI 设计规范](docs/DESIGN_SYSTEM.md) | Radix 色阶、排版、圆角与组件视觉规范 |
| [发布记录](docs/RELEASE.md) / [路线图](docs/ROADMAP.md) | 版本变更历史（唯一版本真相源）与未来规划 |
| [AGENTS.md](AGENTS.md) | 仓库工程规范、命名约定与提交前门禁（贡献代码前必读） |

**文档预览与 PDF**：报告导出统一生成本地 DOCX；在线预览由 File Viewer 在浏览器内渲染，不依赖服务端 Office 转换。需要 PDF 时，在 Chrome / Edge 预览弹窗中选择「打印 / 另存为 PDF」（建议 A4、关闭浏览器页眉页脚）；浏览器打印不生成服务端导出记录，目录页码请在 Word 中更新域后确认。

## 从旧版 insight2 迁移

旧的 MySQL 迁移脚本 `backend/scripts/migrate_from_insight2.py` **已移除**：它依赖的 `App` 模型、`Asset.value / asset_type` 与 `Vul.app_id` 已随资产/漏洞模型合并删除，直接运行必然失败。

如需迁移旧库数据，请按当前模型编写迁移脚本：`Asset` 已承接原应用语义（`name` / `sub_system` / `department` / `public_urls` 等），`Vul` 通过多对多资产关联替代原 `app_id`。新脚本请先在测试库验证，并登记到 [docs/SCRIPTS.md](docs/SCRIPTS.md)。

## 版本与许可证

版本遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)，当前版本 **2.37.0**（三处同步维护于 `docs/RELEASE.md`、`backend/app/core/config.py` 的 `APP_VERSION` 和 `frontend/package.json`）。

本项目基于 [MIT 许可证](LICENSE) 开源。你可以自由使用、复制、修改、分发和商业化本项目（包括闭源二次开发），只需在副本或主要代码部分中保留原始版权与许可证声明；软件按「原样」提供，作者不承担担保责任。

---

<div align="center">
  如果 Talos 对你的安全团队有帮助，欢迎 Star 或提交 Issue 反馈问题。
</div>
