"""登录失败计数与锁定：显式 `DISABLE_REDIS=True`（测试/无 Redis 单机）走进程内内存；
配置了 Redis 但运行中不可达时 fail-closed（抛 `SharedStateUnavailable` → 503），
避免多实例下限流计数分裂或被绕过。"""
import time

from app.core.config import settings

try:  # redis 已在依赖中，但连接可能不可用（如本地未启用 Redis 的单机运行）
    import redis.asyncio as aioredis
except Exception:  # noqa: BLE001
    aioredis = None  # type: ignore[assignment]

_redis = None
# 进程内降级存储：key -> (count, window_start_ts)
_mem: dict[str, tuple[int, float]] = {}


class SharedStateUnavailable(RuntimeError):
    """Redis 共享状态（token 轮换 / 限流计数）不可用，调用方须拒绝本次敏感请求（503）。"""


async def _get_redis():
    global _redis
    # DISABLE_REDIS：明确不使用 Redis（测试 / 无 Redis 的单机环境）→ 直接走进程内降级。
    # G7 的超时保证"不可达时有界"，本开关让"已知无 Redis"的场景零成本（不再逐次尝试连接）
    if aioredis is None or settings.DISABLE_REDIS:
        return None
    if _redis is None:
        # 必须显式设置连接/读写超时：Redis 不可达但对端 DROP 报文（而非主动拒绝）时，
        # 无超时的客户端会停在 TCP 握手阶段无限挂起，下方 except 的降级分支将永不触发（G7）
        _redis = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=settings.REDIS_TIMEOUT,
            socket_timeout=settings.REDIS_TIMEOUT,
        )
    return _redis


async def get_shared_redis():
    """供其它模块复用同一 Redis 客户端（连接池/超时口径唯一，见 tests/test_ratelimit_timeout.py 的 G7 守卫）。

    显式 `DISABLE_REDIS=True` 时返回 None（调用方走进程内降级）；配置了 Redis 但连接异常时
    抛 `SharedStateUnavailable`（fail-closed，见 token_store 的会话安全约束）。
    """
    return await _get_redis()


async def get_failures(key: str, window: int) -> int:
    if settings.DISABLE_REDIS:
        return _mem_get(key, window)
    try:
        r = await _get_redis()
        if r is not None:
            return int(await r.get(key) or 0)
    except Exception as exc:
        raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试") from exc
    raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试")


async def incr_failure(key: str, window: int) -> None:
    if settings.DISABLE_REDIS:
        _mem_incr(key, window)
        return
    try:
        r = await _get_redis()
        if r is not None:
            n = await r.incr(key)
            if n == 1:
                await r.expire(key, window)
            return
    except Exception as exc:
        raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试") from exc
    raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试")


def _mem_get(key: str, window: int) -> int:
    now = time.time()
    cnt, ts = _mem.get(key, (0, now))
    if now - ts > window:
        return 0
    return cnt


def _mem_incr(key: str, window: int) -> None:
    now = time.time()
    cnt, ts = _mem.get(key, (0, now))
    if now - ts > window:
        cnt, ts = 0, now
    _mem[key] = (cnt + 1, ts)


async def clear_failures(key: str) -> None:
    if settings.DISABLE_REDIS:
        _mem.pop(key, None)
        return
    try:
        r = await _get_redis()
        if r is not None:
            await r.delete(key)
    except Exception as exc:
        raise SharedStateUnavailable("限流状态存储暂不可用，请稍后重试") from exc
