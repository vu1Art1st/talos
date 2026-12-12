"""Word 导入查重：文件哈希与报告业务指纹的唯一实现。"""
import hashlib
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ImportBatch


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def build_report_fingerprint(doc_kind: str, meta: dict | None, records: list) -> str:
    """报告业务指纹：系统、日期、初测/复测轮次与规范化漏洞标题集合。"""
    if doc_kind != "report":
        return ""
    payload = meta or {}
    titles: list[str] = []
    for rec in records:
        title = rec.get("title") if isinstance(rec, dict) else getattr(rec, "title", "")
        if title:
            titles.append(_normalize(title))
    parts = [
        _normalize(payload.get("system_name")),
        _normalize(payload.get("report_date")),
        "1" if payload.get("is_retest") else "0",
        str(int(payload.get("retest_round_seq") or 0)),
        "\n".join(sorted(titles)),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


async def find_duplicate_batch(
    session: AsyncSession,
    *,
    file_sha256: str = "",
    report_fingerprint: str = "",
    exclude_id: int | None = None,
) -> ImportBatch | None:
    """按文件哈希或业务指纹查找最近一条历史导入批次。"""
    if not file_sha256 and not report_fingerprint:
        return None
    stmt = select(ImportBatch)
    if file_sha256:
        stmt = stmt.where(ImportBatch.file_sha256 == file_sha256)
    else:
        stmt = stmt.where(ImportBatch.report_fingerprint == report_fingerprint)
    if exclude_id is not None:
        stmt = stmt.where(ImportBatch.id != exclude_id)
    return (await session.execute(stmt.order_by(ImportBatch.id.desc()).limit(1))).scalar_one_or_none()
