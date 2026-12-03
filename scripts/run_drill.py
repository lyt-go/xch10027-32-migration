#!/usr/bin/env python3
"""station_st8 水质工作台迁移端到端演练（纯标准库，真实 HTTP 打真实服务）。

时序（与任务叙述逐条对应）：
  0. 基线计数；经旧代理(5173)登记 station_st8 站点；
  1. 过渡版(5173)签发 station_st8 的采样报送凭据 → 服务端生成送件号（上传前）；
  2. 旧窗口凭送件号发出「第一次采样」上传，注入回包前中断（客户端超时，服务端归档原录入）；
  3. 切换到静态发布(8000 同源托管 dist)，校验深链/资源/同源接口；
  4. 接替者在静态版打开凭据并接办；原值班人在旧端重复声明 → 恢复权限冲突；
  5. 未入账时从站点登记口径提交交班确认 → 被门禁拦截，待办指向实际接手人；
  6. 旧页用 7.6℃ 实际提交（首次入账）；新页接手填写 7.8℃ 实际提交（幂等去重）；
  7. 校验登记关联与水质统计总共只增加一条、采用值为 7.6；
  8. 从站点登记口径实际提交交班确认 → 结掉当班采集，返回当前办理人与实际读数；
  9. 回切过渡版；回切后从两边(5173/8000)核查送件号审计与下载 CSV（标题、行数、取值、字节一致）。

用法：
  python3 run_drill.py [--old http://127.0.0.1:5173] [--new http://127.0.0.1:8000]
                      [--out /workspace/scenario-evidence]
退出码：所有关键检查通过为 0，否则为 1。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

FIRST_TEMP = "7.6℃"
OLD_TEMP = "7.6℃"
NEW_TEMP = "7.8℃"
STATION_KEY = "station_st8"
STATION_NAME = "舟山第八站ST8"
SHIFT_DATE = "2026-12-03"
DUTY = "沈值（原值班人）"
SUCCESSOR = "林接（接替人）"
HANDOFF_PERSON = "沈值（交班人）"

WATER_HEADER = ["id", "监测站点", "水温读数", "盐度读数", "溶解氧", "pH值", "浊度",
                "监测时间", "备注说明", "status"]
STATION_HEADER = ["id", "站点编号", "站点名称", "所属海域", "经纬坐标", "站点类型",
                  "建站日期", "登记人", "备注说明", "status"]


class Recorder:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.req_dir = out / "requests"
        self.csv_dir = out / "csv"
        self.req_dir.mkdir(parents=True, exist_ok=True)
        self.csv_dir.mkdir(parents=True, exist_ok=True)
        self.checks: list[dict] = []
        self.artifacts: list[str] = []
        self._seq = 0

    def check(self, name: str, cond: bool, detail: object = "") -> bool:
        ok = bool(cond)
        self.checks.append({"name": name, "ok": ok, "detail": detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} :: {detail}")
        return ok

    def artifact(self, rel: str, content: str | bytes) -> Path:
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(path, mode, encoding=None if isinstance(content, bytes) else "utf-8") as fh:
            fh.write(content)
        self.artifacts.append(str(path.relative_to(self.out)))
        return path

    def dump_json(self, rel: str, obj: object) -> Path:
        return self.artifact(rel, json.dumps(obj, ensure_ascii=False, indent=2))

    def next_tag(self, prefix: str) -> str:
        self._seq += 1
        return f"{self._seq:02d}-{prefix}"


def http_json(method: str, url: str, body: object = None, headers: dict | None = None,
              timeout: float = 30) -> tuple[int | None, dict, dict | None, str]:
    """返回 (status, headers, json_or_None, raw_text)。客户端中断时 status=None。"""
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        if isinstance(body, (bytes, str)):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            status = resp.status
            rh = dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        status = exc.code
        rh = dict(exc.headers)
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
        return None, {}, None, f"__CLIENT_INTERRUPTED__:{type(exc).__name__}:{exc}"
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    return status, rh, parsed, raw


def http_bytes(method: str, url: str, timeout: float = 30) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def wait_health(rec: Recorder, old: str, new: str, tries: int = 40) -> None:
    for _ in range(tries):
        s1, _, j1, _ = http_json("GET", f"{new}/api/health", timeout=3)
        s2, _, j2, _ = http_json("GET", f"{old}/api/health", timeout=3)
        if s1 == 200 and j1 and j1.get("ok") and s2 == 200 and j2 and j2.get("ok"):
            rec.check("服务就绪：8000 后端/静态 + 5173 代理", True, f"modules={j1.get('modules')}")
            return
        time.sleep(1)
    raise RuntimeError("服务未就绪：请先启动 backend(8000) 与 vite(5173)")


def quality_payload(temp: str, remark: str) -> dict:
    return {
        "监测站点": STATION_NAME,
        "水温读数": temp,
        "盐度读数": "31.2psu",
        "溶解氧": "7.9mg/L",
        "pH值": "8.10",
        "浊度": "3.1NTU",
        "监测时间": SHIFT_DATE,
        "备注说明": remark,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", default="http://127.0.0.1:5173")
    ap.add_argument("--new", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default="/workspace/scenario-evidence")
    args = ap.parse_args()
    old, new = args.old.rstrip("/"), args.new.rstrip("/")
    rec = Recorder(Path(args.out))
    summary: dict = {"old_entry": old, "static_entry": new, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    failures = 0

    def need(name: str, cond: bool, detail: object = "") -> bool:
        nonlocal failures
        ok = rec.check(name, cond, detail)
        if not ok:
            failures += 1
        return ok

    wait_health(rec, old, new)

    # ── 0. 基线 ─────────────────────────────────────────────
    _, _, wq0, _ = http_json("GET", f"{new}/api/water_quality?page=1&size=200")
    water_before = int(wq0["total"]) if wq0 else -1
    st0 = next((r for r in wq0["items"] if r.get("监测站点") == STATION_NAME), None) if wq0 else None
    need("基线：station_st8 站点水样数为 0", st0 is None, f"water_total_before={water_before}")
    _, _, stlist0, _ = http_json("GET", f"{new}/api/station_register?page=1&size=200")
    station_exists = any(str(r.get("站点编号")) == STATION_KEY for r in stlist0["items"]) if stlist0 else False

    # ── 0b. 经旧代理登记 station_st8 站点（若库中尚无） ───────
    if not station_exists:
        station_values = {
            "站点编号": STATION_KEY,
            "站点名称": STATION_NAME,
            "所属海域": "舟山海域",
            "经纬坐标": "122.3E, 30.0N",
            "站点类型": "养殖区站",
            "建站日期": SHIFT_DATE,
            "登记人": DUTY,
            "备注说明": "station_st8 迁移演练站点：过渡版→静态版（脚本登记）",
        }
        body = {"values": station_values}
        rec.dump_json("requests/00-station-create.request.json", body)
        status, _, resp, raw = http_json("POST", f"{old}/api/station_register", body)
        rec.artifact("requests/00-station-create.response.json", raw)
        need("经旧地址(5173代理)登记 station_st8 成功", status == 200 and resp and resp.get("ok"),
             f"HTTP {status} {resp.get('message') if resp else raw[:120]}")
        station_id = (resp or {}).get("entry", {}).get("id") if resp else None
    else:
        station_id = next(r.get("id") for r in stlist0["items"] if str(r.get("站点编号")) == STATION_KEY)
        need("station_st8 站点已存在（复用）", True, f"id={station_id}")
    summary["station_id"] = station_id

    # ── 1. 过渡版签发凭据 / 送件号（上传前生成） ─────────────
    issue_body = {
        "station_key": STATION_KEY,
        "station_name": STATION_NAME,
        "duty_officer": DUTY,
        "shift_date": SHIFT_DATE,
        "issued_via": "transition-dev",
        "note": "station_st8 过渡版先发号：凭据可在旧页与静态版续用",
    }
    rec.dump_json("requests/01-credential-issue.request.json", issue_body)
    t_issue = time.time()
    status, _, issued, raw = http_json("POST", f"{old}/api/sampling/credentials", issue_body)
    rec.artifact("requests/01-credential-issue.response.json", raw)
    cred = (issued or {}).get("credential") or {}
    dno = cred.get("delivery_no", "")
    need("过渡版(5173)签发凭据 HTTP 201", status == 201 and bool(dno), f"HTTP {status}")
    need("送件号格式 SJ-ST8-20261203-XXXX（上传前生成）",
         bool(dno) and dno.startswith("SJ-ST8-20261203-") and len(dno) == len("SJ-ST8-20261203-9F3A"),
         dno)
    need("凭据绑定 station_st8 与站点名", cred.get("station_key") == STATION_KEY and cred.get("station_name") == STATION_NAME,
         f"station={cred.get('station_name')}")
    need("签发时尚无任何上传尝试", cred.get("attempts") == [], f"attempts={len(cred.get('attempts', []))}")
    summary["delivery_no"] = dno
    summary["issued_at"] = cred.get("created_at")

    # ── 2. 第一次采样上传：回包前中断 ────────────────────────
    first_values = quality_payload(FIRST_TEMP, f"第一次采样原录入（旧窗口），送件号 {dno}")
    first_body = {"source": "old-dev", "handler": DUTY, "values": first_values,
                  "_scenario": "first-upload-interrupted"}
    first_raw = json.dumps(first_body, ensure_ascii=False).encode("utf-8")
    rec.artifact("requests/02-first-upload.request.json", first_raw.decode("utf-8"))
    t0 = time.time()
    st_int, _, int_resp, int_raw = http_json(
        "POST", f"{old}/api/sampling/credentials/{dno}/submit",
        body=first_raw, headers={"X-Scenario-Fault": "interrupt-before-response"}, timeout=4)
    client_got_no_response = st_int is None and int_raw.startswith("__CLIENT_INTERRUPTED__")
    need("旧窗口首次上传后未收到确认（客户端超时/中断）", client_got_no_response, int_raw[:160])
    time.sleep(2.5)  # 等待服务端把中断尝试的审计事务提交（挂起 sleep 在提交之后）
    status, _, audit1, raw = http_json("GET", f"{new}/api/sampling/credentials/{dno}")
    rec.artifact("requests/03-first-attempt-audit.json", raw)
    c1 = (audit1 or {}).get("credential") or {}
    attempts = c1.get("attempts", [])
    a1 = attempts[0] if attempts else {}
    need("第一次采样原录入已归档（seq=1）", a1.get("seq") == 1 and a1.get("raw_payload"),
         f"outcome={a1.get('outcome')}")
    try:
        archived_first = json.loads(a1.get("raw_payload", "{}"))
        archived_temp = archived_first.get("values", {}).get("水温读数")
    except json.JSONDecodeError:
        archived_temp = None
    need("归档的第一次原录入读数为 7.6℃ 且与请求逐字一致",
         archived_temp == FIRST_TEMP and a1.get("raw_payload") == first_raw.decode("utf-8"),
         f"archived_temp={archived_temp}")
    need("第一次上传返回状态为空（回包前中断）",
         a1.get("outcome") == "interrupted_before_response" and a1.get("response_status") is None,
         f"outcome={a1.get('outcome')} status={a1.get('response_status')}")
    # 中断不得入账
    _, _, wq_mid, _ = http_json("GET", f"{new}/api/water_quality?page=1&size=200")
    posted_mid = [r for r in wq_mid["items"] if r.get("_delivery_no") == dno] if wq_mid else []
    need("中断的首次上传未产生水质记录（不重复计数）", len(posted_mid) == 0, f"posted={len(posted_mid)}")

    # ── 3. 切换静态发布 ─────────────────────────────────────
    switch_body = {"release": "static", "actor": "迁移值班（演练脚本）",
                   "note": "station_st8 由 Vite 开发代理过渡版切换到静态发布"}
    rec.dump_json("requests/04-deploy-switch-static.request.json", switch_body)
    st, _, sw, raw = http_json("POST", f"{new}/api/sampling/deploy/switch", switch_body)
    rec.artifact("requests/04-deploy-switch-static.response.json", raw)
    need("切换静态发布成功", st == 200 and sw and sw.get("ok") and sw.get("current_release") == "static",
         f"HTTP {st} release={(sw or {}).get('current_release')}")

    static_checks = {}
    st, html_root, _, root_text = http_json("GET", f"{new}/", timeout=10)
    asset = None
    if isinstance(root_text, str):
        import re
        m = re.search(r'assets/index-[^"\']+\.js', root_text)
        asset = m.group(0) if m else None
    static_checks["root_http"] = st
    static_checks["asset"] = asset
    need("静态根地址返回构建 index.html", st == 200 and 'id="app"' in root_text, f"HTTP {st} asset={asset}")
    if asset:
        ast, abytes = http_bytes("GET", f"{new}/{asset}")
        bundle_text = abytes.decode("utf-8", errors="replace")
        rec.artifact("requests/05-bundle.js.snippet.txt",
                     f"asset={asset} status={ast} bytes={len(abytes)}\n含采样凭据工作台文案: "
                     f"{'采样报送凭据' in bundle_text}\n含 station_st8 默认值: {'station_st8' in bundle_text}\n")
        need("构建资源 200 且包含凭据工作台", ast == 200 and "采样报送凭据" in bundle_text,
             f"HTTP {ast} bytes={len(abytes)}")
    for path, label in [("/station_register", "站点登记直接地址"),
                        ("/water_quality", "水质监测直接地址"),
                        (f"/sampling/{dno}", "凭据深链地址")]:
        st, _, _, txt = http_json("GET", f"{new}{path}", timeout=10)
        ok = st == 200 and 'id="app"' in (txt or "")
        static_checks[path] = {"http": st, "spa": 'id="app"' in (txt or "")}
        need(f"静态版 {label}可打开（SPA 回退）", ok, f"HTTP {st}")
    st, _, health_new, _ = http_json("GET", f"{new}/api/health")
    need("静态同源 /api/health 可用", st == 200 and bool(health_new and health_new.get("ok")), f"HTTP {st}")
    st, _, _, dev_deep = http_json(
        "GET", f"{old}/station_register", timeout=10, headers={"Accept": "text/html"})
    need("旧地址(5173)站点登记仍可打开（过渡版保留）", st == 200 and "/src/main.ts" in (dev_deep or ""), f"HTTP {st}")
    rec.dump_json("requests/05-static-spa-checks.json", static_checks)

    # ── 4. 接替者打开凭据并接办；原值班人冲突声明 ────────────
    st, _, open_resp, raw = http_json("GET", f"{new}/api/sampling/credentials/{dno}")
    rec.artifact("requests/06-successor-open-credential.json", raw)
    need("接替者在静态版打开凭据", st == 200 and (open_resp or {}).get("ok"), f"HTTP {st}")

    claim_s = {"handler": SUCCESSOR, "role": "successor"}
    rec.dump_json("requests/07a-claim-successor.request.json", claim_s)
    st, _, claim_s_resp, raw = http_json("POST", f"{new}/api/sampling/credentials/{dno}/claim", claim_s)
    rec.artifact("requests/07a-claim-successor.response.json", raw)
    cs_cred = (claim_s_resp or {}).get("credential") or {}
    need("接替者接办成功，成为当前办理人/待办归属",
         st == 200 and (claim_s_resp or {}).get("ok") and SUCCESSOR in (cs_cred.get("current_handler") or ""),
         f"HTTP {st} current={cs_cred.get('current_handler')}")

    claim_d = {"handler": DUTY, "role": "duty"}
    rec.dump_json("requests/07b-claim-duty-conflict.request.json", claim_d)
    st, _, claim_d_resp, raw = http_json("POST", f"{old}/api/sampling/credentials/{dno}/claim", claim_d)
    rec.artifact("requests/07b-claim-duty-conflict.response.json", raw)
    need("原值班人重复声明触发恢复权限冲突（409 且不覆盖归属）",
         st == 409 and (claim_d_resp or {}).get("code") == "RECOVERY_CONFLICT"
         and SUCCESSOR in ((claim_d_resp or {}).get("current_handler") or ""),
         f"HTTP {st} code={(claim_d_resp or {}).get('code')} current={(claim_d_resp or {}).get('current_handler')}")

    # ── 5. 未入账时交班确认 → 门禁 + 待办指向实际接手人 ──────
    gate_body = {"confirmer": HANDOFF_PERSON, "note": "换端补写进行中，尝试交班"}
    rec.dump_json("requests/08-handoff-gate.request.json", gate_body)
    st, _, gate_resp, raw = http_json("POST", f"{new}/api/sampling/credentials/{dno}/handoff-confirm", gate_body)
    rec.artifact("requests/08-handoff-gate-blocked.response.json", raw)
    todo = (gate_resp or {}).get("todo") or {}
    need("未入账时交班确认被硬门禁拦截",
         st == 409 and (gate_resp or {}).get("ok") is False
         and (gate_resp or {}).get("code") == "COLLECTION_NOT_POSTED",
         f"HTTP {st} code={(gate_resp or {}).get('code')}")
    need("交班待办指向实际接手人（林接），而非原值班人",
         SUCCESSOR in (todo.get("todo_owner") or ""), f"todo_owner={todo.get('todo_owner')} status={todo.get('collection_status')}")
    need("门禁提示明确不能把上报成功当采完", "尚未入账" in ((gate_resp or {}).get("message") or ""),
         (gate_resp or {}).get("message", "")[:120])

    # ── 6a. 旧页 7.6 实际提交（重试） ───────────────────────
    old_body = {"source": "old-dev", "handler": DUTY,
                "values": quality_payload(OLD_TEMP, f"旧页重试提交 {OLD_TEMP}（过渡代理 5173），送件号 {dno}")}
    rec.dump_json("requests/09-old-submit-76.request.json", old_body)
    st, _, old_resp, raw = http_json("POST", f"{old}/api/sampling/credentials/{dno}/submit", old_body, timeout=30)
    rec.artifact("requests/09-old-submit-76.response.json", raw)
    old_entry = (old_resp or {}).get("entry") or {}
    nid = old_entry.get("id")
    need("旧页 7.6 提交实际成功并首次入账",
         st == 200 and (old_resp or {}).get("ok") and (old_resp or {}).get("outcome") == "accepted"
         and (old_resp or {}).get("deduplicated") is False and nid is not None,
         f"HTTP {st} outcome={(old_resp or {}).get('outcome')} entry_id={nid}")
    need("旧页 7.6 成为实际采用读数", (old_resp or {}).get("adopted_reading") == OLD_TEMP and old_entry.get("水温读数") == OLD_TEMP,
         f"adopted={(old_resp or {}).get('adopted_reading')}")
    summary["winning_end"] = "old-page-5173(transition-proxy)"
    summary["adopted_reading"] = OLD_TEMP
    summary["quality_entry_id"] = nid

    # ── 6b. 新页 7.8 接手填写并实际提交 ─────────────────────
    new_body = {"source": "static", "handler": SUCCESSOR,
                "values": quality_payload(NEW_TEMP, f"新页接办补填 {NEW_TEMP}（静态版 8000），送件号 {dno}")}
    rec.dump_json("requests/10-new-submit-78.request.json", new_body)
    st, _, new_resp, raw = http_json("POST", f"{new}/api/sampling/credentials/{dno}/submit", new_body, timeout=30)
    rec.artifact("requests/10-new-submit-78-dedup.response.json", raw)
    new_entry = (new_resp or {}).get("entry") or {}
    need("新页 7.8 提交被受理但按送件号幂等去重",
         st == 200 and (new_resp or {}).get("ok") and (new_resp or {}).get("deduplicated") is True
         and (new_resp or {}).get("outcome") == "deduplicated",
         f"HTTP {st} outcome={(new_resp or {}).get('outcome')}")
    need("去重后仍指向同一条水质记录且采用 7.6（7.8 未采纳）",
         new_entry.get("id") == nid and (new_resp or {}).get("adopted_reading") == OLD_TEMP
         and (new_resp or {}).get("proposed_reading") == NEW_TEMP,
         f"entry={new_entry.get('id')} adopted={(new_resp or {}).get('adopted_reading')} proposed={(new_resp or {}).get('proposed_reading')}")

    # ── 7. 计数：登记关联 + 站点水质统计总共只增加一条 ────────
    _, _, wq_after_new, _ = http_json("GET", f"{new}/api/water_quality?page=1&size=200")
    _, _, wq_after_old, _ = http_json("GET", f"{old}/api/water_quality?page=1&size=200")
    d_rows_new = [r for r in wq_after_new["items"] if r.get("_delivery_no") == dno]
    d_rows_old = [r for r in wq_after_old["items"] if r.get("_delivery_no") == dno]
    need("送件号对应水质记录两边列表都恰好 1 条",
         len(d_rows_new) == 1 and len(d_rows_old) == 1 and d_rows_new[0]["id"] == nid,
         f"new={len(d_rows_new)} old={len(d_rows_old)} id={nid}")
    need("水质表总数相对基线仅 +1（旧重试+新接办未重复入账）",
         int(wq_after_new["total"]) == water_before + 1 == int(wq_after_old["total"]),
         f"before={water_before} after_new={wq_after_new['total']} after_old={wq_after_old['total']}")
    only_temp = d_rows_new[0].get("水温读数") if d_rows_new else None
    need("唯一记录读数为 7.6，不存在 7.8 入账行",
         only_temp == OLD_TEMP
         and not any("7.8" in str(r.get("水温读数", "")) for r in wq_after_new["items"]),
         f"row_temp={only_temp}")
    _, _, stlist_after, _ = http_json("GET", f"{new}/api/station_register?page=1&size=200")
    st8 = next((r for r in stlist_after["items"] if str(r.get("站点编号")) == STATION_KEY), None)
    need("站点登记中 station_st8 的关联水质数 = 1（统计联动）",
         st8 is not None and st8.get("_link_quality") == 1, f"_link_quality={None if st8 is None else st8.get('_link_quality')}")
    _, _, smap, _ = http_json("GET", f"{new}/api/analysis/station-map")
    sm8 = next((s for s in (smap or {}).get("stations", []) if s.get("station_code") == STATION_KEY), None)
    need("站点地图/统计 station_st8.water_quality = 1", sm8 is not None and sm8.get("water_quality") == 1,
         f"map={None if sm8 is None else sm8.get('water_quality')}")
    summary["water_total_before"] = water_before
    summary["water_total_after"] = int(wq_after_new["total"])

    # ── 8. 从站点登记口径实际提交交班确认 ────────────────────
    handoff_body = {"confirmer": HANDOFF_PERSON, "note": "station_st8 2026-12-03 当班采集完成，凭凭据交班"}
    rec.dump_json("requests/11-handoff-confirm.request.json", handoff_body)
    st, _, h_resp, raw = http_json("POST", f"{new}/api/sampling/credentials/{dno}/handoff-confirm", handoff_body)
    rec.artifact("requests/12-handoff-confirmed.response.json", raw)
    h = (h_resp or {}).get("handoff") or {}
    need("交班确认成功（HTTP 200 ok）", st == 200 and (h_resp or {}).get("ok") is True and h.get("closed") is True,
         f"HTTP {st} msg={(h_resp or {}).get('message','')[:100]}")
    need("当班采集被结掉（collection_status=已交班）", h.get("collection_status") == "已交班", h.get("collection_status"))
    need("交班结果返回当前办理人（实际入账提交人：原值班人沈值）",
         DUTY in (h.get("current_handler") or ""), f"current_handler={h.get('current_handler')}")
    need("交班结果返回实际采用读数 7.6℃ 与记录号",
         h.get("adopted_reading") == OLD_TEMP and h.get("quality_entry_id") == nid,
         f"reading={h.get('adopted_reading')} qid={h.get('quality_entry_id')}")
    # 幂等重复确认
    st2, _, h2, _ = http_json("POST", f"{new}/api/sampling/credentials/{dno}/handoff-confirm", handoff_body)
    need("重复交班确认幂等（already_confirmed）", st2 == 200 and (h2 or {}).get("already_confirmed") is True, f"HTTP {st2}")

    # ── 9. 回切 + 两边审计与 CSV ────────────────────────────
    rb = {"release": "transition", "actor": "迁移值班（演练脚本）",
          "note": "发布回切：恢复 5173 过渡代理为旧入口，静态产物保留备查"}
    rec.dump_json("requests/13-rollback.request.json", rb)
    st, _, rb_resp, raw = http_json("POST", f"{new}/api/sampling/deploy/switch", rb)
    rec.artifact("requests/13-rollback.response.json", raw)
    need("回切过渡版成功", st == 200 and (rb_resp or {}).get("current_release") == "transition", f"HTTP {st}")
    _, _, ds, _ = http_json("GET", f"{new}/api/sampling/deploy/status")
    releases_seen = [e["release"] for e in (ds or {}).get("events", [])][::-1]
    need("发布切换留痕包含 transition→static→transition",
         releases_seen[:3] == ["transition", "static", "transition"], f"events={releases_seen[:5]}")

    # 回切后从两边查同一送件号
    st_o, _, cred_old, raw_old = http_json("GET", f"{old}/api/sampling/credentials/{dno}")
    st_n, _, cred_new, raw_new = http_json("GET", f"{new}/api/sampling/credentials/{dno}")
    rec.artifact("requests/14-credential-after-rollback.from-old-5173.json", raw_old)
    rec.artifact("requests/15-credential-after-rollback.from-new-8000.json", raw_new)
    co = (cred_old or {}).get("credential") or {}
    cn = (cred_new or {}).get("credential") or {}
    need("回切后两边都能查到该送件号且状态一致（已交班）",
         st_o == 200 and st_n == 200 and co.get("status") == "已交班" and cn.get("status") == "已交班"
         and co.get("quality_entry_id") == cn.get("quality_entry_id") == nid,
         f"old={co.get('status')} new={cn.get('status')} qid={co.get('quality_entry_id')}")
    seq_outcomes_o = [(a["seq"], a["outcome"], a["response_status"]) for a in co.get("attempts", [])]
    seq_outcomes_n = [(a["seq"], a["outcome"], a["response_status"]) for a in cn.get("attempts", [])]
    need("审计尝试序列 = 中断(无状态) → 旧端7.6入账(200) → 新端7.8去重(200)",
         seq_outcomes_o == [(1, "interrupted_before_response", None), (2, "accepted", 200), (3, "deduplicated", 200)]
         and seq_outcomes_o == seq_outcomes_n,
         f"old={seq_outcomes_o} new={seq_outcomes_n}")
    event_kinds = [e["kind"] for e in co.get("events", [])]
    for kind in ["issued", "upload_interrupted", "claimed", "recovery_conflict",
                 "handoff_blocked", "record_posted", "duplicate_submission", "handoff_confirmed"]:
        need(f"审计事件包含 {kind}", kind in event_kinds, f"events={event_kinds}")

    # 两边下载 CSV
    csv_results = {}
    for mod, header in [("water_quality", WATER_HEADER), ("station_register", STATION_HEADER)]:
        for side, base in [("old-5173", old), ("static-8000", new)]:
            stc, data = http_bytes("GET", f"{base}/api/{mod}/export")
            fname = f"csv/{mod}.{side}.csv"
            rec.artifact(fname, data)
            text = data.decode("utf-8-sig")
            lines = [ln for ln in text.split("\n") if ln != ""]
            header_ok = lines[0] == ",".join(header) if lines else False
            dno_hits = sum(1 for ln in lines if dno in ln)
            csv_results[f"{mod}.{side}"] = {"http": stc, "bytes": len(data), "header_ok": header_ok,
                                           "data_rows": max(0, len(lines) - 1), "delivery_hits": dno_hits,
                                           "sha256": hashlib.sha256(data).hexdigest()}
            need(f"CSV[{mod}@{side}] HTTP200 且既有标题不变", stc == 200 and header_ok,
                 f"header={lines[0] if lines else '<empty>'}")
            if mod == "water_quality":
                need(f"CSV[water@{side}] 送件号恰好出现 1 行且采用 7.6（无 7.8 入账）",
                     dno_hits == 1 and any(dno in ln and OLD_TEMP in ln for ln in lines)
                     and not any(dno in ln and NEW_TEMP in ln for ln in lines),
                     f"hits={dno_hits}")
        b_old = (rec.csv_dir / f"{mod}.old-5173.csv").read_bytes()
        b_new = (rec.csv_dir / f"{mod}.static-8000.csv").read_bytes()
        need(f"CSV[{mod}] 旧侧与静态侧下载内容字节一致", b_old == b_new,
             f"sha={hashlib.sha256(b_old).hexdigest()[:12]}")
    rec.dump_json("requests/16-csv-checks.json", csv_results)
    summary["csv"] = csv_results

    # 旧页凭据深链（dev，HTML 导航请求才会触发 Vite SPA 回退）
    st, _, _, dev_cred = http_json(
        "GET", f"{old}/sampling/{dno}", timeout=10, headers={"Accept": "text/html"})
    need("回切后旧页凭据地址仍可打开", st == 200 and 'id="app"' in (dev_cred or ""), f"HTTP {st}")

    # ── 汇总与报告 ──────────────────────────────────────────
    summary["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    summary["total_checks"] = len(rec.checks)
    summary["passed_checks"] = sum(1 for c in rec.checks if c["ok"])
    summary["failed_checks"] = failures
    summary["checks"] = rec.checks
    rec.dump_json("drill-summary.json", summary)
    write_report(rec, summary, csv_results)

    print("\n" + "=" * 72)
    print(f"演练完成：{summary['passed_checks']}/{summary['total_checks']} 检查通过，失败 {failures}")
    print(f"送件号 {dno}；入账记录 #{nid}；采用读数 {OLD_TEMP}（旧页 5173 端完成原办理）")
    print(f"证据目录：{rec.out}")
    print("=" * 72)
    return 1 if failures else 0


def write_report(rec: Recorder, s: dict, csv_results: dict) -> None:
    lines: list[str] = []
    lines.append("# station_st8 水质工作台迁移演练报告\n")
    lines.append(f"- 演练时间：{s['started_at']} → {s['finished_at']}")
    lines.append(f"- 旧入口（过渡版 · Vite 开发代理）：`{s['old_entry']}`")
    lines.append(f"- 新入口（静态发布 · FastAPI 同源托管 dist）：`{s['static_entry']}`")
    lines.append(f"- 送件号：`{s.get('delivery_no')}`（上传前由过渡版签发）")
    lines.append(f"- 检查结果：**{s['passed_checks']}/{s['total_checks']} 通过**\n")

    lines.append("## 核心结论（任务指定实验）\n")
    lines.append("1. **哪一端完成原办理**：旧页（5173 过渡代理）用 `7.6℃` 的重试提交在切换后首次成功入账，"
                 "完成了该送件号对应的原办理（水质记录 #%s）。" % s.get("quality_entry_id"))
    lines.append("2. **采用哪个值**：采用旧页的 **7.6℃**；静态新页接替者填写的 `7.8℃` 提交被送件号幂等裁决为 "
                 "`deduplicated`，指向同一条记录，**未采纳、未新增**。")
    lines.append("3. **只增加一条**：第一次中断上传未入账；旧页 7.6 入账 1 条；新页 7.8 去重。"
                 f"水质总数 {s.get('water_total_before')} → {s.get('water_total_after')}（仅 +1），"
                 "station_st8 在站点登记关联数与站点地图统计中均为 1。")
    lines.append("4. **交班门禁**：未入账时交班确认返回 409 `COLLECTION_NOT_POSTED`，"
                 "待办指向当时实际接手人「林接（接替人）」；入账后由「沈值（交班人）」提交确认，"
                 "班次结为 `已交班`，返回当前办理人「沈值（原值班人）」与实际读数 `7.6℃`。")
    lines.append("5. **回切与 CSV**：发布形态留痕 transition→static→transition；回切后两边查询同一送件号审计一致；"
                 "两边下载的 water_quality / station_register CSV 标题与既有完全一致、字节相同，"
                 "送件号在水质 CSV 中仅命中唯一一行（7.6℃）。\n")

    lines.append("## 时序与证据\n")
    lines.append("| # | 阶段 | 关键结果 | 证据 |")
    lines.append("| --- | --- | --- | --- |")
    rows = [
        ("0", "经旧代理登记 station_st8", f"station_id={s.get('station_id')}", "requests/00-*"),
        ("1", "过渡版签发送件号（上传前）", s.get("delivery_no", ""), "requests/01-*"),
        ("2", "首次采样上传回包前中断", "seq1 interrupted，response_status=null，原录入 7.6℃ 已归档", "requests/02-*,03-*"),
        ("3", "切换静态发布 + 深链/同源校验", "8000 托管 dist，/station_register、/water_quality、/sampling/* 均 200", "requests/04-*,05-*"),
        ("4", "接替者接办 vs 原值班人冲突", "林接接办成功；沈值声明 → 409 RECOVERY_CONFLICT", "requests/06-*,07-*"),
        ("5", "未入账交班门禁", "409 拦截，todo_owner=林接（接替人）", "requests/08-*"),
        ("6a", "旧页 7.6 实际提交", "accepted → 水质 #%s，采用 7.6℃" % s.get("quality_entry_id"), "requests/09-*"),
        ("6b", "新页 7.8 实际提交", "deduplicated → 同一记录，7.8 未采纳", "requests/10-*"),
        ("7", "计数核验", f"水质 +1；station_st8 _link_quality=1；station-map.water_quality=1", "drill-summary.json"),
        ("8", "站点登记交班确认", "已交班；当前办理人=沈值；实际读数=7.6℃", "requests/11-*,12-*"),
        ("9", "回切 + 两边审计/CSV", "审计序列一致；CSV 标题不变、字节一致", "requests/13-16*, csv/"),
    ]
    for r in rows:
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in r) + " |")
    lines.append("")

    lines.append("## CSV 核查\n")
    lines.append("```text")
    for key, v in csv_results.items():
        lines.append(f"{key}: HTTP {v['http']} bytes={v['bytes']} header_ok={v['header_ok']} "
                     f"rows={v['data_rows']} delivery_hits={v['delivery_hits']} sha256={v['sha256'][:16]}")
    lines.append("```\n")
    lines.append("水质 CSV 标题（未改动）：`" + ",".join(WATER_HEADER) + "`")
    lines.append("站点 CSV 标题（未改动）：`" + ",".join(STATION_HEADER) + "`\n")

    lines.append("## 全部检查项\n")
    lines.append("| 结果 | 检查 | 细节 |")
    lines.append("| --- | --- | --- |")
    for c in s["checks"]:
        detail = str(c.get("detail", "")).replace("|", "/").replace("\n", " ")[:180]
        lines.append(f"| {'✅' if c['ok'] else '❌'} | {c['name']} | {detail} |")
    lines.append("")
    lines.append("## 复现方式\n")
    lines.append("```bash")
    lines.append("# 后端（含静态托管，先 npm run build 生成 frontend/dist）")
    lines.append("cd /workspace/backend && ./run.sh")
    lines.append("# 过渡版旧入口（另一个终端）")
    lines.append("cd /workspace/frontend && npm run dev   # 127.0.0.1:5173，/api 代理 8000")
    lines.append("# 演练（本脚本）")
    lines.append("/workspace/backend/.venv/bin/python /workspace/scripts/run_drill.py")
    lines.append("```\n")
    lines.append("> 说明：容器内无可用无头浏览器，本演练通过真实 HTTP 打真实的 Vite 代理(5173)与"
                 " FastAPI 同源静态服务(8000)完成全部「实际提交」；前端已通过 `vue-tsc` 严格类型检查与"
                 " `vite build`，产物中包含凭据工作台全部文案与默认 station_st8 入口。")
    rec.artifact("DRILL-REPORT.md", "\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
