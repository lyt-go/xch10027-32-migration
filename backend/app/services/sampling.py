"""采样报送凭据（送件号）领域服务。

迁移背景：水质工作台从 Vite 开发代理迁移到静态部署，切换期间旧页（5173 开发代理，
过渡版）与静态版（同源 /api）会凭同一张「采样报送凭据」重复上报同一份水样。

本服务保证：

1. 送件号（delivery_no）在签发凭据时、任何上传之前生成并持久化；
2. 每次提交都原样归档「第一次采样的原录入」与返回状态（含回包前中断）；
3. 同一送件号在一个 SQLite 事务内完成「尝试登记 + 水质记录入账 + 凭据关联」，
   旧页重试（7.6）与新页接办（7.8）无论提交多少次、来自哪一端，只增加一条水质记录，
   先入账的读数成为实际采用值，其余提交返回 deduplicated；
4. 站点登记的交班确认以「凭据内水质记录已入账」为硬门禁；未入账时交班待办指向
   当前实际接手人，一次上报成功提示不等于采完；
5. 发布形态切换（transition -> static -> transition 回切）留痕，便于发布不完整或
   回切后按送件号核查原录入、返回状态与两边 CSV。
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.water_quality import WaterQualityService
from app.store import store

CST = timezone(timedelta(hours=8))

# 演练用：模拟「首次上传回包前中断」时，服务端在归档原录入后挂起的秒数。
# 客户端通常在数秒后超时离开，服务端线程稍后返回（连接已断开）。
INTERRUPT_STALL_SECONDS = 15

RELEASES = ("transition", "static")
CREDENTIAL_STATUSES = ("已签发", "补接中", "已入账", "已交班")
COLLECTION_STATUSES = ("采集中", "采集已入账", "已交班")


def now_text() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S%z")


def today_text() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d")


def _dumps(value: Any, **kwargs: Any) -> str:
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("sort_keys", False)
    return json.dumps(value, **kwargs)


class SamplingService:
    """采样凭据、提交尝试、班次交班与发布切换的持久化编排。"""

    def __init__(self) -> None:
        self.path = store.path
        self._init_tables()

    # ── 存储基础设施 ──────────────────────────────────────────

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def _init_tables(self) -> None:
        with closing(self._connect()) as db, db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS sampling_credentials (
                    delivery_no       TEXT PRIMARY KEY,
                    station_key       TEXT NOT NULL,
                    station_code      TEXT NOT NULL DEFAULT '',
                    station_name      TEXT NOT NULL DEFAULT '',
                    duty_officer      TEXT NOT NULL DEFAULT '',
                    successor         TEXT NOT NULL DEFAULT '',
                    current_handler   TEXT NOT NULL DEFAULT '',
                    status            TEXT NOT NULL DEFAULT '已签发',
                    issued_via        TEXT NOT NULL DEFAULT 'transition-dev',
                    shift_id          TEXT NOT NULL DEFAULT '',
                    shift_date        TEXT NOT NULL DEFAULT '',
                    template_json     TEXT NOT NULL DEFAULT '{}',
                    quality_entry_id  INTEGER,
                    adopted_reading   TEXT NOT NULL DEFAULT '',
                    claimed_at        TEXT,
                    created_at        TEXT NOT NULL,
                    updated_at        TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sampling_attempts (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    delivery_no     TEXT NOT NULL,
                    seq             INTEGER NOT NULL,
                    source          TEXT NOT NULL DEFAULT 'direct',
                    handler         TEXT NOT NULL DEFAULT '',
                    raw_payload     TEXT NOT NULL DEFAULT '',
                    outcome         TEXT NOT NULL DEFAULT 'received',
                    response_status INTEGER,
                    response_body   TEXT NOT NULL DEFAULT '',
                    quality_entry_id INTEGER,
                    note            TEXT NOT NULL DEFAULT '',
                    created_at      TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sampling_events (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    delivery_no  TEXT NOT NULL DEFAULT '',
                    station_key  TEXT NOT NULL DEFAULT '',
                    kind         TEXT NOT NULL,
                    actor        TEXT NOT NULL DEFAULT '',
                    role         TEXT NOT NULL DEFAULT '',
                    detail_json  TEXT NOT NULL DEFAULT '{}',
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sampling_shifts (
                    shift_id           TEXT PRIMARY KEY,
                    station_key        TEXT NOT NULL,
                    station_name       TEXT NOT NULL DEFAULT '',
                    shift_date         TEXT NOT NULL DEFAULT '',
                    duty_officer       TEXT NOT NULL DEFAULT '',
                    current_handler    TEXT NOT NULL DEFAULT '',
                    todo_owner         TEXT NOT NULL DEFAULT '',
                    collection_status  TEXT NOT NULL DEFAULT '采集中',
                    delivery_no        TEXT NOT NULL DEFAULT '',
                    quality_entry_id   INTEGER,
                    adopted_reading    TEXT NOT NULL DEFAULT '',
                    confirmed_by       TEXT NOT NULL DEFAULT '',
                    confirmed_at       TEXT,
                    created_at         TEXT NOT NULL,
                    updated_at         TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS deploy_events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    release     TEXT NOT NULL,
                    actor       TEXT NOT NULL DEFAULT '',
                    note        TEXT NOT NULL DEFAULT '',
                    created_at  TEXT NOT NULL
                );
                """
            )
            db.execute(
                "INSERT OR IGNORE INTO deploy_events (release, actor, note, created_at) "
                "VALUES (?, ?, ?, ?)",
                ("transition", "system", "迁移开始：工作台仍由 Vite 开发代理提供过渡版", now_text()),
            )

    # ── 发布形态（过渡版 / 静态版 / 回切） ───────────────────

    def deploy_status(self) -> dict[str, Any]:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM deploy_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
            events = [
                dict(r)
                for r in db.execute(
                    "SELECT id, release, actor, note, created_at FROM deploy_events ORDER BY id DESC LIMIT 20"
                ).fetchall()
            ]
            cred_count = db.execute("SELECT COUNT(*) c FROM sampling_credentials").fetchone()["c"]
            st8 = db.execute(
                "SELECT delivery_no, status, current_handler, adopted_reading, "
                "quality_entry_id FROM sampling_credentials WHERE station_key=? "
                "ORDER BY created_at DESC LIMIT 1",
                ("station_st8",),
            ).fetchone()
        return {
            "ok": True,
            "current_release": row["release"] if row else "transition",
            "releases": list(RELEASES),
            "static_served_same_origin": True,
            "events": events,
            "credential_count": cred_count,
            "station_st8_credential": dict(st8) if st8 else None,
            "server_time": now_text(),
        }

    def switch_release(self, release: str, actor: str = "", note: str = "") -> dict[str, Any]:
        if release not in RELEASES:
            return {"ok": False, "message": f"未知发布形态：{release}（可选 {','.join(RELEASES)}）"}
        ts = now_text()
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO deploy_events (release, actor, note, created_at) VALUES (?,?,?,?)",
                (release, actor or "迁移值班", note, ts),
            )
        return {"ok": True, "current_release": release, "message": f"发布形态已切换为 {release}",
                "switched_at": ts, "deploy": self.deploy_status()}

    # ── 凭据签发 ─────────────────────────────────────────────

    def _resolve_station(self, station_key: str, station_name: str) -> dict[str, str]:
        """按站点编号（station_key，如 station_st8）或站点名称解析既有站点登记行。"""
        for row in store.rows("station_register"):
            code = str(row.get("站点编号", ""))
            if code == station_key or str(row.get("id")) == station_key:
                return {"station_key": station_key, "station_code": code,
                        "station_name": str(row.get("站点名称", station_name))}
        if station_name:
            for row in store.rows("station_register"):
                if str(row.get("站点名称", "")) == station_name:
                    return {"station_key": station_key,
                            "station_code": str(row.get("站点编号", "")),
                            "station_name": station_name}
        return {"station_key": station_key, "station_code": station_key,
                "station_name": station_name or station_key}

    def _generate_delivery_no(self, station_key: str, shift_date: str) -> str:
        suffix_key = station_key.replace("station_", "").replace("-", "_").upper() or "ST"
        date_part = shift_date.replace("-", "")
        for _ in range(8):
            candidate = f"SJ-{suffix_key}-{date_part}-{secrets.token_hex(2).upper()}"
            with closing(self._connect()) as db:
                exists = db.execute(
                    "SELECT 1 FROM sampling_credentials WHERE delivery_no=?", (candidate,)
                ).fetchone()
            if not exists:
                return candidate
        raise RuntimeError("送件号生成冲突，请重试")

    def issue_credential(self, data: dict[str, Any]) -> dict[str, Any]:
        station_key = str(data.get("station_key") or "").strip()
        if not station_key:
            raise ValueError("缺少 station_key（例如 station_st8）")
        duty_officer = str(data.get("duty_officer") or data.get("operator") or "").strip()
        shift_date = str(data.get("shift_date") or today_text()).strip()[:10]
        issued_via = str(data.get("issued_via") or "transition-dev").strip()
        template = data.get("template") if isinstance(data.get("template"), dict) else {}
        station_hint = str(data.get("station_name") or "").strip()
        station = self._resolve_station(station_key, station_hint)
        delivery_no = self._generate_delivery_no(station_key, shift_date)
        shift_id = f"SHIFT-{station_key}-{shift_date}"
        ts = now_text()

        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO sampling_credentials ("
                "delivery_no, station_key, station_code, station_name, duty_officer, "
                "successor, current_handler, status, issued_via, shift_id, shift_date, "
                "template_json, quality_entry_id, adopted_reading, claimed_at, created_at, updated_at"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (delivery_no, station_key, station["station_code"], station["station_name"],
                 duty_officer, "", duty_officer, "已签发", issued_via, shift_id, shift_date,
                 _dumps(template), None, "", None, ts, ts),
            )
            db.execute(
                "INSERT INTO sampling_shifts ("
                "shift_id, station_key, station_name, shift_date, duty_officer, "
                "current_handler, todo_owner, collection_status, delivery_no, "
                "quality_entry_id, adopted_reading, confirmed_by, confirmed_at, created_at, updated_at"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (shift_id, station_key, station["station_name"], shift_date, duty_officer,
                 duty_officer, duty_officer or "未指定值班人", "采集中", delivery_no,
                 None, "", "", None, ts, ts),
            )
            db.execute(
                "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (delivery_no, station_key, "issued", duty_officer, "duty_officer",
                 _dumps({"issued_via": issued_via, "shift_id": shift_id,
                         "note": data.get("note", "")}), ts),
            )
        return self.get_credential(delivery_no)  # type: ignore[return-value]

    def list_credentials(self, station_key: str | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT delivery_no, station_key, station_code, station_name, duty_officer, "
               "successor, current_handler, status, issued_via, shift_date, "
               "quality_entry_id, adopted_reading, created_at, updated_at "
               "FROM sampling_credentials")
        args: tuple[Any, ...] = ()
        if station_key:
            sql += " WHERE station_key=?"
            args = (station_key,)
        sql += " ORDER BY created_at DESC"
        with closing(self._connect()) as db:
            return [dict(r) for r in db.execute(sql, args).fetchall()]

    # ── 凭据读取与审计 ────────────────────────────────────────

    def get_credential(self, delivery_no: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            cred = db.execute(
                "SELECT * FROM sampling_credentials WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            if cred is None:
                return None
            credential = dict(cred)
            credential["template"] = json.loads(credential.pop("template_json") or "{}")
            attempts = [
                dict(r)
                for r in db.execute(
                    "SELECT id, delivery_no, seq, source, handler, raw_payload, outcome, "
                    "response_status, response_body, quality_entry_id, note, created_at "
                    "FROM sampling_attempts WHERE delivery_no=? ORDER BY seq, id",
                    (delivery_no,),
                ).fetchall()
            ]
            events = [
                dict(r)
                for r in db.execute(
                    "SELECT id, delivery_no, station_key, kind, actor, role, detail_json, created_at "
                    "FROM sampling_events WHERE delivery_no=? ORDER BY id",
                    (delivery_no,),
                ).fetchall()
            ]
            for event in events:
                event["detail"] = json.loads(event.pop("detail_json") or "{}")
            shift = db.execute(
                "SELECT * FROM sampling_shifts WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
        credential["attempts"] = attempts
        credential["events"] = events
        credential["shift"] = dict(shift) if shift else None
        return credential

    # ── 恢复权限接办 / 冲突 ──────────────────────────────────

    def claim(self, delivery_no: str, handler: str, role: str = "successor") -> dict[str, Any]:
        handler = (handler or "").strip()
        if not handler:
            return {"ok": False, "code": "HANDLER_REQUIRED", "message": "请填写接办人姓名"}
        ts = now_text()
        with closing(self._connect()) as db, db:
            cred = db.execute(
                "SELECT * FROM sampling_credentials WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            if cred is None:
                return {"ok": False, "code": "CREDENTIAL_NOT_FOUND",
                        "message": f"送件号 {delivery_no} 不存在"}
            cred = dict(cred)
            if cred["status"] == "已交班":
                return {"ok": False, "code": "SHIFT_CLOSED",
                        "message": "本班采集已交班确认，凭据不再受理接办"}
            already_claimed = bool(cred.get("claimed_at"))
            other_owner = cred.get("current_handler") or cred.get("duty_officer")
            if already_claimed and handler != cred.get("current_handler"):
                # 恢复权限冲突：不更改实际办理人，留痕并把当前归属返回给两端页面。
                db.execute(
                    "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (delivery_no, cred["station_key"], "recovery_conflict", handler, role,
                     _dumps({"requested_handler": handler, "current_handler": cred["current_handler"],
                             "duty_officer": cred["duty_officer"], "successor": cred["successor"]}), ts),
                )
                return {
                    "ok": False, "code": "RECOVERY_CONFLICT",
                    "message": f"恢复权限冲突：该凭据当前实际办理人为「{cred['current_handler']}」，"
                               f"「{handler}」的接办请求未覆盖归属；双方仍可凭送件号补写，由入账去重裁决",
                    "current_handler": cred["current_handler"],
                    "duty_officer": cred["duty_officer"],
                    "successor": cred["successor"],
                    "credential": self.get_credential(delivery_no),
                }
            # 首次接办（或同一人重复声明）：把交班待办指向实际接手人。
            is_successor = role == "successor"
            new_status = "补接中" if cred["status"] == "已签发" else cred["status"]
            db.execute(
                "UPDATE sampling_credentials SET successor=CASE WHEN ?='successor' THEN ? ELSE successor END, "
                "current_handler=?, claimed_at=COALESCE(claimed_at, ?), status=?, updated_at=? "
                "WHERE delivery_no=?",
                (role, handler, handler, ts, new_status, ts, delivery_no),
            )
            shift = db.execute(
                "SELECT collection_status FROM sampling_shifts WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            if shift and shift["collection_status"] == "采集中":
                db.execute(
                    "UPDATE sampling_shifts SET current_handler=?, todo_owner=?, updated_at=? "
                    "WHERE delivery_no=?",
                    (handler, handler, ts, delivery_no),
                )
            db.execute(
                "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (delivery_no, cred["station_key"], "claimed", handler, role,
                 _dumps({"role": role, "became_current_handler": True}), ts),
            )
        return {"ok": True, "message": f"「{handler}」已接办凭据 {delivery_no}，交班待办已指向该实际接手人",
                "current_handler": handler, "credential": self.get_credential(delivery_no)}

    # ── 上报提交（幂等入账） ─────────────────────────────────

    def record_interrupted(self, delivery_no: str, raw_payload: str, source: str,
                           handler: str, note: str = "") -> dict[str, Any] | None:
        """归档一次「回包前中断」的首次上传：原录入持久化，但不创建水质记录。"""
        ts = now_text()
        with closing(self._connect()) as db, db:
            cred = db.execute(
                "SELECT delivery_no, station_key FROM sampling_credentials WHERE delivery_no=?",
                (delivery_no,),
            ).fetchone()
            if cred is None:
                return None
            seq = db.execute(
                "SELECT COALESCE(MAX(seq),0)+1 AS next_seq FROM sampling_attempts WHERE delivery_no=?",
                (delivery_no,),
            ).fetchone()["next_seq"]
            cur = db.execute(
                "INSERT INTO sampling_attempts (delivery_no, seq, source, handler, raw_payload, "
                "outcome, response_status, response_body, quality_entry_id, note, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (delivery_no, seq, source, handler, raw_payload,
                 "interrupted_before_response", None, "", None,
                 note or "首次上传在回包前中断，客户端未收到确认", ts),
            )
            db.execute(
                "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (delivery_no, cred["station_key"], "upload_interrupted", handler, source,
                 _dumps({"attempt_seq": seq, "raw_payload": raw_payload}), ts),
            )
            attempt_id = cur.lastrowid
        # 模拟连接在回包前被切断：挂起一段时间，调用方客户端通常已超时离开。
        time.sleep(INTERRUPT_STALL_SECONDS)
        return {"attempt_id": attempt_id, "seq": seq, "outcome": "interrupted_before_response"}

    def submit_report(self, delivery_no: str, raw_payload: str, *, source: str,
                      handler: str, fault: str | None = None) -> dict[str, Any]:
        """提交水样补写。同一送件号只入账一次，先入账的读数被采用。

        返回字典始终包含 http_status（路由据此设置响应码）与对外 JSON 体。
        """
        if fault == "interrupt-before-response":
            interrupted = self.record_interrupted(
                delivery_no, raw_payload, source, handler,
                note="演练故障：首次上传回包前中断")
            if interrupted is None:
                return {"http_status": 404, "body": {"ok": False,
                        "message": f"送件号 {delivery_no} 不存在"}}
            return {"http_status": 200, "body": {
                "ok": False, "outcome": "interrupted_before_response",
                "message": "上传在回包前中断（已归档原录入）", "attempt": interrupted}}

        try:
            body = json.loads(raw_payload) if raw_payload.strip() else {}
        except json.JSONDecodeError:
            body = {}
        values = body.get("values") if isinstance(body.get("values"), dict) else body
        handler = str(handler or body.get("handler") or "").strip()
        source = str(source or body.get("source") or "direct").strip()

        ts = now_text()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cred_row = db.execute(
                "SELECT * FROM sampling_credentials WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            if cred_row is None:
                return {"http_status": 404, "body": {"ok": False,
                        "message": f"送件号 {delivery_no} 不存在，凭据未签发"}}
            cred = dict(cred_row)
            seq = db.execute(
                "SELECT COALESCE(MAX(seq),0)+1 AS next_seq FROM sampling_attempts WHERE delivery_no=?",
                (delivery_no,),
            ).fetchone()["next_seq"]

            # 业务必填校验（与水质模块 REQUIRED_FIELDS 对齐）。
            missing = [f for f in WaterQualityService.REQUIRED_FIELDS
                       if not str(values.get(f) or "").strip()]
            station_name = cred["station_name"] or str(values.get("监测站点") or "")
            if not str(values.get("监测站点") or "").strip():
                values["监测站点"] = station_name
            if missing:
                message = f"缺少必填字段：{'、'.join(missing)}（送件号 {delivery_no} 未入账）"
                response_body = {"ok": False, "message": message}
                db.execute(
                    "INSERT INTO sampling_attempts (delivery_no, seq, source, handler, raw_payload, "
                    "outcome, response_status, response_body, quality_entry_id, note, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (delivery_no, seq, source, handler, raw_payload, "rejected", 200,
                     _dumps(response_body), None, "必填校验未通过", ts),
                )
                db.execute(
                    "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (delivery_no, cred["station_key"], "submit_rejected", handler, source,
                     _dumps({"seq": seq, "missing": missing}), ts),
                )
                return {"http_status": 200, "body": response_body}

            # 幂等裁决：该送件号已有入账记录 → 本次不重复建账。
            if cred.get("quality_entry_id"):
                modules_row = db.execute(
                    "SELECT records FROM modules WHERE name='water_quality'"
                ).fetchone()
                water_rows = json.loads(modules_row["records"]) if modules_row else []
                existing = next((r for r in water_rows if r.get("id") == cred["quality_entry_id"]), None)
                proposed_reading = str(values.get("水温读数", ""))
                adopted = cred.get("adopted_reading") or (existing or {}).get("水温读数", "")
                message = (f"送件号 {delivery_no} 的水质记录已入账（采用读数 {adopted}）；"
                           f"本次来自 {source} 的提交（{proposed_reading}）按送件号幂等去重，未新增记录")
                response_body = {"ok": True, "deduplicated": True, "outcome": "deduplicated",
                                 "message": message, "delivery_no": delivery_no,
                                 "adopted_reading": adopted, "proposed_reading": proposed_reading,
                                 "entry": existing}
                db.execute(
                    "INSERT INTO sampling_attempts (delivery_no, seq, source, handler, raw_payload, "
                    "outcome, response_status, response_body, quality_entry_id, note, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (delivery_no, seq, source, handler, raw_payload, "deduplicated", 200,
                     _dumps(response_body, ensure_ascii=False), cred["quality_entry_id"],
                     f"重复/竞争提交，拟用读数 {proposed_reading}，未采纳", ts),
                )
                db.execute(
                    "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (delivery_no, cred["station_key"], "duplicate_submission", handler, source,
                     _dumps({"seq": seq, "proposed_reading": proposed_reading,
                             "adopted_reading": adopted, "winning_source": "first_accepted"}), ts),
                )
                return {"http_status": 200, "body": response_body}

            # 首次入账：在同一事务内把水质记录写入 modules JSON 仓库。
            modules_row = db.execute(
                "SELECT records FROM modules WHERE name='water_quality'"
            ).fetchone()
            water_rows = json.loads(modules_row["records"]) if modules_row else []
            new_id = max((int(r.get("id", 0)) for r in water_rows), default=0) + 1
            entry: dict[str, Any] = {"id": new_id, "status": "已上传",
                                    "pending": False, "abnormal": False}
            for field in WaterQualityService.LIST_FIELDS:
                entry[field] = str(values.get(field, "") or "")
            entry["监测站点"] = station_name
            # 溯源元数据放在行内额外键，不进入既有 CSV 列（CSV 标题保持不变）。
            entry["_delivery_no"] = delivery_no
            entry["_submitted_via"] = source
            entry["_submitted_by"] = handler
            entry["_attempt_seq"] = seq
            water_rows.append(entry)
            db.execute(
                "UPDATE modules SET records=? WHERE name='water_quality'",
                (_dumps(water_rows),),
            )

            adopted_reading = entry.get("水温读数", "")
            db.execute(
                "UPDATE sampling_credentials SET quality_entry_id=?, adopted_reading=?, "
                "current_handler=COALESCE(NULLIF(?, ''), current_handler), status='已入账', updated_at=? "
                "WHERE delivery_no=?",
                (new_id, adopted_reading, handler, ts, delivery_no),
            )
            db.execute(
                "UPDATE sampling_shifts SET collection_status='采集已入账', quality_entry_id=?, "
                "adopted_reading=?, current_handler=COALESCE(NULLIF(?, ''), current_handler), "
                "todo_owner=COALESCE(NULLIF(?, ''), todo_owner), updated_at=? "
                "WHERE delivery_no=?",
                (new_id, adopted_reading, handler, handler, ts, delivery_no),
            )
            message = (f"采样报送已入账：送件号 {delivery_no} → 水质数据 #{new_id}，"
                       f"站点「{station_name}」采用水温读数 {adopted_reading}（来源 {source} / 办理人 {handler or '未署名'}）")
            response_body = {"ok": True, "deduplicated": False, "outcome": "accepted",
                             "message": message, "delivery_no": delivery_no,
                             "adopted_reading": adopted_reading, "entry": entry}
            db.execute(
                "INSERT INTO sampling_attempts (delivery_no, seq, source, handler, raw_payload, "
                "outcome, response_status, response_body, quality_entry_id, note, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (delivery_no, seq, source, handler, raw_payload, "accepted", 200,
                 _dumps(response_body, ensure_ascii=False), new_id,
                 "首次成功入账", ts),
            )
            db.execute(
                "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (delivery_no, cred["station_key"], "record_posted", handler, source,
                 _dumps({"seq": seq, "quality_entry_id": new_id,
                         "adopted_reading": adopted_reading, "source": source}), ts),
            )
        # 事务提交后再组装带审计的凭据快照。
        response_body["credential"] = self.get_credential(delivery_no)
        return {"http_status": 200, "body": response_body}

    # ── 站点登记：交班确认（硬门禁） ─────────────────────────

    def confirm_handoff(self, delivery_no: str, confirmer: str, note: str = "") -> dict[str, Any]:
        confirmer = (confirmer or "").strip()
        ts = now_text()
        with closing(self._connect()) as db, db:
            cred_row = db.execute(
                "SELECT * FROM sampling_credentials WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            if cred_row is None:
                return {"ok": False, "code": "CREDENTIAL_NOT_FOUND",
                        "message": f"送件号 {delivery_no} 不存在，无法交班确认"}
            cred = dict(cred_row)
            shift_row = db.execute(
                "SELECT * FROM sampling_shifts WHERE delivery_no=?", (delivery_no,)
            ).fetchone()
            shift = dict(shift_row) if shift_row else None

            if cred["status"] == "已交班" or (shift and shift["collection_status"] == "已交班"):
                return {"ok": True, "already_confirmed": True,
                        "message": f"送件号 {delivery_no} 本班采集已完成交班确认",
                        "handoff": self._handoff_view(cred, shift)}

            qid = cred.get("quality_entry_id")
            posted_entry = None
            if qid:
                modules_row = db.execute(
                    "SELECT records FROM modules WHERE name='water_quality'"
                ).fetchone()
                water_rows = json.loads(modules_row["records"]) if modules_row else []
                posted_entry = next((r for r in water_rows if r.get("id") == qid), None)
            # 硬门禁：只有凭据里那条水质记录确实已入账才允许确认交班。
            if not qid or posted_entry is None or posted_entry.get("_delivery_no") not in (None, delivery_no):
                owner = (shift or {}).get("todo_owner") or cred.get("current_handler") or "未指定接手人"
                todo = {
                    "station_key": cred["station_key"],
                    "station_name": cred["station_name"],
                    "delivery_no": delivery_no,
                    "collection_status": (shift or {}).get("collection_status", "采集中"),
                    "todo_owner": owner,
                    "reason": "凭据中的水质记录尚未入账（换端补写进行中）",
                }
                message = (f"不能确认交班：送件号 {delivery_no} 的水质记录尚未入账；"
                           f"交班待办已指向实际接手人「{owner}」，"
                           f"单次上报成功提示不能视为采集完成")
                db.execute(
                    "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (delivery_no, cred["station_key"], "handoff_blocked", confirmer or "交班人",
                     "handoff", _dumps({"todo": todo, "note": note}), ts),
                )
                return {"ok": False, "code": "COLLECTION_NOT_POSTED", "message": message, "todo": todo}

            current_handler = cred.get("current_handler") or posted_entry.get("_submitted_by") or ""
            adopted_reading = cred.get("adopted_reading") or posted_entry.get("水温读数", "")
            db.execute(
                "UPDATE sampling_credentials SET status='已交班', updated_at=? WHERE delivery_no=?",
                (ts, delivery_no),
            )
            if shift:
                db.execute(
                    "UPDATE sampling_shifts SET collection_status='已交班', current_handler=?, "
                    "todo_owner=?, confirmed_by=?, confirmed_at=?, updated_at=? WHERE delivery_no=?",
                    (current_handler, current_handler, confirmer or cred.get("duty_officer", ""),
                     ts, ts, delivery_no),
                )
            db.execute(
                "INSERT INTO sampling_events (delivery_no, station_key, kind, actor, role, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (delivery_no, cred["station_key"], "handoff_confirmed",
                 confirmer or cred.get("duty_officer", ""), "handoff",
                 _dumps({"quality_entry_id": qid, "current_handler": current_handler,
                         "adopted_reading": adopted_reading, "note": note}), ts),
            )
        handoff = {
            "shift_id": (shift or {}).get("shift_id"),
            "station_key": cred["station_key"],
            "station_name": cred["station_name"],
            "delivery_no": delivery_no,
            "closed": True,
            "collection_status": "已交班",
            "confirmed_by": confirmer or cred.get("duty_officer", ""),
            "confirmed_at": ts,
            "current_handler": current_handler,
            "adopted_reading": adopted_reading,
            "quality_entry_id": qid,
            "water_row": posted_entry,
        }
        return {"ok": True, "message": (
            f"交班确认完成：{cred['station_name']}（{cred['station_key']}）当班采集已结掉；"
            f"当前办理人「{current_handler}」，实际采用读数 {adopted_reading}，水质记录 #{qid}"),
            "handoff": handoff}

    @staticmethod
    def _handoff_view(cred: dict[str, Any], shift: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "shift_id": (shift or {}).get("shift_id"),
            "station_key": cred["station_key"],
            "station_name": cred["station_name"],
            "delivery_no": cred["delivery_no"],
            "closed": True,
            "collection_status": "已交班",
            "confirmed_by": (shift or {}).get("confirmed_by", ""),
            "confirmed_at": (shift or {}).get("confirmed_at"),
            "current_handler": cred.get("current_handler", ""),
            "adopted_reading": cred.get("adopted_reading", ""),
            "quality_entry_id": cred.get("quality_entry_id"),
        }

    def shift_todo(self, station_key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM sampling_shifts WHERE station_key=? ORDER BY created_at DESC LIMIT 1",
                (station_key,),
            ).fetchone()
        return dict(row) if row else None


sampling_service = SamplingService()
