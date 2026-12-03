# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 发生海域、优势藻种、藻密度 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、部署站点 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起止日期 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

---

## 迁移到静态部署（含 station_st8 采样报送凭据演练）

工作台原先只有 `npm run dev` + Vite `/api` 代理一种形态。迁移后保留两条入口：

| 入口 | 地址 | 形态 | `/api` 来源 |
| --- | --- | --- | --- |
| 旧入口 / 过渡版 | `http://127.0.0.1:5173` | `npm run dev`（Vite 开发代理，过渡期间继续签发/续用凭据） | Vite proxy → `127.0.0.1:8000` |
| 新入口 / 静态版 | `http://127.0.0.1:8000` | `npm run build` 产物 `frontend/dist`，由 FastAPI 同源托管（含 history 路由回退） | 与页面同源 `/api` |

`backend/app/main.py` 在检测到 `frontend/dist` 存在时自动挂载 `/assets` 与 SPA 回退：
`/station_register`、`/water_quality`、`/sampling/:deliveryNo` 等直接地址在静态版下都返回 `index.html`，
不再依赖 Vite 代理；未构建时后端仍是纯 API，配合 5173 开发代理工作。

> 路由兼容性修复：通用资源路由的 `GET /api/{module}/{entry_id}` 与
> `POST /api/{module}/{entry_id}/actions` 已把 `entry_id` 显式约束为 `:int` 转换器，
> 否则新版 FastAPI 下 `/api/analysis/station-map`、`/api/sampling/credentials` 这类
> 「多段、非数字」路径会被动态路由抢先匹配成 422。

### 采样报送凭据（送件号）与交班门禁

实现位于 `backend/app/services/sampling.py`、`backend/app/routers/sampling.py`，
前端页面 `frontend/src/views/SamplingCredentialView.vue`（路由 `/sampling`、`/sampling/:deliveryNo`），
站点登记页内嵌 `frontend/src/components/HandoffConfirmPanel.vue`。

关键规则（全部由后端事务裁决，前端只做呈现）：

1. **送件号上传前生成**：`POST /api/sampling/credentials` 签发时生成
   `SJ-<STATION>-<YYYYMMDD>-<XXXX>` 并持久化到 `sampling_credentials`，同时建班次
   `sampling_shifts`；凭据可在旧页(5173)与静态版(8000)续用（同一 SQLite 库）。
2. **原录入与返回状态可审计**：每次提交（含回包前中断）逐字归档原始请求体到
   `sampling_attempts`，记录 `outcome`、`response_status`（中断为 `null`）、返回体；
   接办/冲突/入账/门禁/交班等进入 `sampling_events`。`GET /api/sampling/credentials/{delivery_no}`
   一次返回凭据、尝试、事件与班次。
3. **同一送件号只入账一条**：`POST /api/sampling/credentials/{delivery_no}/submit`
   在单个 SQLite 事务内完成「尝试登记 + `water_quality` JSON 仓库写入 + 凭据/班次关联」。
   首次提交 `accepted` 并采用其读数；之后无论来自旧页重试还是新页接办、无论填什么值，
   都返回 `deduplicated` 并指向同一条记录。水质行额外带 `_delivery_no/_submitted_by` 等
   溯源键，但**不进入 CSV 列**，既有 CSV 标题保持不变。
4. **恢复权限冲突与待办指向**：`POST .../claim` 首次接办把 `current_handler` 与班次
   `todo_owner` 切到实际接手人；不同人再次声明返回 `409 RECOVERY_CONFLICT` 且不覆盖归属，
   冲突留痕；两端仍可分别补写，由入账去重裁决。
5. **交班硬门禁**：`POST .../handoff-confirm` 只有在凭据 `quality_entry_id` 对应水质记录
   确实入账时才把班次结为 `已交班` 并返回 `current_handler/adopted_reading`；否则返回
   `409 COLLECTION_NOT_POSTED` 与 `todo`（指向当前实际接手人），明确「一次上报成功提示
   不等于采完」。重复确认幂等。
6. **发布/回切留痕**：`GET /api/sampling/deploy/status`、`POST /api/sampling/deploy/switch`
   记录 `transition → static → transition` 事件；发布不完整或回切后可按送件号核查。

### 一键演练（任务指定时序的实测）

```bash
# 一键：构建 → 起 8000(静态+API) 与 5173(过渡代理) → 隔离核查 → 61 项端到端检查
./scripts/drill.sh
# 只跑客户端演练（服务已在运行时）
python3 scripts/run_drill.py
# 服务层幂等顺序/门禁隔离核查（临时库）
backend/.venv/bin/python scripts/check_idempotency_order.py
```

演练证据全部落在 `scenario-evidence/`：`DRILL-REPORT.md`（结论 + 61 项检查表）、
`drill-summary.json`、`requests/00..16-*`（每步请求/响应/审计）、`csv/*.csv`（两边下载件）、
`backend.log`、`vite-dev.log`、`drill-console.log`。

最近一次干净复跑结果（61/61 通过）：过渡版为 `station_st8` 签发送件号
`SJ-ST8-20261203-5372` → 首次上传注入回包前中断（原录入 7.6℃ 与空返回状态已归档、未入账）
→ 切静态发布并校验深链/同源接口 → 接替者「林接」接办、原值班人「沈值」冲突声明被 409 拒绝
→ 未入账交班被门禁拦截且待办指向林接 → **旧页 5173 用 7.6℃ 首次入账（水质 #8）**，
**新页 8000 填 7.8℃ 被幂等去重、未采纳**；水质总数 7→8 仅 +1，站点登记关联数与站点地图
统计均为 1 → 站点登记口径交班确认成功，结掉当班采集，当前办理人「沈值（原值班人）」、
实际读数 `7.6℃` → 回切后两边查同一送件号审计序列一致，两边 CSV 标题不变、字节相同。

### 手工切换/回切

- 切静态：`cd frontend && npm run build`，重启后端（或直接访问已托管 dist 的 8000）；
  调 `POST /api/sampling/deploy/switch {"release":"static"}` 留痕。
- 回切：保留 5173 dev 过渡版作为旧入口；调 `POST /api/sampling/deploy/switch {"release":"transition"}`。
  静态产物与审计库保留，可随时按送件号核查并从两边下载 CSV 比对。
