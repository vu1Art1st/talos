"""图片下发模式与全链路集成回归测试（X-Accel-Redirect 改造专项）。

覆盖：
1. X-Accel-Redirect 仅在「Nginx 反代请求头 X-Talos-Accel=1 + IMAGE_DELIVERY=xaccel」且鉴权/引用可见性
   全部通过时返回；直连 API（无该头）自动回退 FileResponse；越权/匿名/路径穿越一律 401/404 且不返回重定向。
2. 模拟 Nginx `internal` location 消费 X-Accel-Redirect：内部转发能读到与上传字节一致的图片与正确
   Content-Type，外部直接请求 `/_talos_storage/...` 被拒绝（internal 语义）。
3. 富文本上传图片 → 报告 Word 导出内嵌图片 → 导出 docx 再次导入解析图片（识别与落盘完整）。
"""
from io import BytesIO
import mimetypes
from pathlib import Path
import zipfile

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.storage import resolve_storage_path

def _make_png_bytes() -> bytes:
    """生成合法 300x150 PNG 截图字节（模拟真实漏洞截图）。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (300, 150), (220, 40, 40))
    ImageDraw.Draw(img).rectangle((20, 20, 280, 130), outline=(255, 255, 255), width=3)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


_PNG_BYTES = _make_png_bytes()


async def _simulate_nginx_storage_gateway(
    client: AsyncClient, url: str, headers: dict | None = None,
) -> tuple[int, bytes, str]:
    """模拟 Nginx 对 `/storage/...` 与 `/_talos_storage/` 的完整处理：

    1. 浏览器外部请求 `/_talos_storage/...` 因 `internal` 被 Nginx 直接以 404 拒绝（不转发后端）；
    2. 浏览器请求 `/storage/...` 转发 FastAPI，并附带 `X-Talos-Accel: 1`；
    3. 若后端返回 `X-Accel-Redirect`，Nginx 内部按 alias 映射到 storage 根读取文件返回给浏览器；
    4. 若后端直接返回 200 FileResponse（非加速回退），则透传后端字节流。
    """
    clean_url = url.split("?")[0]
    if clean_url.startswith("/_talos_storage/"):
        return 404, b"", ""
    fwd_headers = dict(headers or {})
    fwd_headers["X-Talos-Accel"] = "1"
    resp = await client.get(clean_url, headers=fwd_headers)
    accel = resp.headers.get("x-accel-redirect", "")
    if accel:
        if not accel.startswith("/_talos_storage/"):
            return 403, b"", ""
        rel = accel.removeprefix("/_talos_storage/")
        if ".." in rel.split("/") or rel.startswith("/"):
            return 403, b"", ""
        path = Path(settings.storage_path) / rel
        if not path.is_file():
            return 404, b"", ""
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return 200, path.read_bytes(), ctype
    return resp.status_code, resp.content, resp.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_image_xaccel_auth_and_direct_fallback(client: AsyncClient, auth: dict, monkeypatch):
    """鉴权前后一致：xaccel 不放宽任何鉴权/引用/越界约束，直连请求自动回退原图字节。"""
    monkeypatch.setattr(settings, "IMAGE_DELIVERY", "xaccel")
    # 1) 上传一张真实图片（走 /upload/image）
    up = await client.post(
        "/api/v1/upload/image", headers=auth,
        files={"file": ("proof.png", _PNG_BYTES, "image/png")},
    )
    assert up.status_code == 200, up.text
    url = up.json()["url"]
    name = url.rsplit("/", 1)[-1]

    # 上传后暂未写入富文本引用：/upload/image 的图片在引用前匿名仍 401，登录态可见（无其它引用时放行）
    # 2) 直连 API（不带 X-Talos-Accel）即使在 xaccel 模式下也返回原始字节（防误配置裂图）
    direct = await client.get(url, headers=auth)
    assert direct.status_code == 200 and direct.content == _PNG_BYTES
    assert "x-accel-redirect" not in {k.lower() for k in direct.headers}

    # 3) 把图片引用写入漏洞富文本，开启 xaccel 后走 Nginx 头能拿到 X-Accel-Redirect
    vul = (await client.post(
        "/api/v1/vulns", headers=auth,
        json={"title": f"XAccel测试漏洞_{name[:6]}", "level": 20, "description_html": f'<p><img src="{url}"></p>'},
    )).json()
    assert vul.get("id")

    via_nginx = await client.get(url, headers={**auth, "X-Talos-Accel": "1"})
    assert via_nginx.status_code == 200
    assert via_nginx.headers.get("x-accel-redirect") == f"/_talos_storage/uploads/images/{name}"
    assert via_nginx.headers.get("content-type") == "image/png"

    # 模拟 Nginx 消化 X-Accel-Redirect：返回完整字节
    code, body, ctype = await _simulate_nginx_storage_gateway(client, url, auth)
    assert code == 200 and body == _PNG_BYTES and ctype == "image/png"

    # 外部直接请求内部路径一律被 Nginx 拒绝
    code_int, _, _ = await _simulate_nginx_storage_gateway(
        client, f"/_talos_storage/uploads/images/{name}", auth,
    )
    assert code_int == 404

    # 匿名请求（无 Cookie 无 Bearer）即便带 X-Talos-Accel 也是 401，且无 X-Accel-Redirect
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        r_anon = await anon.get(url, headers={"X-Talos-Accel": "1"})
        assert r_anon.status_code == 401 and "x-accel-redirect" not in r_anon.headers
        # 路径穿越/非法文件名同样 404 且不产生内部跳转
        r_bad = await anon.get("/storage/uploads/images/..%2F..%2Fetc%2Fpasswd", headers={"X-Talos-Accel": "1"})
        assert r_bad.status_code == 404 and "x-accel-redirect" not in r_bad.headers

    # 预置头像（不在 storage 卷内）继续走 FileResponse，不走 X-Accel-Redirect
    from app.constants import AVATAR_PRESETS

    first_preset = next(iter(AVATAR_PRESETS))
    r_av = await client.get(f"/storage/avatars/{first_preset}.webp", headers={**auth, "X-Talos-Accel": "1"})
    assert r_av.status_code == 200 and "x-accel-redirect" not in r_av.headers and len(r_av.content) > 0


@pytest.mark.asyncio
async def test_docx_roundtrip_with_images_under_xaccel(client: AsyncClient, auth: dict, monkeypatch):
    """图片录入 → 导出报告内嵌图片 → 导入导出后的 docx 再次识别图片 → 加速下发字节一致。"""
    monkeypatch.setattr(settings, "IMAGE_DELIVERY", "xaccel")
    system = "图片加速闭环验证系统"
    up = await client.post(
        "/api/v1/upload/image", headers=auth,
        files={"file": ("vuln_pic.png", _PNG_BYTES, "image/png")},
    )
    img_url = up.json()["url"]

    # 站内录入带图漏洞 → 生成报告
    vul = (await client.post(
        "/api/v1/vulns", headers=auth,
        json={
            "title": "图片加速闭环漏洞甲", "level": 20,
            "testing_plan_id": (await _create_plan(client, auth, system))["id"],
            "description_html": f'<p>存在越权问题</p><p><img src="{img_url}"></p>',
            "reproduce_html": f'<p><img src="{img_url}"></p>',
        },
    )).json()
    vid = vul["id"]
    # 报告生成：创建并导出
    rep = (await client.post(
        "/api/v1/reports/from-vulns", headers=auth,
        json={"title": f"{system}渗透测试报告", "vul_ids": [vid], "system_name": system},
    )).json()
    rid = rep["id"]

    # 导出 Word：内部 _localize_images 直接读本地 storage，不经 HTTP 图片接口，必须完整内嵌图片
    exp = await client.post(f"/api/v1/reports/{rid}/export", headers=auth, json={"fmt": "docx"})
    assert exp.status_code == 200, exp.text
    job_id = exp.json()["id"]
    for _ in range(30):
        jobs = (await client.get(f"/api/v1/reports/{rid}/exports", headers=auth)).json()
        job = next(j for j in jobs if j["id"] == job_id)
        if job["status"] in ("done", "failed"):
            break
        import asyncio
        await asyncio.sleep(0.2)
    assert job["status"] == "done", job
    dl = await client.get(f"/api/v1/reports/exports/{job_id}/download", headers=auth)
    assert dl.status_code == 200

    # 验证导出的 docx zip 内确实包含内嵌图片媒体文件
    with zipfile.ZipFile(BytesIO(dl.content)) as zf:
        media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
    assert media_files, "导出的报告 docx 必须内嵌图片（word/media/*）"

    # 把导出的报告重新走导入解析：图片被提取落盘、HTML 引用 /storage/uploads/images/
    # 改名使其标题含「复测」也可以（这里按新文件名触发业务指纹不同）
    up_imp = await client.post(
        "/api/v1/imports", headers=auth,
        files={"file": (f"20261221{system}渗透测试报告.docx", BytesIO(dl.content),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up_imp.status_code == 200, up_imp.text
    bid = up_imp.json()["id"]
    import asyncio
    detail = None
    for _ in range(50):
        detail = (await client.get(f"/api/v1/imports/{bid}", headers=auth)).json()
        if detail["batch"]["status"] in ("parsed", "failed"):
            break
        await asyncio.sleep(0.2)
    assert detail["batch"]["status"] == "parsed", detail["batch"]
    imported = detail["records"][0]
    all_html = imported["description_html"] + imported["reproduce_html"] + imported["solution_html"]
    assert "/storage/uploads/images/" in all_html, imported

    # 提取导入记录中引用的图片文件名，经模拟 Nginx X-Accel 链路读取并验证是合法图片字节
    import re

    m = re.search(r"/storage/uploads/images/([0-9a-f]{32}\.\w+)", all_html)
    assert m is not None
    extracted_url = f"/storage/uploads/images/{m.group(1)}"
    local_path = resolve_storage_path(f"uploads/images/{m.group(1)}")
    expected_bytes = local_path.read_bytes()

    code, body, ctype = await _simulate_nginx_storage_gateway(client, extracted_url, auth)
    assert code == 200 and body == expected_bytes and ctype.startswith("image/")
    # 非加速直连同样返回相同字节
    direct = await client.get(extracted_url, headers=auth)
    assert direct.status_code == 200 and direct.content == expected_bytes

    # 确认导入生成的报告章节保留图片引用，报告快照接口正常返回
    c = await client.post(f"/api/v1/imports/{bid}/confirm", headers=auth, json={})
    assert c.status_code == 200, c.text


async def _create_plan(client: AsyncClient, auth: dict, system: str) -> dict:
    p = (await client.post("/api/v1/testing-plans", headers=auth, json={"system_name": system})).json()
    await client.post(f"/api/v1/testing-plans/{p['id']}/claim", headers=auth)
    return p
