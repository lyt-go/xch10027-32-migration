#!/usr/bin/env python3
"""服务层隔离核查：用临时 SQLite 验证送件号幂等裁决与交班门禁，不触碰演练主库。

覆盖：
- 顺序反向时（先 7.8 后 7.6）先入账者胜，仍只增加一条；
- 未入账交班被拦截且待办指向接办人；入账后交班成功并返回办理人/读数；
- 回包前中断只归档尝试、不入账。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

TMP_DB = Path(tempfile.mkdtemp(prefix="sampling-order-", dir="/workspace/scenario-evidence")) / "order.sqlite3"
os.environ["WORKBENCH_DB"] = str(TMP_DB)

sys.path.insert(0, "/workspace/backend")

from app.services import sampling as sampling_mod  # noqa: E402
from app.services.sampling import sampling_service  # noqa: E402

sampling_mod.INTERRUPT_STALL_SECONDS = 0  # 隔离测试不等待挂起

failures = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name} :: {detail}")
    if not cond:
        failures.append(name)


def payload(temp: str, handler: str) -> str:
    import json
    return json.dumps({
        "source": "direct", "handler": handler,
        "values": {"监测站点": "顺序测试站ST9", "水温读数": temp, "盐度读数": "30.0psu",
                   "监测时间": "2026-12-03", "备注说明": f"order test {temp}"},
    }, ensure_ascii=False)


# ── A. 反向顺序：7.8 先入账，7.6 去重 ─────────────────────
cred = sampling_service.issue_credential({
    "station_key": "station_st9", "station_name": "顺序测试站ST9",
    "duty_officer": "原值班人甲", "shift_date": "2026-12-03", "issued_via": "static"})
d1 = cred["delivery_no"]
check("A 凭据签发", d1.startswith("SJ-ST9-20261203-"), d1)

r1 = sampling_service.submit_report(d1, payload("7.8℃", "接替人乙"), source="static", handler="接替人乙")
b1 = r1["body"]
check("A 先提交 7.8 accepted", b1.get("ok") and b1.get("outcome") == "accepted", b1.get("message"))
nid = b1["entry"]["id"]

r2 = sampling_service.submit_report(d1, payload("7.6℃", "原值班人甲"), source="old-dev", handler="原值班人甲")
b2 = r2["body"]
check("A 后提交 7.6 deduplicated", b2.get("deduplicated") is True and b2.get("outcome") == "deduplicated",
      b2.get("message"))
check("A 采用值仍是先入账的 7.8", b2.get("adopted_reading") == "7.8℃" and b2["entry"]["id"] == nid,
      f"adopted={b2.get('adopted_reading')}")

c1 = sampling_service.get_credential(d1)
water = [r for r in __import__("app.store", fromlist=["store"]).store.rows("water_quality")
         if r.get("_delivery_no") == d1]
check("A 送件号下仅一条水质记录", len(water) == 1 and water[0]["水温读数"] == "7.8℃",
      f"count={len(water)} temp={[w.get('水温读数') for w in water]}")
check("A 尝试序列 3 条（含... 此处为 2 次提交）", len(c1["attempts"]) == 2, f"attempts={len(c1['attempts'])}")

# ── B. 门禁与交班 ────────────────────────────────────────
cred2 = sampling_service.issue_credential({
    "station_key": "station_st10", "station_name": "门禁测试站ST10",
    "duty_officer": "值班人丙", "shift_date": "2026-12-03"})
d2 = cred2["delivery_no"]
cl = sampling_service.claim(d2, "接手人丁", "successor")
check("B 接办成功", cl.get("ok") and cl["current_handler"] == "接手人丁", cl.get("message"))

g = sampling_service.confirm_handoff(d2, "交班人丙")
check("B 未入账交班被拒", g.get("ok") is False and g.get("code") == "COLLECTION_NOT_POSTED", g.get("message"))
check("B 待办指向接手人丁", (g.get("todo") or {}).get("todo_owner") == "接手人丁", g.get("todo"))

ri = sampling_service.submit_report(d2, payload("7.1℃", "接手人丁"), source="static", handler="接手人丁")
check("B 入账成功", ri["body"].get("outcome") == "accepted", ri["body"].get("message"))

h = sampling_service.confirm_handoff(d2, "交班人丙", "完成")
check("B 入账后交班成功", h.get("ok") and h["handoff"]["collection_status"] == "已交班", h.get("message"))
check("B 交班返回办理人=接手人丁、读数=7.1℃",
      h["handoff"]["current_handler"] == "接手人丁" and h["handoff"]["adopted_reading"] == "7.1℃",
      f"{h['handoff']['current_handler']} / {h['handoff']['adopted_reading']}")
h2 = sampling_service.confirm_handoff(d2, "交班人丙")
check("B 重复交班幂等", h2.get("already_confirmed") is True, "")

# ── C. 中断只归档不入账 ──────────────────────────────────
cred3 = sampling_service.issue_credential({
    "station_key": "station_st11", "station_name": "中断测试站ST11",
    "duty_officer": "值班人戊", "shift_date": "2026-12-03"})
d3 = cred3["delivery_no"]
ri3 = sampling_service.submit_report(d3, payload("7.9℃", "值班人戊"), source="old-dev",
                                     handler="值班人戊", fault="interrupt-before-response")
check("C 中断路径返回标记", ri3["body"].get("outcome") == "interrupted_before_response", "")
c3 = sampling_service.get_credential(d3)
a0 = c3["attempts"][0]
check("C 中断尝试归档且无返回状态",
      a0["outcome"] == "interrupted_before_response" and a0["response_status"] is None
      and json.loads(a0["raw_payload"])["values"]["水温读数"] == "7.9℃", "")
water3 = [r for r in __import__("app.store", fromlist=["store"]).store.rows("water_quality")
          if r.get("_delivery_no") == d3]
check("C 中断未产生水质记录", len(water3) == 0, f"count={len(water3)}")

print("\n临时库：", TMP_DB)
print("RESULT:", "ALL PASS" if not failures else f"FAILURES={failures}")
sys.exit(1 if failures else 0)
