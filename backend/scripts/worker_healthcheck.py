"""Docker 容器健康检查：探测指定 ARQ Worker 的 Redis 存活心跳键。

用法：`python -m scripts.worker_healthcheck light` 或 `... heavy`。
轻量 worker 维护 `arq:health-check`，重型 worker 维护 `arq:health-check:heavy`（30s 续期，TTL 61s）。
"""
import sys

from app.core.config import settings


def main() -> int:
    kind = (sys.argv[1] if len(sys.argv) > 1 else "light").strip().lower()
    key = "arq:health-check:heavy" if kind == "heavy" else "arq:health-check"
    try:
        import redis

        client = redis.Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        return 0 if client.exists(key) else 1
    except Exception as exc:  # noqa: BLE001  健康检查脚本失败即退出码 1
        print(f"worker heartbeat missing ({kind}): {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
