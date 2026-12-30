# 本地开发环境搭建（DBngin 托管 PostgreSQL + Redis）

> 自 2026-09 起本地开发/测试全面切换 PostgreSQL + Redis。**动因**：SQLite 与 PostgreSQL 的方言差异
> 曾在类型/绑定严格性、外键强制、长度约束、结果集顺序确定性、DDL 能力五个轴上造成缺陷，且这些轴的
> 差异在实际使用中都会给出「本地测不出」的假绿信号；统一为单栈后该类风险整体消失，跨方言守卫的
> 维护成本随之消除（结论与演进详情见 `AGENTS.md`「数据库迁移（单轨）」与 `docs/RELEASE.md`）。
> 本地数据库服务由 [DBngin](https://dbngin.com/)
> （TablePlus 团队，免费，Windows/macOS 原生应用，无需 Docker/VM）托管，与生产
> `postgres:16-alpine` / `redis:7-alpine` 同方言同大版本，仅部署形态不同。

## 一、一次性准备（DBngin 手动操作）

### 1. 建两个服务

| 服务 | 版本 | 端口 | 说明 |
|---|---|---|---|
| PostgreSQL | **16** | 5432（默认） | 版本刻意对齐生产镜像；勿选 15/17 造成方言窗口 |
| Redis | **7.x** | 16379（自定义） | 避免 Windows 保留端口占用；默认配置即可，无需认证 |

在 DBngin 中点 `+` 新建并 Start。DBngin 的数据目录（本项目为仓库内 `dev-database/`）
已被 `.gitignore` 覆盖，**勿提交入库**。

### 2. 建角色与数据库

以 `postgres` 超级用户（DBngin 默认无密码）连 `127.0.0.1:5432`，在任意 SQL 客户端
（TablePlus / DBeaver / psql）执行——密码取仓库根目录 `.env` 的 `POSTGRES_PASSWORD` 值，
与 docker-compose 部署共用同一份凭据。

> **编码必须显式指定 UTF8**：DBngin 在 Windows 上初始化的集群默认编码为 WIN1252，
> 若省略 `ENCODING 'UTF8' TEMPLATE template0`，库会继承 WIN1252——asyncpg 以 UTF8 通信，
> 任何中文参数（角色名「超级管理员」等）都会抛 `UntranslatableCharacterError`，
> 后端启动建种子数据即失败。`LC_COLLATE/LC_CTYPE 'C'` 保证与 UTF8 编码兼容（Windows 上
> 默认 locale 与 UTF8 不兼容，必须显式覆盖）。

```sql
CREATE ROLE vulnplatform LOGIN PASSWORD '<POSTGRES_PASSWORD>';
CREATE DATABASE vulnplatform
  OWNER vulnplatform TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C';  -- 开发库（= .env 的 POSTGRES_DB）
CREATE DATABASE vulnplatform_test
  OWNER vulnplatform TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C';  -- 测试库（固定后缀 _test）
```

验证编码（应为 UTF8）：

```sql
SELECT datname, pg_encoding_to_char(encoding) FROM pg_database
WHERE datname IN ('vulnplatform', 'vulnplatform_test');
```

### 3. 验证

```bash
# PG：以 vulnplatform 账号连两个库各执行一次
psql "postgresql://vulnplatform:<密码>@127.0.0.1:5432/vulnplatform" -c "SELECT version();"
# Redis
redis-cli -p 16379 ping   # 期望 PONG
```

### 4. 本地工具链前置

- Python **3.14**：本地后端 venv 由 uv 管理并固定使用 3.14；Docker / 生产容器仍使用
  `python:3.12-slim`，代码须保持 3.12 兼容（Ruff `target-version = "py312"`）。

- Node.js **^22.22.2 或 >=24.15.0**：Vite 8 / Vitest 5 / jsdom 30 的下限，`frontend/package.json`
  的 `engines` 已声明；低于该版本时 `pnpm install` / 单测会给出不支持告警。
- pnpm **11.6.0**：由 `frontend/package.json` 的 `packageManager` 固定，容器构建经 corepack 使用同一版本。
- Git 提交钩子：每个 clone 执行一次 `git config core.hooksPath .githooks`（Linux/macOS 若钩子无可执行位，先 `chmod +x .githooks/commit-msg .githooks/pre-push`）。启用 `.githooks/commit-msg`（自动补全/校正 emoji，校验 Conventional Commits 类型与摘要）及 `.githooks/pre-push`；规则与类型映射见 `AGENTS.md`「Git 提交规范」，临时跳过单次 commit 用 `git commit --no-verify`。

## 二、日常使用

```bash
# 一键开发（自动预检 5432/16379、解析 .env 凭据；前端 27014 / 后端 27015）
pwsh -NoProfile -ExecutionPolicy Bypass -File .\dev.ps1    # Windows（一律 pwsh 7，见 .codebuddy/rules/pwsh7.md）
bash dev.sh                                            # Linux / macOS

# 全量测试（统一入口）：自动连 vulnplatform_test、按进程独占 schema、处理受管终端删除守卫，见第四节
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1   # Windows（-Workers 4 并行 / -Prune -Yes 回收残留）
bash scripts/test.sh                                          # Linux / macOS（--workers 4 / --prune --yes）
```

- **dev 脚本口径**：`VP_DATABASE_URL=postgresql+asyncpg://vulnplatform:<密码>@127.0.0.1:5432/vulnplatform`，
  `VP_REDIS_URL=redis://127.0.0.1:16379/0`，`VP_DISABLE_REDIS=0`（Redis 真实承担限流/登录锁定/token 轮换），
  `VP_DISABLE_QUEUE=1`（后台任务在 API 进程内执行，无需另开 arq worker，热重载友好）。
- **启动前自动迁移**：`dev.ps1` / `dev.sh` 会在启动 API 前执行 `python -m scripts.migrate`。不要先单独启动 API 让
  `create_all` 建新表，否则可能形成「表已存在、Alembic 版本落后」的混合状态，导致新列查询 500 且后续迁移冲突。
- **测试口径**：conftest 优先读外部 `VP_DATABASE_URL`，否则从根 `.env` 的 `POSTGRES_USER` /
  `POSTGRES_PASSWORD` 派生 `vulnplatform_test`；**目标库名必须以 `_test`（或 `_test_<后缀>`）结尾**，
  否则拒绝启动（每个测试进程只在自己的 `test_<pid>[_gwN]` 独立 schema 内 `DROP ... CASCADE` 重建，护栏防止误清开发/生产库）。

## 三、常见问题

| 现象 | 原因与处理 |
|---|---|
| 报 `UntranslatableCharacterError ... has no equivalent in encoding "WIN1252"` | 建库时未指定 UTF8 编码（见第一节第 2 步的说明）；按该节 SQL 以 `TEMPLATE template0 ENCODING 'UTF8'` 重建库 |
| dev 脚本报「依赖服务未启动」 | DBngin 中对应服务未 Start；启动后重跑 |
| pytest 报「测试数据库连接失败」 | PG 服务未启动 / `vulnplatform_test` 库未建（见第一节 SQL）/ `.env` 缺 `POSTGRES_PASSWORD` |
| 大量用例报 `Event loop is closed` / `'NoneType' object has no attribute 'send'` | `pytest.ini` 缺 `asyncio_default_test_loop_scope = session`：测试 loop 回落为函数级，与 session 级连接池错配；见第四节 |
| 单文件跑全绿、全量跑却几十个 ERROR（`assert not self._finalizers`） | 受管终端的删除守卫在 pytest 清理 basetemp 时抛 `SystemExit(1)`，级联破坏 fixture 状态；以 `CODEBUDDY_SAFE_DELETE_ENABLED=0` 运行；见第四节 |
| 密码更换后连不上 | `.env` 的 `POSTGRES_PASSWORD` 与 DBngin 角色密码不一致；用 `ALTER ROLE vulnplatform WITH PASSWORD '...'` 对齐 |
| 密码含 URL 特殊字符 | `@ : / # ?` 等字符在 DSN 中需 URL 编码（当前 `.env` 密码为 URL 安全字符，无需处理） |
| 5432/16379 被占用 | 生产 `docker-compose.yml` 的 postgres/redis 不映射宿主端口，通常是本机其它服务；换端口需同步改 dev/test/e2e 脚本、默认 `VP_REDIS_URL` 与文档 |
| 本机另有 Docker Compose 栈在运行 | compose 只对外暴露前端 `27012`，postgres/redis 不映射宿主端口，与 DBngin（5432/16379）和 dev 栈（27014/27015）无端口冲突 |

## 四、测试与事件循环（pytest-asyncio，改动必读）

**所有测试与 fixture 的事件循环作用域必须统一为 `session`**，由 `backend/pytest.ini` 的
`asyncio_default_fixture_loop_scope` 与 `asyncio_default_test_loop_scope` 两条配置共同保证。

**根因**：asyncpg 的连接对象**严格绑定于创建它的 event loop**，跨 loop 复用会抛
`RuntimeError: Event loop is closed` / `attached to a different loop`，或退化表现为
`'NoneType' object has no attribute 'send'`，并伴随 `AsyncAdaptedQueuePool ... Exception
terminating connection` 噪音。`conftest.py` 的 `client` / `token` / `auth` 均为 session 级
fixture，其内部的引擎连接池建立在 session loop 上；若测试回落到默认的**函数级** loop，
每个测试都会从另一个 loop 访问该池，遂连接层报错。

> **历史教训**：SQLite + aiosqlite 通过独立线程执行数据库 I/O，对 loop 归属不敏感，因此该
> 缺陷在 2026-09-21 迁移到 PostgreSQL 前被长期掩盖（当年只有 `test_api.py` 用
> `pytestmark = pytest.mark.asyncio(loop_scope="session")` 打了个局部补丁，其余文件裸奔）。
> 迁移后一次性暴露为 24 failed / 1 error。**新增异步测试文件无需再写该 marker**，默认值已对齐。

约束：

- 新增异步 fixture 一律显式 `scope="session", loop_scope="session"`，与 `conftest.py` 现有风格一致；
- 不要为「单测隔离」把 loop 作用域降回 `function`——需要函数级隔离的用例应自带独立引擎，
  而非共享 `app.db.engine`；
- 排查同类症状时，先确认 `pytest.ini` 两行配置是否都还在（缺一行即复现上述报错）。

### 测试库并发隔离（每个 pytest 进程独占一个 schema）

**背景**：session fixture 会 `DROP SCHEMA … CASCADE` 重建测试库结构。若所有进程都用 `public`，
两份测试同时跑就会互相清表 —— 症状是**分散在多个文件、看似随机**的
`UndefinedTableError: relation "vulns" does not exist`（2026-09-21 实测：并发下
**70 failed / 219 passed**，同一份代码串行跑则全绿），极易被误判为代码缺陷。

**现方案**：`conftest.py` 为每个 pytest 进程派生独立 schema（`test_<pid>`，pytest-xdist 下追加
worker 名 `_gw0`/`_gw1`…），经 `VP_DB_SCHEMA` 把**业务连接与 Alembic 迁移**的 `search_path`
固定到该 schema；存储目录同步按 run 隔离（`tests/test_storage/<schema>`）。因此本地串行、
`--workers N` 并行、CI 多 job、多人同时跑同库，都互不干扰（无需加锁）。

- session 结束自动删除自己的 schema 与存储目录；**进程被强杀**（CI 取消、`kill -9`）时可手工回收：
  `python -m scripts.prune_test_schemas`（默认只列出）/ 加 `--yes` 删除；
- 需要固定 schema 名（调试用）时设 `VP_TEST_SCHEMA=<名字>`（worker 后缀仍自动追加，避免同 job 各 worker 撞车）；
- 库名护栏为 `_test` 或 `_test_<后缀>`，便于 CI 按 job 分库。

### 受管终端下的删除守卫（运行测试的前置条件）

在带**删除守卫**的受管终端中（WorkBuddy / CodeBuddy 沙箱等会在解释器启动时注入
`sitecustomize.py`，把 `shutil.rmtree` / `os.remove` 拦截为「回收站 + 批量删除确认」），
直接跑 `pytest` 会**必失败**且症状具误导性：

1. pytest 首次使用 `tmp_path` 时会对 `--basetemp` 目录执行 `rm_rf`；若上次运行的残留文件数
   超过守卫阈值（实测 136 > 50），守卫抛 `SystemExit(1)`；
2. 该异常破坏 pytest 的 fixture 终结器状态，之后**所有**复用 session 级 fixture 的用例
   级联报 `AssertionError`（`_pytest/fixtures.py:... assert not self._finalizers`），
   表现为「单独跑某个测试文件全绿、全量跑却几十个 ERROR」。

处理：在**单次 pytest 调用**内关闭守卫（不改变仓库与系统配置）：

```bash
cd backend
CODEBUDDY_SAFE_DELETE_ENABLED=0 .venv/Scripts/python.exe -m pytest \
  -p no:cacheprovider --basetemp=_pytest_tmp
```

`--basetemp` 指向仓库内固定目录是刻意的：默认系统临时目录会被守卫视为越界删除目标。

## 五、无 DBngin 环境（其他机器 / 临时流水线）

> **本项目不采用 CI**（2026-09-22 决策，`.github/workflows/ci.yml` 已删除）：门禁一律在**本机**执行 ——
> 后端 `scripts/test.ps1` / `test.sh`（含 `-Workers 4` 并行）、前端三门禁、发布前 `scripts/probe_api.py` 探针。
> 首次 clone 执行一次 `git config core.hooksPath .githooks`，即同时启用 `.githooks/commit-msg` 与
> pre-push 钩子（`.githooks/pre-push`）；临时跳过 push 门禁用 `git push --no-verify` 或 `TALOS_SKIP_PREPUSH=1`；依赖服务（PG/Redis）未启动时该钩子
> **fail-open**（只告警跳过后端 pytest 且不写缓存），需要严格阻断时导出 `TALOS_PREPUSH_STRICT=1`。
>
> **并行与通过缓存（2026-12-30 起）**：`pre-push` 调用 `scripts/gate.sh`（也可手动执行 `bash scripts/gate.sh`），
> 后端全量 pytest 默认 `--workers 4` 并行（实测约 30~40 秒），并按工作区文件内容哈希缓存三项门禁结果
> （`backend-static` 静态+契约、`backend-pytest` 后端全量、`frontend-gates` 前端三门禁），缓存存于
> `.git/talos-gate-cache/`，默认有效期 2 小时。手动跑过纯全量 `test.ps1` / `test.sh --workers 4`（不带 `-k`、文件路径
> 等过滤参数）或 `gate.sh` 后再 push，内容未变即直接跳过已跑绿的分项。常用环境变量：
> `TALOS_GATE_WORKERS`（并行数，默认 4）、`TALOS_GATE_CACHE_TTL`（缓存秒数，默认 7200）、
> `TALOS_GATE_NO_CACHE=1`（本次强制不读缓存、全量重跑）。
>
> **成立前提**（任一不成立即应重估）：① 单人开发，门禁靠自觉执行；② 本机与生产同栈（PG 16 + Redis 7 单栈），
> 不存在「只有 CI 环境才装得上/才复现」的依赖；③ 发布节奏 ≤ 1 次/周。
> **代价对照（实测）**：引入流水线的增量 ≈ 一份 workflow 维护 + 约 3 runner 分钟/次 + 浏览器依赖等；本机门禁 ≈
> 后端 37 s（`-Workers 4` 18 s）+ 前端三门禁约 1 min，且不消耗额度。
> **重估触发条件（满足任一即回到「引入流水线」）**：① 浏览器冒烟漏掉的联调缺陷 ≥ 2 次/季；② 出现第二个人改前端
> 或后端（门禁不能再依赖"我知道该看哪里"）；③ 发布频率 > 1 次/周，本机门禁成为节奏瓶颈；④ 需要「合入即验证」的
> 多人协作模式（如引入外部贡献者）。

若协作者本机不便安装 DBngin（例如另一台机器临时开发），可在装有 Docker 的本机上用临时容器提供同版本 PG/Redis（**不要用 `docker compose up -d postgres`**——仓库 compose 的 postgres 不映射宿主端口），然后显式指定 DSN 给测试脚本：

```powershell
# 在任意临时目录启动一次性数据库容器（用毕 docker rm -f 清理）
docker run -d --name talos-dev-pg -e POSTGRES_USER=vulnplatform -e POSTGRES_PASSWORD=test `
  -e POSTGRES_DB=vulnplatform_test -p 5432:5432 postgres:16-alpine
docker run -d --name talos-dev-redis -p 16379:6379 redis:7-alpine

# 本机跑测试（库名带 _test 后缀即可通过 conftest 安全护栏）
$env:VP_DATABASE_URL = "postgresql+asyncpg://vulnplatform:test@127.0.0.1:5432/vulnplatform_test"
$env:VP_REDIS_URL = "redis://127.0.0.1:16379/0"
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1 -Workers 4
```
## 六、端到端测试（E2E）环境

**一次性前置**：

1. **建 E2E 库**（与 dev/test 库隔离，故写路径不污染开发数据）：

   ```sql
   CREATE DATABASE vulnplatform_e2e
     OWNER vulnplatform TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C';
   ```

2. **在仓库根安装 Playwright 工具包**：`pnpm install`（依赖见根 `package.json`）。
   浏览器用**系统 Chrome**（`channel: 'chrome'`），不下载 Playwright 自带 Chromium。

**运行**（仓库根目录）：

```bash
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\e2e.ps1   # Windows（-Headed / -Keep）
bash scripts/e2e.sh                                              # Linux / macOS
```

脚本会自动完成：迁移 + 重置种子（`seed_dev_data --reset`）→ 起 api(`27016`) → 起前端(`27017`，代理指向 `27016`)
→ 跑 3 条黄金链路 → 收摊。端口/库名可用 `E2E_API_PORT` / `E2E_WEB_PORT` / `E2E_DB_NAME` 覆盖。

**要点**：

- E2E 用**独立库 + 独立 storage（`backend/storage_e2e`）+ 独立端口**，可与 dev 栈**同时**运行；
- 失败证据：`e2e-report/index.html`（HTML 报告）与 `e2e-results/<用例>-retry1/trace.zip`
  （`pnpm e2e:report` 或 `pnpm exec playwright show-trace <zip>`）；
- 只有 3 条用例是**刻意取舍**（取舍理由见 `playwright.config.ts` 与 AGENTS.md 验收口径）；
  12 组页面的广度覆盖仍由**分级浏览器冒烟**负责；
- 机器上没有 Chrome 时：去掉 `playwright.config.ts` 的 `channel: 'chrome'`，改用
  `pnpm exec playwright install chromium`（一次性 +195 MB）。
