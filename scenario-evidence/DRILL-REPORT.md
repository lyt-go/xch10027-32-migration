# station_st8 水质工作台迁移演练报告

- 演练时间：2026-12-03 16:50:49 → 2026-12-03 16:50:56
- 旧入口（过渡版 · Vite 开发代理）：`http://127.0.0.1:5173`
- 新入口（静态发布 · FastAPI 同源托管 dist）：`http://127.0.0.1:8000`
- 送件号：`SJ-ST8-20261203-5372`（上传前由过渡版签发）
- 检查结果：**61/61 通过**

## 核心结论（任务指定实验）

1. **哪一端完成原办理**：旧页（5173 过渡代理）用 `7.6℃` 的重试提交在切换后首次成功入账，完成了该送件号对应的原办理（水质记录 #8）。
2. **采用哪个值**：采用旧页的 **7.6℃**；静态新页接替者填写的 `7.8℃` 提交被送件号幂等裁决为 `deduplicated`，指向同一条记录，**未采纳、未新增**。
3. **只增加一条**：第一次中断上传未入账；旧页 7.6 入账 1 条；新页 7.8 去重。水质总数 7 → 8（仅 +1），station_st8 在站点登记关联数与站点地图统计中均为 1。
4. **交班门禁**：未入账时交班确认返回 409 `COLLECTION_NOT_POSTED`，待办指向当时实际接手人「林接（接替人）」；入账后由「沈值（交班人）」提交确认，班次结为 `已交班`，返回当前办理人「沈值（原值班人）」与实际读数 `7.6℃`。
5. **回切与 CSV**：发布形态留痕 transition→static→transition；回切后两边查询同一送件号审计一致；两边下载的 water_quality / station_register CSV 标题与既有完全一致、字节相同，送件号在水质 CSV 中仅命中唯一一行（7.6℃）。

## 时序与证据

| # | 阶段 | 关键结果 | 证据 |
| --- | --- | --- | --- |
| 0 | 经旧代理登记 station_st8 | station_id=9 | requests/00-* |
| 1 | 过渡版签发送件号（上传前） | SJ-ST8-20261203-5372 | requests/01-* |
| 2 | 首次采样上传回包前中断 | seq1 interrupted，response_status=null，原录入 7.6℃ 已归档 | requests/02-*,03-* |
| 3 | 切换静态发布 + 深链/同源校验 | 8000 托管 dist，/station_register、/water_quality、/sampling/* 均 200 | requests/04-*,05-* |
| 4 | 接替者接办 vs 原值班人冲突 | 林接接办成功；沈值声明 → 409 RECOVERY_CONFLICT | requests/06-*,07-* |
| 5 | 未入账交班门禁 | 409 拦截，todo_owner=林接（接替人） | requests/08-* |
| 6a | 旧页 7.6 实际提交 | accepted → 水质 #8，采用 7.6℃ | requests/09-* |
| 6b | 新页 7.8 实际提交 | deduplicated → 同一记录，7.8 未采纳 | requests/10-* |
| 7 | 计数核验 | 水质 +1；station_st8 _link_quality=1；station-map.water_quality=1 | drill-summary.json |
| 8 | 站点登记交班确认 | 已交班；当前办理人=沈值；实际读数=7.6℃ | requests/11-*,12-* |
| 9 | 回切 + 两边审计/CSV | 审计序列一致；CSV 标题不变、字节一致 | requests/13-16*, csv/ |

## CSV 核查

```text
water_quality.old-5173: HTTP 200 bytes=940 header_ok=True rows=8 delivery_hits=1 sha256=782088a20675bcca
water_quality.static-8000: HTTP 200 bytes=940 header_ok=True rows=8 delivery_hits=1 sha256=782088a20675bcca
station_register.old-5173: HTTP 200 bytes=1381 header_ok=True rows=9 delivery_hits=0 sha256=4650aa09a04202bf
station_register.static-8000: HTTP 200 bytes=1381 header_ok=True rows=9 delivery_hits=0 sha256=4650aa09a04202bf
```

水质 CSV 标题（未改动）：`id,监测站点,水温读数,盐度读数,溶解氧,pH值,浊度,监测时间,备注说明,status`
站点 CSV 标题（未改动）：`id,站点编号,站点名称,所属海域,经纬坐标,站点类型,建站日期,登记人,备注说明,status`

## 全部检查项

| 结果 | 检查 | 细节 |
| --- | --- | --- |
| ✅ | 服务就绪：8000 后端/静态 + 5173 代理 | modules=18 |
| ✅ | 基线：station_st8 站点水样数为 0 | water_total_before=7 |
| ✅ | 经旧地址(5173代理)登记 station_st8 成功 | HTTP 200 监测站点已登记 |
| ✅ | 过渡版(5173)签发凭据 HTTP 201 | HTTP 201 |
| ✅ | 送件号格式 SJ-ST8-20261203-XXXX（上传前生成） | SJ-ST8-20261203-5372 |
| ✅ | 凭据绑定 station_st8 与站点名 | station=舟山第八站ST8 |
| ✅ | 签发时尚无任何上传尝试 | attempts=0 |
| ✅ | 旧窗口首次上传后未收到确认（客户端超时/中断） | __CLIENT_INTERRUPTED__:TimeoutError:timed out |
| ✅ | 第一次采样原录入已归档（seq=1） | outcome=interrupted_before_response |
| ✅ | 归档的第一次原录入读数为 7.6℃ 且与请求逐字一致 | archived_temp=7.6℃ |
| ✅ | 第一次上传返回状态为空（回包前中断） | outcome=interrupted_before_response status=None |
| ✅ | 中断的首次上传未产生水质记录（不重复计数） | posted=0 |
| ✅ | 切换静态发布成功 | HTTP 200 release=static |
| ✅ | 静态根地址返回构建 index.html | HTTP 200 asset=assets/index-BeHpKxoc.js |
| ✅ | 构建资源 200 且包含凭据工作台 | HTTP 200 bytes=150848 |
| ✅ | 静态版 站点登记直接地址可打开（SPA 回退） | HTTP 200 |
| ✅ | 静态版 水质监测直接地址可打开（SPA 回退） | HTTP 200 |
| ✅ | 静态版 凭据深链地址可打开（SPA 回退） | HTTP 200 |
| ✅ | 静态同源 /api/health 可用 | HTTP 200 |
| ✅ | 旧地址(5173)站点登记仍可打开（过渡版保留） | HTTP 200 |
| ✅ | 接替者在静态版打开凭据 | HTTP 200 |
| ✅ | 接替者接办成功，成为当前办理人/待办归属 | HTTP 200 current=林接（接替人） |
| ✅ | 原值班人重复声明触发恢复权限冲突（409 且不覆盖归属） | HTTP 409 code=RECOVERY_CONFLICT current=林接（接替人） |
| ✅ | 未入账时交班确认被硬门禁拦截 | HTTP 409 code=COLLECTION_NOT_POSTED |
| ✅ | 交班待办指向实际接手人（林接），而非原值班人 | todo_owner=林接（接替人） status=采集中 |
| ✅ | 门禁提示明确不能把上报成功当采完 | 不能确认交班：送件号 SJ-ST8-20261203-5372 的水质记录尚未入账；交班待办已指向实际接手人「林接（接替人）」，单次上报成功提示不能视为采集完成 |
| ✅ | 旧页 7.6 提交实际成功并首次入账 | HTTP 200 outcome=accepted entry_id=8 |
| ✅ | 旧页 7.6 成为实际采用读数 | adopted=7.6℃ |
| ✅ | 新页 7.8 提交被受理但按送件号幂等去重 | HTTP 200 outcome=deduplicated |
| ✅ | 去重后仍指向同一条水质记录且采用 7.6（7.8 未采纳） | entry=8 adopted=7.6℃ proposed=7.8℃ |
| ✅ | 送件号对应水质记录两边列表都恰好 1 条 | new=1 old=1 id=8 |
| ✅ | 水质表总数相对基线仅 +1（旧重试+新接办未重复入账） | before=7 after_new=8 after_old=8 |
| ✅ | 唯一记录读数为 7.6，不存在 7.8 入账行 | row_temp=7.6℃ |
| ✅ | 站点登记中 station_st8 的关联水质数 = 1（统计联动） | _link_quality=1 |
| ✅ | 站点地图/统计 station_st8.water_quality = 1 | map=1 |
| ✅ | 交班确认成功（HTTP 200 ok） | HTTP 200 msg=交班确认完成：舟山第八站ST8（station_st8）当班采集已结掉；当前办理人「沈值（原值班人）」，实际采用读数 7.6℃，水质记录 #8 |
| ✅ | 当班采集被结掉（collection_status=已交班） | 已交班 |
| ✅ | 交班结果返回当前办理人（实际入账提交人：原值班人沈值） | current_handler=沈值（原值班人） |
| ✅ | 交班结果返回实际采用读数 7.6℃ 与记录号 | reading=7.6℃ qid=8 |
| ✅ | 重复交班确认幂等（already_confirmed） | HTTP 200 |
| ✅ | 回切过渡版成功 | HTTP 200 |
| ✅ | 发布切换留痕包含 transition→static→transition | events=['transition', 'static', 'transition'] |
| ✅ | 回切后两边都能查到该送件号且状态一致（已交班） | old=已交班 new=已交班 qid=8 |
| ✅ | 审计尝试序列 = 中断(无状态) → 旧端7.6入账(200) → 新端7.8去重(200) | old=[(1, 'interrupted_before_response', None), (2, 'accepted', 200), (3, 'deduplicated', 200)] new=[(1, 'interrupted_before_response', None), (2, 'accepted', 200), (3, 'deduplicate |
| ✅ | 审计事件包含 issued | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 upload_interrupted | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 claimed | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 recovery_conflict | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 handoff_blocked | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 record_posted | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 duplicate_submission | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | 审计事件包含 handoff_confirmed | events=['issued', 'upload_interrupted', 'claimed', 'recovery_conflict', 'handoff_blocked', 'record_posted', 'duplicate_submission', 'handoff_confirmed'] |
| ✅ | CSV[water_quality@old-5173] HTTP200 且既有标题不变 | header=id,监测站点,水温读数,盐度读数,溶解氧,pH值,浊度,监测时间,备注说明,status |
| ✅ | CSV[water@old-5173] 送件号恰好出现 1 行且采用 7.6（无 7.8 入账） | hits=1 |
| ✅ | CSV[water_quality@static-8000] HTTP200 且既有标题不变 | header=id,监测站点,水温读数,盐度读数,溶解氧,pH值,浊度,监测时间,备注说明,status |
| ✅ | CSV[water@static-8000] 送件号恰好出现 1 行且采用 7.6（无 7.8 入账） | hits=1 |
| ✅ | CSV[water_quality] 旧侧与静态侧下载内容字节一致 | sha=782088a20675 |
| ✅ | CSV[station_register@old-5173] HTTP200 且既有标题不变 | header=id,站点编号,站点名称,所属海域,经纬坐标,站点类型,建站日期,登记人,备注说明,status |
| ✅ | CSV[station_register@static-8000] HTTP200 且既有标题不变 | header=id,站点编号,站点名称,所属海域,经纬坐标,站点类型,建站日期,登记人,备注说明,status |
| ✅ | CSV[station_register] 旧侧与静态侧下载内容字节一致 | sha=4650aa09a042 |
| ✅ | 回切后旧页凭据地址仍可打开 | HTTP 200 |

## 复现方式

```bash
# 后端（含静态托管，先 npm run build 生成 frontend/dist）
cd /workspace/backend && ./run.sh
# 过渡版旧入口（另一个终端）
cd /workspace/frontend && npm run dev   # 127.0.0.1:5173，/api 代理 8000
# 演练（本脚本）
/workspace/backend/.venv/bin/python /workspace/scripts/run_drill.py
```

> 说明：容器内无可用无头浏览器，本演练通过真实 HTTP 打真实的 Vite 代理(5173)与 FastAPI 同源静态服务(8000)完成全部「实际提交」；前端已通过 `vue-tsc` 严格类型检查与 `vite build`，产物中包含凭据工作台全部文案与默认 station_st8 入口。