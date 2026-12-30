"""本地质量门禁通过缓存（`.git/talos-gate-cache`），供 pre-push / gate.sh / test.sh / test.ps1 共用。

设计：
- 缓存目录放在 `git rev-parse --git-dir` 下（自动兼容 worktree），不进版本库；
- 指纹只按工作区文件内容计算（已跟踪与未忽略未跟踪文件的内容 SHA-256 + 删除标记），
  不包含 commit hash —— 手动跑完全量测试后原样 `git commit` 再 `git push` 同样命中；
- 命中 TTL（默认 7200 秒）内直接复用；代码有任何字节改动都会改变指纹自动重跑；
  `TALOS_GATE_NO_CACHE=1` 强制忽略读取；TTL 由 `TALOS_GATE_CACHE_TTL` 控制（0 表示禁用读取）。

用法：
    python -m scripts.gate_cache hit <item>     # 命中退出码 0，未命中 1
    python -m scripts.gate_cache write <item>   # 写入通过标记
    python -m scripts.gate_cache fingerprint    # 打印当前工作区指纹
"""
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_TTL_SECONDS = 7200


def _git_dir(root: Path) -> Path | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--git-dir"], cwd=root,
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    p = Path(out)
    return p if p.is_absolute() else (root / p).resolve()


def compute_fingerprint(root: Path) -> str | None:
    """对所有 git 已跟踪/未忽略文件的内容及路径哈希（不读 .git，不依赖提交状态）。"""
    try:
        raw = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root, capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    files = sorted(p.decode("utf-8", "surrogateescape") for p in raw.split(b"\x00") if p)
    digest = hashlib.sha256()
    for rel in files:
        path = root / rel
        digest.update(rel.encode("utf-8", "surrogateescape") + b"\x00")
        if path.is_file():
            try:
                data = path.read_bytes()
            except OSError:
                digest.update(b"UNREADABLE")
                continue
            digest.update(hashlib.sha256(data).hexdigest().encode("ascii"))
        else:
            digest.update(b"DELETED")
        digest.update(b"\n")
    return digest.hexdigest()


def _ttl() -> int:
    if os.environ.get("TALOS_GATE_NO_CACHE", "0") == "1":
        return 0
    try:
        return max(int(os.environ.get("TALOS_GATE_CACHE_TTL", str(DEFAULT_TTL_SECONDS))), 0)
    except ValueError:
        return DEFAULT_TTL_SECONDS


def is_hit(root: Path, item: str) -> bool:
    ttl = _ttl()
    if ttl <= 0:
        return False
    gd = _git_dir(root)
    fp = compute_fingerprint(root)
    if gd is None or fp is None:
        return False
    marker = gd / "talos-gate-cache" / fp / f"{item}.ok"
    if not marker.is_file():
        return False
    age = time.time() - marker.stat().st_mtime
    return 0 <= age <= ttl


def write_ok(root: Path, item: str) -> bool:
    gd = _git_dir(root)
    fp = compute_fingerprint(root)
    if gd is None or fp is None:
        return False
    d = gd / "talos-gate-cache" / fp
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{item}.ok").write_text(str(time.time()), encoding="utf-8")
    except OSError:
        return False
    return True


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fingerprint":
        print(compute_fingerprint(root) or "")
        return 0
    item = sys.argv[2] if len(sys.argv) > 2 else ""
    if not item or "/" in item or "\\" in item:
        return 2
    if cmd == "hit":
        return 0 if is_hit(root, item) else 1
    if cmd == "write":
        write_ok(root, item)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
