<#
Talos 一键本地开发脚本（Windows）
- 数据库：PostgreSQL 16 + Redis 7，由 DBngin 原生托管（本机 127.0.0.1:5432 / 16379，见 docs/LOCAL_DEV_SETUP.md）
  凭据复用仓库根目录 .env 的 POSTGRES_USER / POSTGRES_PASSWORD；开发库 = POSTGRES_DB（默认 vulnplatform）
- 后端：免队列模式（后台任务进程内执行，无需另开 arq worker），绑定 0.0.0.0:$BackendPort
- 前端：Vite Dev Server，绑定 0.0.0.0:$FrontendPort，支持通过 VPS_IP:PORT 外部访问
- 内置端口冲突检测与健康检查：启动前检测端口占用；启动后轮询 HTTP 确认服务真正响应，
  发现端口冲突或「假启动」（进程存在但服务未监听）时明确提示并给出处理建议
用法：powershell -ExecutionPolicy Bypass -File .\dev.ps1
可选：powershell -ExecutionPolicy Bypass -File .\dev.ps1 -FrontendPort 27014 -BackendPort 27015 -HealthTimeout 30
环境变量（与 dev.sh 对齐）：VP_FRONTEND_PORT / VP_BACKEND_PORT / VP_HEALTH_TIMEOUT
#>
param(
    # 端口与健康检查超时：优先级为「显式参数 > 环境变量 > 默认值」
    [int]$FrontendPort,
    [int]$BackendPort,
    # 健康检查：等待服务可响应（HTTP）的最长秒数
    [int]$HealthTimeout
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# 与 dev.sh 行为一致：允许同名环境变量覆盖默认端口与健康检查超时。
# 注意：必须先判断参数是否被显式传入（$PSBoundParameters），
# 否则脚本末尾写入的环境变量（VP_*_PORT）会残留到当前会话并覆盖下次的显式参数。
if (-not $PSBoundParameters.ContainsKey('FrontendPort')) {
    $FrontendPort = if ($env:VP_FRONTEND_PORT) { [int]$env:VP_FRONTEND_PORT } else { 27014 }
}
if (-not $PSBoundParameters.ContainsKey('BackendPort')) {
    $BackendPort = if ($env:VP_BACKEND_PORT) { [int]$env:VP_BACKEND_PORT } else { 27015 }
}
if (-not $PSBoundParameters.ContainsKey('HealthTimeout')) {
    $HealthTimeout = if ($env:VP_HEALTH_TIMEOUT) { [int]$env:VP_HEALTH_TIMEOUT } else { 30 }
}

$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'
. (Join-Path $root 'scripts\port-utils.ps1')

foreach ($cmd in 'node', 'pnpm') {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Host "[dev] 未找到 $cmd，请先安装后重试" -ForegroundColor Red
        exit 1
    }
}

# 后端解释器：优先 uv（本地固定 Python 3.14；容器仍使用 python:3.12-slim），
# 否则需系统已装 python
$hasUv = [bool](Get-Command uv -ErrorAction SilentlyContinue)
if (-not $hasUv -and -not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host '[dev] 需要 uv（推荐，https://docs.astral.sh/uv/）或 python 之一' -ForegroundColor Red
    exit 1
}

# 按 PID 取进程名
function Get-ProcName {
    param([int]$ProcId)
    if (-not $ProcId) { return '' }
    $p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue
    if ($p) { return $p.ProcessName }
    return '已退出'
}

# HTTP 探测：任何响应（含 401/404）都视为服务已监听
function Test-HttpOk {
    param([int]$Port, [string]$Path)
    try {
        Invoke-WebRequest -Uri "http://127.0.0.1:$Port$Path" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop | Out-Null
        return $true
    } catch {
        # PowerShell 对非 2xx 抛异常，但只要收到了 HTTP 响应即视为服务已监听
        if ($_.Exception.Response -ne $null) { return $true }
        return $false
    }
}

# 轮询等待服务就绪
function Wait-ServiceReady {
    param([int]$Port, [string]$Name, [string]$Path)
    for ($i = 0; $i -lt $HealthTimeout; $i++) {
        if (Test-HttpOk -Port $Port -Path $Path) {
            Write-Host "[dev] $Name 已就绪 http://127.0.0.1:$Port$Path" -ForegroundColor Green
            return $true
        }
        Start-Sleep -Seconds 1
    }
    return $false
}

# 终止进程树（uvicorn --reload 会有 reloader + worker 父子进程）
function Stop-ProcessTree {
    param([int]$ProcId)
    if ($ProcId) { taskkill /PID $ProcId /T /F 2>$null | Out-Null }
}

# ---------- 提示信息 ----------

# 端口冲突提示 + 处理建议
function Write-ConflictAdvice {
    param([int]$Port, [string]$Name, [int]$ProcId, [string]$Pname)
    Write-Host ""
    Write-Host "[dev] ⚠ 端口 $Port 已被占用，$Name 无法启动！" -ForegroundColor Yellow
    if ($ProcId) {
        Write-Host "[dev] 占用进程: PID $ProcId（$Pname）"
    } else {
        Write-Host "[dev] 占用进程: 无法识别（权限不足或工具缺失）"
    }
    Write-Host "[dev] 该端口被占用时进程可能「假启动」（进程存在但服务监听失败）。"
    Write-Host "[dev] 处理建议（任选其一）："
    Write-Host "[dev]   1) 终止占用进程："
    if ($ProcId) {
        Write-Host "[dev]        Windows:      taskkill /PID $ProcId /F"
        Write-Host "[dev]        Linux/macOS:  kill -9 $ProcId"
    }
    Write-Host "[dev]   2) 更换端口启动："
    Write-Host "[dev]        Windows:      .\dev.ps1 -FrontendPort 27016 -BackendPort 27017"
    Write-Host "[dev]        Linux/macOS:  FRONTEND_PORT=27016 BACKEND_PORT=27017 bash dev.sh"
    Write-Host "[dev] 处理完成后重新运行本脚本。"
}

# 假启动（进程在但服务未响应）提示 + 处理建议
function Write-FakeStartAdvice {
    param([int]$Port, [string]$Name, [string]$Path)
    Write-Host ""
    Write-Host "[dev] ⚠ $Name 启动超时（${HealthTimeout} 秒内未响应 http://127.0.0.1:$Port$Path）" -ForegroundColor Yellow
    Write-Host "[dev] 进程可能仍在但服务未正常监听（假启动）。"
    Write-Host "[dev] 请查看上方 $Name 启动日志中的错误（Traceback / 报错信息）。"
    Write-Host "[dev] 常见原因：端口被占用、数据库连接失败（DBngin 服务未启动/凭据不符）、依赖缺失、磁盘空间不足。"
    Write-Host "[dev] 可终止相关进程后重新运行本脚本。"
}

# ---------- 端口预检 ----------
Write-Host "[dev] 预检端口占用（端口冲突检测）..." -ForegroundColor Cyan
foreach ($check in @(@{ Port = $BackendPort; Name = '后端' }, @{ Port = $FrontendPort; Name = '前端' })) {
    if (Test-PortInUse -Port $check.Port) {
        $procId = Get-PortPid -Port $check.Port
        Write-ConflictAdvice -Port $check.Port -Name $check.Name -ProcId $procId -Pname (Get-ProcName -ProcId $procId)
        exit 1
    }
}
Write-Host "[dev] 端口检查通过：$BackendPort / $FrontendPort 均空闲。" -ForegroundColor Green

# ---------- 依赖服务预检（DBngin 托管的 PostgreSQL / Redis） ----------
# 复用端口检测：5432/16379 处于 LISTEN 即视为服务已启动（DBngin 面板 Start 后即监听）
foreach ($svc in @(@{ Port = 5432; Name = 'PostgreSQL (DBngin, 16)' }, @{ Port = 16379; Name = 'Redis (DBngin, 7.x)' })) {
    if (-not (Test-PortInUse -Port $svc.Port)) {
        Write-Host "[dev] ⚠ 依赖服务未启动：$($svc.Name) 未监听 127.0.0.1:$($svc.Port)！" -ForegroundColor Yellow
        Write-Host "[dev] 请先打开 DBngin 启动对应服务（建库步骤见 docs/LOCAL_DEV_SETUP.md）。"
        exit 1
    }
}
Write-Host '[dev] 依赖服务就绪：PostgreSQL(5432) / Redis(16379) 均在监听。' -ForegroundColor Green

# ---------- 解析根 .env 的 PostgreSQL 凭据（与 docker-compose 共用一份） ----------
$envFile = Join-Path $root '.env'
$pgUser = $null; $pgPassword = $null; $pgDb = $null
$secretKey = $env:VP_SECRET_KEY
# 邮件相关配置需显式透传给后端：uvicorn 的 CWD 是 backend/，Pydantic 只读进程 CWD 下的 .env，
# 不会自动读取仓库根 .env（本脚本此前只为 DB/Redis/队列显式设值）。
$mailEnv = @{}
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        if ($line -match '^\s*(POSTGRES_USER|POSTGRES_PASSWORD|POSTGRES_DB)\s*=\s*(.+?)\s*$') {
            switch ($Matches[1]) {
                'POSTGRES_USER' { $pgUser = $Matches[2] }
                'POSTGRES_PASSWORD' { $pgPassword = $Matches[2] }
                'POSTGRES_DB' { $pgDb = $Matches[2] }
            }
        }
        if ($line -match '^\s*(VP_SMTP_HOST|VP_SMTP_PORT|VP_SMTP_USER|VP_SMTP_PASS|VP_SMTP_FROM)\s*=\s*(.+?)\s*$') {
            $val = $Matches[2].Trim().Trim('"').Trim("'")
            if ($val) { $mailEnv[$Matches[1]] = $val }
        }
        if (-not $secretKey -and $line -match '^\s*VP_SECRET_KEY\s*=\s*(.+?)\s*$') {
            $secretKey = $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
}
if (-not $secretKey -or [System.Text.Encoding]::UTF8.GetByteCount($secretKey) -lt 32) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secretKey = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    $envLines = @(Get-Content -LiteralPath $envFile -ErrorAction SilentlyContinue)
    if ($envLines -match '^\s*VP_SECRET_KEY\s*=') {
        $envLines = $envLines -replace '^\s*VP_SECRET_KEY\s*=.*$', "VP_SECRET_KEY=$secretKey"
    } else {
        $envLines += "VP_SECRET_KEY=$secretKey"
    }
    Set-Content -LiteralPath $envFile -Value $envLines -Encoding utf8
    Write-Host '[dev] 已生成 32 字节随机 VP_SECRET_KEY 并写入根目录 .env' -ForegroundColor Green
}
if (-not $pgUser -or -not $pgPassword) {
    Write-Host '[dev] ⚠ 无法从仓库根目录 .env 解析 POSTGRES_USER / POSTGRES_PASSWORD！' -ForegroundColor Yellow
    Write-Host '[dev] 请确认 .env 存在且包含这两项（与 docker-compose 部署共用同一份凭据）。'
    exit 1
}
if (-not $pgDb) { $pgDb = 'vulnplatform' }
Write-Host "[dev] 数据库凭据已加载：用户 $pgUser，库 $pgDb（来自 .env）" -ForegroundColor Green

if (-not (Test-Path $venvPython)) {
    Write-Host '[dev] 初始化后端虚拟环境（Python 3.14）并安装依赖...' -ForegroundColor Cyan
    if ($hasUv) {
        # uv 可直接指定并用自身托管的 3.14 解释器，避免落到系统其他版本 python
        uv venv (Join-Path $backend '.venv') --python 3.14
        uv pip install --python $venvPython -r (Join-Path $backend 'requirements-dev.txt')
    } else {
        Write-Host '[dev] 未检测到 uv，回退 python -m venv（请确保为 Python 3.14）' -ForegroundColor Yellow
        python -m venv (Join-Path $backend '.venv')
        & $venvPython -m pip install -r (Join-Path $backend 'requirements-dev.txt')
    }
}

if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Write-Host '[dev] 安装前端依赖...' -ForegroundColor Cyan
    Push-Location $frontend
    pnpm install
    Pop-Location
}

$backendProc = $null
$frontendProc = $null

try {
    # 开发模式环境变量：PostgreSQL(DBngin) + Redis(DBngin) + 免队列 + DEBUG + 固定内置 admin 初始口令
    # Start-Process 会继承当前会话环境变量，须在启动前后端前统一设置。
    # DISABLE_QUEUE=1：后台任务在 API 进程内执行，无需另开 arq worker（热重载友好）；
    # Redis 真实承担限流/登录锁定/token 轮换（不再走进程内降级）。
    $env:VP_DATABASE_URL = "postgresql+asyncpg://${pgUser}:${pgPassword}@127.0.0.1:5432/$pgDb"
    $env:VP_REDIS_URL = 'redis://127.0.0.1:16379/0'
    $env:VP_DISABLE_REDIS = '0'
    $env:VP_DISABLE_QUEUE = '1'
    $env:VP_DEBUG = '1'
    $env:VP_SECRET_KEY = $secretKey
    $env:VP_INITIAL_ADMIN_PASSWORD = 'admin123'

    # 邮件发送配置从仓库根 .env 透传；未配置 SMTP_HOST 时自助找回/邮箱改绑保持关闭。
    foreach ($k in $mailEnv.Keys) { Set-Item -Path "Env:$k" -Value $mailEnv[$k] }
    # 找回链接基址默认指向本地开发前端（token 在本地库，指向容器前端会校验失败）。
    # 需要外部地址时在运行 dev.ps1 前显式设置 $env:VP_PUBLIC_BASE_URL 覆盖。
    if (-not $env:VP_PUBLIC_BASE_URL) { $env:VP_PUBLIC_BASE_URL = "http://localhost:$FrontendPort" }
    if ($env:VP_SMTP_HOST) {
        Write-Host "[dev] 账户邮件已启用：SMTP $($env:VP_SMTP_HOST):$($env:VP_SMTP_PORT)，找回链接基址 $($env:VP_PUBLIC_BASE_URL)" -ForegroundColor Green
    } else {
        Write-Host '[dev] 未配置 SMTP_HOST：自助找回/邮箱改绑保持关闭（请在仓库根 .env 配置 VP_SMTP_*）' -ForegroundColor Yellow
    }

    # 先应用 Alembic 再启动 API：避免 create_all 先建新表、版本号却停留在旧 revision，
    # 最终查询新列时 500，后续迁移还会因表已存在而冲突。
    Write-Host '[dev] 应用数据库迁移（Alembic upgrade head）...' -ForegroundColor Cyan
    Push-Location $backend
    try {
        & $venvPython -m scripts.migrate
        if ($LASTEXITCODE -ne 0) {
            Write-Host '[dev] 数据库迁移失败，已中止启动。请根据上方 Alembic 输出修复数据库后重试。' -ForegroundColor Red
            exit 1
        }
    } finally {
        Pop-Location
    }

    # ---------- 启动后端（后台）并等待就绪 ----------
    Write-Host "[dev] 启动后端 http://0.0.0.0:$BackendPort （PostgreSQL[DBngin] + Redis + 免队列）" -ForegroundColor Cyan
    $backendProc = Start-Process -FilePath $venvPython `
        -ArgumentList '-m', 'uvicorn', 'app.main:app', '--reload', '--host', '0.0.0.0', '--port', "$BackendPort" `
        -WorkingDirectory $backend -NoNewWindow -PassThru

    if (-not (Wait-ServiceReady -Port $BackendPort -Name '后端' -Path '/api/v1/meta')) {
        Write-FakeStartAdvice -Port $BackendPort -Name '后端' -Path '/api/v1/meta'
        exit 1
    }

    # ---------- 启动前端（后台）并等待就绪 ----------
    Write-Host "[dev] 启动前端 http://0.0.0.0:$FrontendPort （Vite Dev Server）" -ForegroundColor Cyan
    # 传递端口给 vite.config.ts（前端页面通过 Vite 代理访问后端，外部只需放行前端端口）
    $env:VP_FRONTEND_PORT = "$FrontendPort"
    $env:VP_BACKEND_PORT = "$BackendPort"
    # Windows 上 pnpm 是 .cmd/.ps1 shim（mise/nvm 环境下尤其如此），Start-Process 无法直接执行，
    # 须经 cmd.exe /c 包装，与开发机上直接敲 pnpm 命令的行为一致
    $cmdExe = Join-Path $env:SystemRoot 'System32\cmd.exe'
    $frontendProc = Start-Process -FilePath $cmdExe `
        -ArgumentList '/d', '/c', 'pnpm run dev' `
        -WorkingDirectory $frontend -NoNewWindow -PassThru

    if (-not (Wait-ServiceReady -Port $FrontendPort -Name '前端' -Path '/')) {
        Write-FakeStartAdvice -Port $FrontendPort -Name '前端' -Path '/'
        exit 1
    }

    Write-Host ''
    Write-Host "  前端(本机):  http://localhost:$FrontendPort" -ForegroundColor Green
    Write-Host "  前端(外部):  http://<VPS_IP>:$FrontendPort （需放行 $FrontendPort 端口）" -ForegroundColor Green
    Write-Host "  API 文档:    http://localhost:$BackendPort/api/docs" -ForegroundColor Green
    Write-Host '  默认账号:    admin / admin123' -ForegroundColor Green
    Write-Host '  Ctrl+C 退出（自动停止前后端）' -ForegroundColor Yellow
    Write-Host ''

    # 前台等待前端退出；Ctrl+C 时由 finally 统一清理
    Wait-Process -Id $frontendProc.Id
} finally {
    Write-Host '[dev] 停止后端...' -ForegroundColor Cyan
    Stop-ProcessTree -ProcId $backendProc.Id
    Write-Host '[dev] 停止前端...' -ForegroundColor Cyan
    Stop-ProcessTree -ProcId $frontendProc.Id
}
