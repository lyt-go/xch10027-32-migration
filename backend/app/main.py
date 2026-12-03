"""海洋环境监测数据分析系统 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health

静态部署：前端执行 `npm run build` 后产物在 frontend/dist，本服务会自动挂载：
- /assets/*            构建哈希资源（StaticFiles）
- 其余非 /api 的 GET   回退到 dist/index.html（Vue history 路由，
  因此 /station_register、/water_quality、/sampling/:code 等旧/新直接地址都可打开）
此时页面与 /api 同源，不再依赖 Vite 开发代理；5173 的 Vite dev 仍可作为
过渡版（开发代理）与回切目标并行运行。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.routers import ROUTERS
from app.store import store

# backend/app/main.py → parents[2] = /workspace，前端构建目录在 /workspace/frontend/dist。
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

app = FastAPI(title="海洋环境监测数据分析系统", version="1.1.0-migration")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins
    + [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)


# ── 静态发布托管（同源 /api） ────────────────────────────────
# 仅当 frontend/dist 已构建时启用；未构建时后端仍是纯 API + Vite 代理开发形态。
if FRONTEND_DIST.is_dir():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="static-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        """Vue history 模式回退：业务直接地址一律返回 index.html。"""
        if full_path.startswith("api/"):
            return JSONResponse({"ok": False, "message": "接口不存在"}, status_code=404)
        index_file = FRONTEND_DIST / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        return JSONResponse(
            {"ok": False, "message": f"静态发布产物缺失：{index_file}"},
            status_code=503,
        )
