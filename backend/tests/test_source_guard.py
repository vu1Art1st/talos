"""源码结构守卫：防止已修复的安全缺陷以同样形态回归。

守护三类模式（命中即失败）：
1. 附件路径裸拼接：`settings.storage_path / <数据库或请求体字段>`，或对
   `report_file_path` / `appeal_file_path` 直接做路径拼接——两者都必须经
   `app/core/storage.py::resolve_storage_path`（安全审计 TALOS-2026-001/002）；
2. `app/` 内的直接出站调用（`urlopen` / `requests.*`）：出站目标必须经
   `app/core/outbound.py` 校验，报告导出的远程图片已改为「只内嵌本地文件」
   （安全审计 TALOS-2026-003/004）；
3. 复测标题聚合入口必须转义：`sync_vul_retest_html` 内出现 `html_mod.escape`
   （安全审计 TALOS-2026-005）；
4. 发布脚本 `scripts/upgrade.sh` 的 fail-open 步骤（数据回填 / 缓存清理等）必须经
   `record_warning` 登记并在升级末尾汇总，禁止 `|| echo` 单行兜底（2026-09-22 静默回填事故：
   提示被后续输出淹没 → 报告复测三态长期显示「未发起复测」而无人察觉）。

这些约定无法由类型系统或普通单测覆盖（改错是"能跑通但越界"），故用源码级守卫固化。
"""
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"

# 规则 1a：storage_path 与附件字段出现在同一行 → 必须走 resolve_storage_path
_STORAGE_JOIN = re.compile(r"storage_path\s*/")
_ATTACHMENT_FIELDS = ("report_file_path", "appeal_file_path")
# 规则 1b：直接对「来自请求体/数据库对象」的字段做路径拼接
_EXTERNAL_FIELD_JOIN = re.compile(
    r"storage_path\s*/\s*(?:row|record|obj|body|data|item|payload)\s*[\.\[]"
)
# 规则 2：直接出站调用（httpx 走 core/outbound / 配置 URL 属受控场景，不在本规则内）
_DIRECT_OUTBOUND = re.compile(r"\b(?:urlopen|requests\.(?:get|post|put|head))\s*\(")


def _iter_py_files():
    return [p for p in APP_DIR.rglob("*.py") if "__pycache__" not in p.parts]


def _scan(pattern: re.Pattern[str], *, with_attachment_fields: bool = False) -> list[str]:
    hits: list[str] = []
    for path in _iter_py_files():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not pattern.search(line):
                continue
            if with_attachment_fields and not any(f in line for f in _ATTACHMENT_FIELDS):
                continue
            hits.append(f"{path.relative_to(APP_DIR)}:{lineno}: {line.strip()}")
    return hits


def test_no_raw_storage_path_join_with_attachment_field():
    hits = _scan(_STORAGE_JOIN, with_attachment_fields=True)
    assert not hits, (
        "附件路径不得直接拼接 storage_path（应改用 core.storage.resolve_storage_path）：\n"
        + "\n".join(hits)
    )


def test_no_raw_storage_path_join_with_external_field():
    hits = _scan(_EXTERNAL_FIELD_JOIN)
    assert not hits, (
        "禁止用请求体/数据库对象字段直接拼接 storage_path（越界读写风险）：\n" + "\n".join(hits)
    )


def test_no_direct_outbound_call():
    hits = _scan(_DIRECT_OUTBOUND)
    assert not hits, (
        "app/ 内不得直接使用 urlopen/requests 出站（应经 core.outbound 校验或改为本地文件）：\n"
        + "\n".join(hits)
    )


def test_retest_html_aggregation_escapes_title():
    source = (APP_DIR / "services" / "vul_service.py").read_text(encoding="utf-8")
    start = source.index("async def sync_vul_retest_html")
    body = source[start:]
    assert "html_mod.escape" in body, "复测标题聚合必须转义 title（TALOS-2026-005）"
    # 自产标题不含外部输入，但自定义 title 分支必须先转义再拼接
    assert 'html_mod.escape(r.title.strip())' in body


# ---------- 批次 E：图片鉴权 / 安全响应头的回归守卫（配置类改动，靠源码断言固化） ----------
_REPO_ROOT = APP_DIR.parent.parent


def test_images_not_served_by_static_mount():
    """图片不得回退为静态直出（批次 E-1：需登录下发）。"""
    main_src = (APP_DIR / "main.py").read_text(encoding="utf-8")
    assert "StaticFiles" not in main_src, (
        "main.py 不得再挂载 StaticFiles（图片/附件必须走鉴权接口，见 app/api/images.py）"
    )
    images_src = (APP_DIR / "api" / "images.py").read_text(encoding="utf-8")
    assert "get_image_viewer" in images_src, "图片端点必须依赖 get_image_viewer 做认证"


def test_nginx_security_headers_present():
    """前端 Nginx 必须带点击劫持/嗅探/来源等安全响应头（批次 E-2）。"""
    conf = (_REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    for header in (
        'add_header X-Frame-Options "DENY"',
        'add_header X-Content-Type-Options "nosniff"',
        "add_header Referrer-Policy",
        "add_header Permissions-Policy",
        "Content-Security-Policy",
        "server_tokens off",
    ):
        assert header in conf, f"nginx.conf 缺少安全响应头：{header}"
    # CSP 处于观察期：必须仍是 Report-Only（强制模式需同步确认前端无违规后再改）
    assert "Content-Security-Policy-Report-Only" in conf


def test_nginx_forwards_all_storage_paths():
    """nginx 必须整体转发 `/storage/`：漏掉的子路径会落到 SPA 首页返回 HTML，图片直接破图。

    2026-10-06 事故：预置头像挂在 `/storage/avatars/<id>.webp`，而 nginx 只转发了
    `/storage/uploads/images/`，于是未匹配的请求被 `try_files ... /index.html` 兜住、
    返回 `200 + text/html`——`<img>` 解不出图，只显示 alt 文字。本地 dev.ps1 走 Vite
    代理（整段 `/storage` 转发）不经过 nginx，所以「本地正常、Docker/VPS 异常」。
    """
    conf = (_REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "location /storage/ {" in conf, (
        "nginx 未整体转发 /storage/：新增的 /storage/<子路径> 会静默变成 HTML 首页"
    )


def test_nginx_xaccel_internal_location_not_public():
    """`X-Accel-Redirect` 内部下发路径必须声明 `internal`，禁止被改成外部匿名可直访。

    一旦 `_talos_storage/` 去掉 `internal`，攻击者无需 `vp_img` Cookie 或 Bearer 令牌即可
    直接绕过 FastAPI 鉴权枚举下载 `/storage` 内全部图片（退回 2026-09-19 安全审计 TALOS-2026-006）。
    """
    conf = (_REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    m = re.search(r"location\s+/_talos_storage/\s*\{([^}]*)\}", conf, re.S)
    assert m is not None, "nginx.conf 缺少 /_talos_storage/ 加速内部 location"
    assert "internal;" in m.group(1), "/_talos_storage/ 必须包含 internal，禁止外部直接访问"
    compose = (_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "storage_data:/app/storage:ro" in compose, "frontend 容器必须以只读方式挂载 storage_data 供 Nginx 下发图片"


def test_must_change_password_enforced_server_side():
    """未改密拦截必须留在依赖层（批次 E-6），不得只在前端弹框。"""
    src = (APP_DIR / "core" / "deps.py").read_text(encoding="utf-8")
    assert "_enforce_password_change" in src
    assert "X-Must-Change-Password" in src
    assert "must_change_password" in src


def test_scripts_app_references_resolve():
    """运维脚本对 app 模块的引用必须有效。

    2026-09-19 生产踩坑：`scripts/backfill_retest.py` 在批次 C 重构后仍从
    `app.api.v1.vulns` 导入已迁走的 `_sync_vul_retest_html`，脚本不参与测试收集，
    直到运维在容器里执行回填才报 ImportError。此处以静态解析固化守卫。
    """
    from scripts._check_imports import collect_problems

    problems = collect_problems()
    assert not problems, "脚本引用了不存在的模块/符号：\n" + "\n".join(problems)


# ---------- 发布脚本：fail-open 步骤必须显式登记告警（2026-09-22 静默回填事故整改） ----------
_UPGRADE_SH = _REPO_ROOT / "scripts" / "upgrade.sh"
# 维护类步骤：数据回填 / 构建缓存清理等「失败不阻断升级」的命令
_MAINTENANCE_CMD = re.compile(r"(?:compose run --rm api python -m scripts\.|builder prune)")
_LEGACY_SWALLOW = re.compile(r"\|\|\s*echo")


def test_upgrade_fail_open_steps_are_registered():
    """upgrade.sh 的 fail-open 步骤不得再用 `|| echo` 单行兜底，必须经 record_warning 登记。

    背景（2026-09-22）：`[4.6/5]` 源报告回填静默失败——单行「可稍后手动执行」提示被后续输出淹没，
    报告维度复测三态长期显示「未发起复测」而无人察觉。硬依赖（pull / build / migrate）不在此列，
    它们失败即中止（`set -euo pipefail`），报错本身即可见。
    """
    source = _UPGRADE_SH.read_text(encoding="utf-8")
    offenders = [
        f"{lineno}: {line.strip()}"
        for lineno, line in enumerate(source.splitlines(), start=1)
        # 注释行不受限（便于在脚本里写「不这样做」的反例说明）
        if not line.lstrip().startswith("#")
        and _MAINTENANCE_CMD.search(line)
        and _LEGACY_SWALLOW.search(line)
    ]
    assert not offenders, (
        "维护类步骤失败必须写成 `if ! <命令>; then record_warning …; fi`，"
        "禁止 `|| echo` 单行兜底（会被后续输出淹没）：\n" + "\n".join(offenders)
    )
    assert "record_warning()" in source, "upgrade.sh 缺少 record_warning 辅助函数"
    assert 'WARN_COUNT}" -gt 0' in source, "upgrade.sh 末尾缺少 fail-open 失败汇总分支"
    assert "notify.sh" in source, "升级末尾必须对 fail-open 步骤失败做渠道通知"
