"""采样报送凭据 API：签发、查看审计、接办冲突、跨端提交、交班确认与发布切换。

路由前缀 /api/sampling。与通用资源路由 /api/{module} 不冲突：
通用路由的 {entry_id} 为 int 转换，多段路径会落到本路由。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool

from app.services.sampling import sampling_service

router = APIRouter(prefix="/api/sampling", tags=["采样报送凭据与交班"])


async def _raw_body(request: Request) -> str:
    return (await request.body()).decode("utf-8")


def _json_or_empty(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


@router.get("/deploy/status")
def deploy_status() -> dict[str, Any]:
    """发布形态与同源静态部署状态（迁移探针/回切核查用）。"""
    return sampling_service.deploy_status()


@router.post("/deploy/switch")
async def deploy_switch(request: Request) -> JSONResponse:
    raw = await _raw_body(request)
    data = _json_or_empty(raw)
    result = await run_in_threadpool(
        sampling_service.switch_release,
        str(data.get("release") or ""),
        str(data.get("actor") or ""),
        str(data.get("note") or ""),
    )
    return JSONResponse(result, status_code=200 if result.get("ok") else 400)


@router.get("/credentials")
def list_credentials(station_key: str | None = None) -> dict[str, Any]:
    items = sampling_service.list_credentials(station_key)
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/credentials")
async def issue_credential(request: Request) -> JSONResponse:
    """签发采样报送凭据：服务端生成送件号（上传前已持久化）。"""
    raw = await _raw_body(request)
    data = _json_or_empty(raw)
    try:
        credential = await run_in_threadpool(sampling_service.issue_credential, data)
    except ValueError as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "message": "采样报送凭据已签发，送件号在上传前生成",
                         "credential": credential}, status_code=201)


@router.get("/credentials/{delivery_no}")
def get_credential(delivery_no: str) -> JSONResponse:
    credential = sampling_service.get_credential(delivery_no)
    if credential is None:
        return JSONResponse({"ok": False, "message": f"送件号 {delivery_no} 不存在"}, status_code=404)
    return JSONResponse({"ok": True, "credential": credential})


@router.post("/credentials/{delivery_no}/claim")
async def claim_credential(delivery_no: str, request: Request) -> JSONResponse:
    data = _json_or_empty(await _raw_body(request))
    result = await run_in_threadpool(
        sampling_service.claim,
        delivery_no,
        str(data.get("handler") or data.get("actor") or ""),
        str(data.get("role") or "successor"),
    )
    status_code = 200 if result.get("ok") else (409 if result.get("code") == "RECOVERY_CONFLICT" else 400)
    return JSONResponse(result, status_code=status_code)


@router.post("/credentials/{delivery_no}/submit")
async def submit_credential(delivery_no: str, request: Request) -> JSONResponse:
    """凭送件号提交水样补写。原始请求体逐字归档，返回状态随尝试记录保存。"""
    raw = await _raw_body(request)
    data = _json_or_empty(raw)
    source = str(data.get("source") or request.headers.get("x-client-source") or "direct")
    handler = str(data.get("handler") or request.headers.get("x-handler") or "")
    fault = request.headers.get("x-scenario-fault") or data.get("_fault")
    result = await run_in_threadpool(
        sampling_service.submit_report,
        delivery_no,
        raw,
        source=source,
        handler=handler,
        fault=str(fault) if fault else None,
    )
    return JSONResponse(result["body"], status_code=int(result.get("http_status", 200)))


@router.post("/credentials/{delivery_no}/handoff-confirm")
async def handoff_confirm(delivery_no: str, request: Request) -> JSONResponse:
    """站点登记交班人用凭据确认本班采集完成；未入账一律拒绝并返回待办归属。"""
    data = _json_or_empty(await _raw_body(request))
    result = await run_in_threadpool(
        sampling_service.confirm_handoff,
        delivery_no,
        str(data.get("confirmer") or data.get("actor") or ""),
        str(data.get("note") or ""),
    )
    if not result.get("ok"):
        return JSONResponse(result, status_code=409 if result.get("code") == "COLLECTION_NOT_POSTED" else 400)
    return JSONResponse(result, status_code=200)


@router.get("/shifts/{station_key}")
def shift_todo(station_key: str) -> dict[str, Any]:
    shift = sampling_service.shift_todo(station_key)
    return {"ok": shift is not None, "shift": shift}
