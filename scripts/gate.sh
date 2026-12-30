#!/usr/bin/env bash
# Talos 本地完整质量门禁（pre-push 与手动预跑共用同一缓存，支持分步命中跳过）。
#
# 用法：
#   bash scripts/gate.sh                        # 跑未命中缓存的门禁项（后端默认 4 worker 并行）
#   TALOS_GATE_WORKERS=2 bash scripts/gate.sh
#   TALOS_GATE_NO_CACHE=1 bash scripts/gate.sh  # 忽略缓存强制全跑一遍（通过后刷新缓存）
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

WORKERS="${TALOS_GATE_WORKERS:-4}"

fail() {
  echo "[gate] ✗ $1" >&2
  exit 1
}

PY="$ROOT/backend/.venv/Scripts/python"
[ -x "$PY" ] || PY="$ROOT/backend/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
[ -x "$PY" ] || fail "未找到 backend/.venv 解释器，请先按 AGENTS.md「常用命令」用 uv 创建"

gate_cache_hit() { ( cd "$ROOT/backend" && "$PY" -m scripts.gate_cache hit "$1" >/dev/null 2>&1 ); }
gate_cache_write() { ( cd "$ROOT/backend" && "$PY" -m scripts.gate_cache write "$1" >/dev/null 2>&1 || true ); }

# 依赖预检（PG 5432 / Redis 16379）：不可用时 fail-open 只跳过后端 pytest，且不写通过缓存
deps_up() {
  (exec 3<>"/dev/tcp/127.0.0.1/${1}") 2>/dev/null
}
DEPS_OK=1
if ! deps_up 5432 || ! deps_up 16379; then
  DEPS_OK=0
fi
if [ "$DEPS_OK" -eq 0 ] && [ "${TALOS_PREPUSH_STRICT:-0}" = "1" ]; then
  fail "PostgreSQL/Redis 未就绪且 TALOS_PREPUSH_STRICT=1"
fi

# 1. 后端静态检查（ruff + vulture）+ 契约检查：缓存项 backend-static
if gate_cache_hit backend-static; then
  echo "[gate] 跳过 后端静态与契约检查（已命中通过缓存）"
else
  echo "[gate] 后端静态检查（ruff + vulture）..."
  ( cd "$ROOT/backend" && "$PY" -m ruff check app scripts alembic tests ) || fail "ruff 未通过"
  ( cd "$ROOT/backend" && "$PY" -m vulture app --min-confidence 80 ) || fail "vulture 未通过"
  echo "[gate] 前后端契约检查（OpenAPI ↔ src/types/index.ts）..."
  ( cd "$ROOT/backend" && "$PY" -m scripts.check_api_contract ) || fail "前后端契约检查未通过"
  gate_cache_write backend-static
fi

# 2. 后端全量 pytest：默认 --workers 4 并行；缓存项 backend-pytest（test.sh 全量跑绿也会写入）
if gate_cache_hit backend-pytest; then
  echo "[gate] 跳过后端全量 pytest（工作区代码未变，已命中通过缓存）"
elif [ "$DEPS_OK" -eq 0 ]; then
  echo "[gate] ⚠ PostgreSQL/Redis 未就绪，跳过后端 pytest（fail-open，不写通过缓存）"
else
  echo "[gate] 后端全量 pytest（--workers $WORKERS 并行）..."
  bash scripts/test.sh --workers "$WORKERS" || fail "后端 pytest 未通过"
  gate_cache_write backend-pytest
fi

# 3. 前端三门禁（typecheck + vitest + build）：缓存项 frontend-gates
if gate_cache_hit frontend-gates; then
  echo "[gate] 跳过 前端三门禁（工作区代码未变，已命中通过缓存）"
else
  echo "[gate] 前端三门禁（typecheck + vitest + build）..."
  ( cd frontend \
    && node ./node_modules/vue-tsc/bin/vue-tsc.js --noEmit \
    && node ./node_modules/vitest/vitest.mjs run \
    && node ./node_modules/vite/bin/vite.js build ) || fail "前端三门禁未通过"
  gate_cache_write frontend-gates
fi

echo "[gate] ✓ 门禁全绿"
