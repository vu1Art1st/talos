from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 默认占位密钥集合：生产环境（DEBUG=False）不允许使用，防止 JWT 令牌伪造
_INSECURE_KEYS = {"please-change-me-in-production", "change-me-to-a-long-random-string"}


class Settings(BaseSettings):
    """全局配置，全部支持环境变量覆盖（前缀 VP_）。"""

    APP_NAME: str = "Talos"
    # 版本号遵循语义化版本 x.y.z，发布时同步更新 docs/RELEASE.md 与 frontend/package.json
    # （登录页右下角版本号由前端构建时从 package.json 注入，随 APP_VERSION 保持一致）
    APP_VERSION: str = "3.1.0"
    DEBUG: bool = False
    # 系统标准时区（IETF 名称）：业务时间统一按此时区写入与展示，默认 UTC+8 北京时间
    TIMEZONE: str = "Asia/Shanghai"

    SECRET_KEY: str = "please-change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    # refresh token 空闲滑动窗口：每次触发 /auth/refresh 轮换即重置，空闲超时强制重新登录
    REFRESH_TOKEN_EXPIRE_HOURS: int = 24
    # refresh token 轮换宽限期（秒）：多标签页/并发刷新会在极短时间内用同一个旧令牌换两次，
    # 该窗口内允许「刚被轮换掉的 jti」再换一次，避免自己把自己挤下线；窗口外的旧 jti 一律 401
    REFRESH_GRACE_SECONDS: int = 120
    # 报告原生下载凭证有效期（秒）：浏览器下载开始后，后续 Range 续传仍需携带该 Cookie。
    # 凭证绑定单个随机 ticket 路径，不能用于普通 API，也不进入 URL 查询参数。
    DOWNLOAD_TOKEN_EXPIRE_SECONDS: int = 300

    # 图片下发 Cookie（HttpOnly + Path 限定到图片路径）：Secure 需在 HTTPS 部署时开启，
    # HTTP 部署下开启会导致浏览器拒收（图片不显示）
    COOKIE_SECURE: bool = False

    # 可信反向代理层数：客户端真实 IP 取自 X-Forwarded-For 右起第 N 项（N=本值），
    # 0 = 完全不信任转发头（仅用 socket 对端地址）。默认 1，对应「浏览器 → 前端 Nginx → API」。
    # 调大前必须确认外层每一层代理都使用 $proxy_add_x_forwarded_for 追加真实对端。
    TRUSTED_PROXY_HOPS: int = 1

    # 压缩包解析配额（zip 炸弹防护）：条目数上限 / 声明解压总量上限（MB）/ 压缩比上限
    ARCHIVE_MAX_ENTRIES: int = 2000
    ARCHIVE_MAX_UNCOMPRESSED_MB: int = 200
    ARCHIVE_MAX_RATIO: int = 100

    # docx 解析实现（批次 E-2）：lxml = 自写 iterparse reader（默认，2026-10-01 切换）；
    # legacy = python-docx（回退路径，行为基线）。
    # 切换依据：140 份生产导出报告 diff 全等（848 记录 / 4262 图），解析耗时约 2×；
    # 如需回退，设 VP_DOCX_READER=legacy 即可，无需改代码。
    DOCX_READER: str = "lxml"

    # 内置 admin 初始口令：留空则首次启动随机生成并打印到日志（仅显示一次）
    INITIAL_ADMIN_PASSWORD: str = ""
    # 登录防爆破：同一用户名+IP 在窗口期内允许的最大失败次数与锁定窗口（秒）
    LOGIN_MAX_FAILURES: int = 10
    LOGIN_LOCK_SECONDS: int = 900

    # 个人访问令牌（PAT）限流：每令牌每分钟最大请求数（开放 API 只读接口）
    PAT_RATE_LIMIT: int = 120

    # 出站请求（通知渠道 webhook）主机白名单：逗号分隔，命中的主机跳过「禁止内网地址」判定。
    # 默认留空＝只允许公网地址；企业自建内网中继等确需访问内网的场景再显式放行（见 core/outbound.py）。
    NOTIFY_HOST_ALLOWLIST: str = ""

    # 允许携带凭证的跨域来源白名单（前端部署地址），生产环境务必按实际域名收窄
    CORS_ORIGINS: list[str] = ["http://localhost", "http://localhost:27014"]
    # 账户邮件中的公开前端地址（如 https://talos.example.com）。
    # 留空时关闭自助找回与邮箱改绑；必须为 http(s) 绝对地址，不拼接请求 Host，避免 Host 头注入。
    PUBLIC_BASE_URL: str = ""

    DATABASE_URL: str = "postgresql+asyncpg://vuln:vulnpass@localhost:5432/vulnplatform"
    # 可选：把「业务连接」与「Alembic 迁移」的 search_path 固定到该 schema（留空＝默认 public）。
    # 用途是测试并发隔离——每个 pytest 进程独占一个 schema，避免共用 public 时互相
    # DROP SCHEMA 造成「relation ... does not exist」的假失败（见 docs/LOCAL_DEV_SETUP.md）。
    # 不要在生产/开发库上设置：留空即默认行为。
    DB_SCHEMA: str = ""
    REDIS_URL: str = "redis://127.0.0.1:16379/0"
    # Redis 连接/读写超时（秒，必须 > 0）：Redis 不可达但被防火墙 DROP（而非主动拒绝）时，
    # 无超时的客户端会停在 TCP 握手阶段无限挂起，使进程内降级逻辑（登录失败计数、arq 任务）
    # 永不触发（2026-09-18 实测复现：全量测试曾卡在 PAT 限流用例）
    REDIS_TIMEOUT: float = 2.0
    # 为 True 时完全不使用 Redis（限流/锁定计数直接走进程内内存），避免"已知无 Redis"的
    # 环境为每次调用支付连接超时代价 —— 测试与无 Redis 的单机部署应开启（与 DISABLE_QUEUE 对称）
    DISABLE_REDIS: bool = False
    # 为 True 时不连接 arq 队列，后台任务在 API 进程内执行（测试/单机部署）
    DISABLE_QUEUE: bool = False

    # 队列轻重分离（ARQ queue_name）：默认队列跑通知/邮件/cron 兜底（轻任务），
    # 重量队列跑 Word 解析与 DOCX 导出，避免慢通知或高耗时导出互相挤占并发槽。
    QUEUE_NAME_LIGHT: str = "arq:queue"
    QUEUE_NAME_HEAVY: str = "arq:queue:heavy"
    # 进程内执行形态（DISABLE_QUEUE=true 或 Redis 降级）的最大并发后台任务数，防止打爆 API 进程
    INLINE_TASK_CONCURRENCY: int = 4

    # 图片下发模式：
    # - file：FastAPI 鉴权后直接流式返回文件（本地直连 API、无 Nginx 场景默认）；
    # - xaccel：FastAPI 仅做鉴权与引用可见性校验，返回 `X-Accel-Redirect` 交给前端 Nginx
    #   的 internal location 直接读磁盘发文件，避免图片字节穿过 FastAPI 占用连接并发。
    IMAGE_DELIVERY: str = "file"
    # 生产容器是否允许启动时执行 create_all：默认 False（表结构唯一由 Alembic 迁移管理），
    # 仅本地开发/测试需自动建表时开启，避免 create_all 与迁移并发导致表冲突。
    AUTO_CREATE_SCHEMA: bool = False

    # 后台任务租约与重试（P0-3）：
    # - LEASE_SECONDS：任务持有时长，超租约且无心跳的任务由启动回收扫描接管；
    #   必须显著大于单次任务耗时（导出大报告 / 解析大文档），否则正常任务会被误回收。
    # - MAX_ATTEMPTS：达到上限仍失败则进死信（dead_letter_reason 记录原因），不再自动重试。
    # - BACKOFF_SECONDS：可重试错误的指数退避基数（第 n 次重试等待 base * 2^(n-1)）。
    TASK_LEASE_SECONDS: int = 600
    TASK_MAX_ATTEMPTS: int = 3
    TASK_BACKOFF_SECONDS: int = 30
    # 报告图片压缩：重采样分辨率上限（最长边像素）、JPEG 质量、正文图片统一宽度（cm）
    # 用于解决高分辨率截图（2-3MB/张）导致报告 docx 体积过大（>20MB）的问题
    REPORT_IMAGE_MAX_PX: int = 1600
    REPORT_IMAGE_QUALITY: int = 85
    REPORT_IMAGE_WIDTH_CM: float = 14.0

    # 报告导出 Word 基底模板，默认使用包内模板，可用环境变量指向定制文件
    REPORT_TEMPLATE: str = str(Path(__file__).resolve().parent.parent / "templates" / "report_template.docx")

    STORAGE_DIR: str = "storage"
    # P2-5：备份 / 恢复演练报告的只读可见目录；容器部署可挂载仓库 backups/ 后覆盖。
    BACKUP_DIR: str = "backups"

    SMTP_HOST: str = ""
    SMTP_PORT: int = 25
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_FROM: str = ""

    model_config = SettingsConfigDict(env_prefix="VP_", env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def _check_secret(self) -> "Settings":
        # 生产环境拒绝弱密钥：默认占位符或长度不足 32 字符，避免令牌可被伪造
        if not self.DEBUG and (self.SECRET_KEY in _INSECURE_KEYS or len(self.SECRET_KEY) < 32):
            raise ValueError(
                "VP_SECRET_KEY 必须为 >=32 字符的随机值且非默认占位符（可用 `openssl rand -hex 32` 生成）"
            )
        return self

    @property
    def account_email_enabled(self) -> bool:
        base = self.PUBLIC_BASE_URL.strip()
        parsed = urlparse(base)
        return bool(self.SMTP_HOST and parsed.scheme in ("http", "https") and parsed.netloc)

    @property
    def storage_path(self) -> Path:
        p = Path(self.STORAGE_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def storage_sub(self, *parts: str) -> Path:
        p = self.storage_path.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
