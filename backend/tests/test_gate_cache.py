"""本地门禁通过缓存（scripts/gate_cache.py）回归测试：指纹稳定性、变更失效与 TTL/开关。"""
import subprocess
from pathlib import Path

from scripts import gate_cache


def _run(cwd: Path, *args: str) -> None:
    subprocess.run(list(args), cwd=cwd, check=True, capture_output=True)


def test_fingerprint_stable_across_commit_but_changes_on_edit(tmp_path, monkeypatch):
    """未提交改动与刚 commit 后的同一文件内容指纹一致；改一个字符指纹即失效。"""
    _run(tmp_path, "git", "init")
    _run(tmp_path, "git", "config", "user.email", "test@example.com")
    _run(tmp_path, "git", "config", "user.name", "test")
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    _run(tmp_path, "git", "add", "a.txt")
    _run(tmp_path, "git", "commit", "-m", "init")
    monkeypatch.setattr(gate_cache, "_git_dir", lambda root: root / ".git")
    fp1 = gate_cache.compute_fingerprint(tmp_path)
    assert gate_cache.write_ok(tmp_path, "backend-pytest")
    assert gate_cache.is_hit(tmp_path, "backend-pytest") is True
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    fp2 = gate_cache.compute_fingerprint(tmp_path)
    assert fp2 != fp1 and not gate_cache.is_hit(tmp_path, "backend-pytest")
    gate_cache.write_ok(tmp_path, "backend-pytest")
    _run(tmp_path, "git", "add", "a.txt")
    _run(tmp_path, "git", "commit", "-m", "change")
    assert gate_cache.compute_fingerprint(tmp_path) == fp2
    assert gate_cache.is_hit(tmp_path, "backend-pytest") is True
    (tmp_path / "b.py").write_text("print(1)\n", encoding="utf-8")
    assert gate_cache.compute_fingerprint(tmp_path) != fp2


def test_ttl_and_no_cache_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(gate_cache, "_git_dir", lambda root: root / ".git")
    monkeypatch.setattr(gate_cache, "compute_fingerprint", lambda root: "fixed-fp")
    monkeypatch.delenv("TALOS_GATE_NO_CACHE", raising=False)
    monkeypatch.setenv("TALOS_GATE_CACHE_TTL", "60")
    gate_cache.write_ok(tmp_path, "backend-pytest")
    assert gate_cache.is_hit(tmp_path, "backend-pytest") is True
    monkeypatch.setenv("TALOS_GATE_CACHE_TTL", "0")
    assert gate_cache.is_hit(tmp_path, "backend-pytest") is False
    monkeypatch.setenv("TALOS_GATE_CACHE_TTL", "60")
    monkeypatch.setenv("TALOS_GATE_NO_CACHE", "1")
    assert gate_cache.is_hit(tmp_path, "backend-pytest") is False
