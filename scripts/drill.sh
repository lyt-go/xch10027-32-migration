#!/usr/bin/env bash
# station_st8 水质工作台迁移演练一键复现。
#
# 拓扑：
#   后端 + 静态发布同源托管 :8000  (FastAPI 托管 frontend/dist，/api 同源)
#   过渡版旧入口           :5173  (Vite dev，/api 代理到 8000)
#
# 用法：
#   ./scripts/drill.sh            # 构建前端、（按需）起服务、跑 61 项端到端演练
#   ./scripts/drill.sh --stop     # 停止本脚本启动的服务
#   SKIP_BUILD=1 ./scripts/drill.sh
#
# 说明：演练会在后端默认库 backend/runtime/workbench.sqlite3 上写入 station_st8
# 场景数据；如需完全干净复现，先执行：
#   rm -f backend/runtime/workbench.sqlite3*
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
EVIDENCE="$ROOT/scenario-evidence"
BACKEND_PID="$EVIDENCE/backend.pid"
VITE_PID="$EVIDENCE/vite.pid"
BACKEND_LOG="$EVIDENCE/backend.log"
VITE_LOG="$EVIDENCE/vite-dev.log"

mkdir -p "$EVIDENCE"

stop_services() {
  for pf in "$BACKEND_PID" "$VITE_PID"; do
    if [[ -f "$pf" ]]; then
      pid="$(cat "$pf" || true)"
      if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
        pkill -P "$pid" 2>/dev/null || true   # 带走 npm 拉起的 vite 子进程
        kill "$pid" 2>/dev/null || true
        echo "stopped pid $pid ($pf)"
      fi
      rm -f "$pf"
    fi
  done
}

if [[ "${1:-}" == "--stop" ]]; then
  stop_services
  exit 0
fi

health_ok() {
  local url="$1"
  curl -s -m 3 "$url/api/health" 2>/dev/null | grep -q '"ok":true'
}

# 1) 静态构建（vue-tsc 严格类型检查 + vite build）
if [[ "${SKIP_BUILD:-0}" != "1" ]]; then
  echo "==> 构建静态发布 frontend/dist"
  ( cd "$ROOT/frontend" && npm run build )
fi

# 2) 后端（若 8000 已有健康服务则复用，否则启动）
if health_ok "http://127.0.0.1:8000"; then
  echo "==> 复用已在运行的后端 :8000"
else
  echo "==> 启动后端 :8000（含 frontend/dist 同源静态托管）"
  cd "$ROOT/backend"
  nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 \
    > "$BACKEND_LOG" 2>&1 &
  echo $! > "$BACKEND_PID"
  cd "$ROOT"
fi

# 3) Vite 过渡开发代理（若 5173 已有健康代理则复用）
if health_ok "http://127.0.0.1:5173"; then
  echo "==> 复用已在运行的过渡版 :5173"
else
  echo "==> 启动 Vite 过渡版 :5173（/api 代理 8000）"
  cd "$ROOT/frontend"
  VITE_PROXY_TARGET=http://127.0.0.1:8000 \
    nohup npm run dev > "$VITE_LOG" 2>&1 &
  echo $! > "$VITE_PID"
  cd "$ROOT"
fi

# 4) 等待就绪
for i in $(seq 1 60); do
  health_ok "http://127.0.0.1:8000" && health_ok "http://127.0.0.1:5173" && break
  sleep 1
done
health_ok "http://127.0.0.1:8000" || { echo "后端未就绪，见 $BACKEND_LOG"; exit 1; }
health_ok "http://127.0.0.1:5173" || { echo "Vite 未就绪，见 $VITE_LOG"; exit 1; }
echo "==> 双栈就绪"

# 5) 服务层顺序/门禁隔离核查（临时库，不影响主库）
echo "==> 隔离核查：幂等顺序与交班门禁"
"$ROOT/backend/.venv/bin/python" "$SCRIPT_DIR/check_idempotency_order.py"

# 6) 端到端演练（真实 HTTP 打 5173 与 8000）
echo "==> 运行 station_st8 端到端演练"
python3 "$SCRIPT_DIR/run_drill.py" --out "$EVIDENCE"

echo
echo "全部完成。报告：$EVIDENCE/DRILL-REPORT.md"
echo "旧入口（过渡版）：http://127.0.0.1:5173/station_register"
echo "静态发布（新页）：http://127.0.0.1:8000/station_register"
echo "凭据工作台：      http://127.0.0.1:8000/sampling"
