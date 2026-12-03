<template>
  <section class="sampling-page" data-testid="sampling-page">
    <header class="page-head">
      <div>
        <h2>采样报送凭据 · 迁移接办工作台</h2>
        <p class="page-desc">
          送件号在上传前签发，旧页（Vite 开发代理过渡版）与静态发布版可凭同一凭据续用；
          同一送件号的重复上报按入账去重，只增加一条水质记录。
        </p>
      </div>
      <span class="mode-badge" :class="DEPLOY_SOURCE" data-testid="deploy-mode">{{ DEPLOY_MODE_LABEL }}</span>
    </header>

    <!-- 发布形态条：切换 / 回切留痕 -->
    <div class="deploy-bar" data-testid="deploy-bar">
      <div class="deploy-current">
        <span class="deploy-label">当前发布形态</span>
        <strong data-testid="deploy-current-release">{{ deploy?.current_release ?? '…' }}</strong>
        <span class="deploy-hint">
          {{ deploy?.current_release === 'static'
            ? '静态产物由后端同源托管，/api 同源可用'
            : '仍以 5173 Vite 开发代理作为旧入口（过渡版）' }}
        </span>
      </div>
      <div class="deploy-actions">
        <button
          class="btn"
          data-testid="deploy-to-static"
          type="button"
          :disabled="deployBusy"
          @click="switchRelease('static')"
        >切到静态发布</button>
        <button
          class="btn ghost"
          data-testid="deploy-rollback"
          type="button"
          :disabled="deployBusy"
          @click="switchRelease('transition')"
        >回切过渡版</button>
        <button class="btn ghost" type="button" @click="refreshDeploy">刷新状态</button>
      </div>
    </div>

    <!-- 无送件号：签发 / 列表 -->
    <div v-if="!deliveryNo" class="issue-grid">
      <form class="card issue-form" data-testid="issue-form" @submit.prevent="submitIssue">
        <h3>签发采样报送凭据</h3>
        <label class="field">
          <span>站点标识（station_key）</span>
          <input v-model="issueStationKey" data-testid="issue-station-key" placeholder="station_st8" />
        </label>
        <label class="field">
          <span>原值班人</span>
          <input v-model="issueOfficer" data-testid="issue-officer" placeholder="例如 沈值（原值班人）" />
        </label>
        <label class="field">
          <span>班次日期</span>
          <input v-model="issueDate" data-testid="issue-date" type="date" />
        </label>
        <button class="btn primary" data-testid="issue-submit" type="submit" :disabled="issueBusy">
          {{ issueBusy ? '签发中…' : '签发凭据并生成送件号' }}
        </button>
        <p v-if="issueMessage" class="inline-msg" :class="issueOk ? 'ok' : 'err'" data-testid="issue-message">
          {{ issueMessage }}
        </p>
      </form>

      <div class="card credential-list">
        <h3>已有凭据</h3>
        <p class="card-hint">按站点标识列出最近签发的送件号，点击可在旧页/静态版间续用。</p>
        <table class="mini-table">
          <thead>
            <tr><th>送件号</th><th>站点</th><th>状态</th><th>当前办理人</th><th>采用读数</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in credentials" :key="item.delivery_no">
              <td>
                <RouterLink class="mono link" :to="`/sampling/${item.delivery_no}`"
                  :data-testid="`cred-link-${item.delivery_no}`">{{ item.delivery_no }}</RouterLink>
              </td>
              <td>{{ item.station_key }}</td>
              <td><span class="tag" :data-status="item.status">{{ item.status }}</span></td>
              <td>{{ item.current_handler || '—' }}</td>
              <td>{{ item.adopted_reading || '—' }}</td>
            </tr>
            <tr v-if="!credentials.length">
              <td colspan="5" class="empty-state">暂无凭据，先为 station_st8 签发一张</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 凭据工作台 -->
    <template v-else>
      <div v-if="loading" class="card loading-card" data-testid="credential-loading">正在打开凭据…</div>
      <div v-else-if="!cred" class="card error-card" data-testid="credential-missing">
        未找到送件号 {{ deliveryNo }}
        <RouterLink class="btn" to="/sampling">返回凭据列表</RouterLink>
      </div>

      <div v-else class="cred-workspace" data-testid="credential-detail" :data-status="cred.status">
        <!-- 凭据摘要 -->
        <section class="card cred-head-card">
          <div class="cred-title-row">
            <div>
              <h3>采样报送凭据</h3>
              <p class="delivery-no mono" data-testid="delivery-no">{{ cred.delivery_no }}</p>
            </div>
            <span class="tag big" :data-status="cred.status" data-testid="cred-status">{{ cred.status }}</span>
          </div>
          <dl class="cred-meta">
            <div><dt>站点</dt><dd>{{ cred.station_name }}（{{ cred.station_key }} / {{ cred.station_code }}）</dd></div>
            <div><dt>班次日期</dt><dd>{{ cred.shift_date }}</dd></div>
            <div><dt>签发入口</dt><dd>{{ cred.issued_via === 'static' ? '静态发布版' : '过渡版 · Vite 开发代理' }}</dd></div>
            <div><dt>签发时间</dt><dd>{{ cred.created_at }}</dd></div>
            <div><dt>原值班人</dt><dd data-testid="duty-officer">{{ cred.duty_officer || '—' }}</dd></div>
            <div><dt>接替人员</dt><dd data-testid="successor">{{ cred.successor || '尚未接办' }}</dd></div>
            <div>
              <dt>当前办理人</dt>
              <dd data-testid="current-handler"><strong>{{ cred.current_handler || '—' }}</strong></dd>
            </div>
            <div>
              <dt>入账记录 / 采用读数</dt>
              <dd data-testid="adopted">
                <template v-if="cred.quality_entry_id">
                  水质记录 #{{ cred.quality_entry_id }} ｜ <strong>{{ cred.adopted_reading }}</strong>
                </template>
                <span v-else class="muted">尚未入账</span>
              </dd>
            </div>
          </dl>
          <div class="cred-nav">
            <RouterLink class="btn ghost" to="/sampling">← 凭据列表</RouterLink>
            <button class="btn" type="button" data-testid="cred-refresh" @click="openDelivery(deliveryNo)">刷新凭据状态</button>
          </div>
        </section>

        <div class="cred-columns">
          <!-- 左：接办冲突 + 补写表单 + 交班 -->
          <div class="cred-main">
            <!-- 恢复权限接办 -->
            <section class="card" data-testid="claim-card">
              <h3>恢复权限接办</h3>
              <p class="card-hint">
                切换静态版后接替人员打开凭据可声明接办；若原值班人已持有归属，重复声明会记录冲突，
                但两端仍可分别补写，最终由送件号幂等入账裁决。
              </p>
              <div class="claim-row">
                <input v-model="claimHandler" data-testid="claim-handler" placeholder="接办人姓名（如 林接（接替人））" />
                <select v-model="claimRole" data-testid="claim-role">
                  <option value="successor">接替人员</option>
                  <option value="duty">原值班人</option>
                </select>
                <button class="btn primary" data-testid="claim-submit" type="button" :disabled="claimBusy" @click="doClaim">
                  {{ claimBusy ? '处理中…' : '声明接办' }}
                </button>
              </div>
              <p v-if="claimMessage" class="inline-msg" :class="claimOk ? 'ok' : 'err'" data-testid="claim-message">
                {{ claimMessage }}
              </p>
            </section>

            <!-- 跨端补完表单 -->
            <section class="card" data-testid="submit-card">
              <h3>
                水样补完表单
                <span class="source-chip" :class="DEPLOY_SOURCE" data-testid="submit-source">
                  本端提交来源：{{ DEPLOY_SOURCE === 'old-dev' ? '旧页 5173（开发代理）' : '新页 静态版 8000' }}
                </span>
              </h3>
              <form class="report-form" data-testid="report-form" @submit.prevent="doSubmit">
                <label v-for="field in waterFields" :key="field" class="field">
                  <span>{{ field }}<em v-if="requiredFields.includes(field)">*</em></span>
                  <input v-model="formValues[field]" :data-testid="`report-${field}`"
                    :placeholder="field === '水温读数' ? '例如 7.6℃' : `填写${field}`" />
                </label>
                <label class="field span-2">
                  <span>提交人（本端办理人）</span>
                  <input v-model="submitHandler" data-testid="report-handler" placeholder="例如 沈值（原值班人）" />
                </label>
                <div class="form-actions span-2">
                  <button class="btn primary" data-testid="report-submit" type="submit" :disabled="submitBusy || cred.status === '已交班'">
                    {{ submitBusy ? '实际提交中…' : '凭送件号实际提交' }}
                  </button>
                  <span class="form-hint">同一送件号重复提交不会新增记录；先入账的读数被采用。</span>
                </div>
              </form>
              <div v-if="submitBanner" class="inline-banner" :class="submitBanner.tone" data-testid="submit-banner">
                <strong>{{ submitBanner.title }}</strong>
                <p>{{ submitBanner.message }}</p>
              </div>
            </section>

            <!-- 交班确认门禁 -->
            <section class="card" data-testid="handoff-card">
              <h3>站点登记交班确认</h3>
              <p class="card-hint">
                交班人用本凭据确认这班采集已完成。只有凭据里那条水质记录已入账才可确认；
                仍在换端补写时，待办指向实际接手人。
              </p>
              <div class="claim-row">
                <input v-model="handoffConfirmer" data-testid="cred-handoff-confirmer" placeholder="交班人姓名" />
                <button class="btn primary" data-testid="cred-handoff-submit" type="button"
                  :disabled="handoffBusy" @click="doHandoff">
                  {{ handoffBusy ? '确认中…' : '确认本班采集完成' }}
                </button>
              </div>
              <div v-if="handoffBlock" class="inline-banner err" data-testid="cred-handoff-blocked">
                <strong>交班被门禁拦截</strong>
                <p>{{ handoffBlock.message }}</p>
                <p v-if="handoffBlock.todo" class="todo-line">
                  交班待办 → 实际接手人：<strong data-testid="cred-todo-owner">{{ handoffBlock.todo.todo_owner }}</strong>
                  （{{ handoffBlock.todo.collection_status }}）
                </p>
              </div>
              <div v-else-if="handoffView" class="inline-banner ok" data-testid="cred-handoff-ok">
                <strong>当班采集已结掉</strong>
                <p>当前办理人：<strong data-testid="cred-handoff-handler">{{ handoffView.current_handler }}</strong>
                   ｜ 实际读数：<strong data-testid="cred-handoff-reading">{{ handoffView.adopted_reading }}</strong>
                   ｜ 水质记录 #{{ handoffView.quality_entry_id }} ｜ 交班人 {{ handoffView.confirmed_by }}</p>
              </div>
              <p v-if="cred.shift" class="shift-line">
                班次待办状态：{{ cred.shift.collection_status }} ｜ 待办归属：
                <strong data-testid="shift-todo-owner">{{ cred.shift.todo_owner }}</strong>
              </p>
            </section>
          </div>

          <!-- 右：审计时间线 -->
          <aside class="cred-side">
            <section class="card audit-card" data-testid="audit-timeline">
              <h3>原录入与返回状态审计</h3>
              <p class="card-hint">发布不完整或回切后，按送件号可查第一次采样的原录入与返回状态，无需重新填写。</p>

              <h4>提交尝试（{{ cred.attempts.length }}）</h4>
              <ol class="attempt-list">
                <li v-for="attempt in cred.attempts" :key="attempt.id" class="attempt"
                  :data-outcome="attempt.outcome" :data-seq="attempt.seq">
                  <div class="attempt-head">
                    <span class="seq">#{{ attempt.seq }}</span>
                    <span class="tag" :data-outcome="attempt.outcome">{{ outcomeLabel(attempt.outcome) }}</span>
                    <span class="attempt-source">{{ sourceLabel(attempt.source) }}</span>
                    <span class="attempt-time">{{ attempt.created_at }}</span>
                  </div>
                  <div class="attempt-meta">
                    办理人：{{ attempt.handler || '—' }} ｜
                    返回状态：<strong data-testid="attempt-status">{{ attempt.response_status === null ? '无回包（中断）' : attempt.response_status }}</strong>
                    <template v-if="attempt.quality_entry_id"> ｜ 入账记录 #{{ attempt.quality_entry_id }}</template>
                  </div>
                  <details>
                    <summary>查看原录入（raw payload）</summary>
                    <pre class="raw-json">{{ prettyJson(attempt.raw_payload) }}</pre>
                  </details>
                  <details v-if="attempt.response_body">
                    <summary>查看返回体</summary>
                    <pre class="raw-json">{{ prettyJson(attempt.response_body) }}</pre>
                  </details>
                  <p v-if="attempt.note" class="attempt-note">{{ attempt.note }}</p>
                </li>
              </ol>
              <p v-if="!cred.attempts.length" class="empty-state">尚无提交尝试</p>

              <h4>凭据事件（{{ cred.events.length }}）</h4>
              <ul class="event-list">
                <li v-for="event in cred.events" :key="event.id" :data-kind="event.kind">
                  <span class="event-time">{{ event.created_at }}</span>
                  <span class="event-kind">{{ eventKindLabel(event.kind) }}</span>
                  <span class="event-actor">{{ event.actor || '—' }}</span>
                </li>
              </ul>
            </section>
          </aside>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  DEPLOY_SOURCE,
  DEPLOY_MODE_LABEL,
  claimCredential,
  confirmHandoff,
  getCredential,
  getDeployStatus,
  issueCredential,
  listCredentials,
  submitCredentialReport,
  switchDeploy,
  type DeployStatus,
  type SamplingCredential,
} from '@/api/sampling'

const props = defineProps<{ deliveryNo?: string }>()
const router = useRouter()

const waterFields = ['监测站点', '水温读数', '盐度读数', '溶解氧', 'pH值', '浊度', '监测时间', '备注说明']
const requiredFields = ['监测站点', '水温读数', '盐度读数']

const deploy = ref<DeployStatus | null>(null)
const deployBusy = ref(false)
const credentials = ref<Array<Pick<SamplingCredential, 'delivery_no' | 'station_key' | 'status' | 'current_handler' | 'adopted_reading'>>>([])

const deliveryNo = computed(() => props.deliveryNo ?? '')
const cred = ref<SamplingCredential | null>(null)
const loading = ref(false)

// 签发表单
const issueStationKey = ref('station_st8')
const issueOfficer = ref('沈值（原值班人）')
const issueDate = ref(new Date().toISOString().slice(0, 10))
const issueBusy = ref(false)
const issueMessage = ref('')
const issueOk = ref(false)

// 接办
const claimHandler = ref('')
const claimRole = ref<'successor' | 'duty'>('successor')
const claimBusy = ref(false)
const claimMessage = ref('')
const claimOk = ref(false)

// 补写表单
const formValues = ref<Record<string, string>>({
  监测站点: '',
  水温读数: '',
  盐度读数: '',
  溶解氧: '',
  pH值: '',
  浊度: '',
  监测时间: new Date().toISOString().slice(0, 10),
  备注说明: '',
})
const submitHandler = ref('')
const submitBusy = ref(false)
const submitBanner = ref<{ tone: 'ok' | 'warn' | 'err'; title: string; message: string } | null>(null)

// 交班
const handoffConfirmer = ref('')
const handoffBusy = ref(false)
const handoffView = ref<Awaited<ReturnType<typeof confirmHandoff>>['data']['handoff'] | null>(null)
const handoffBlock = ref<{ message: string; todo?: { todo_owner: string; collection_status: string } } | null>(null)

async function refreshDeploy() {
  const res = await getDeployStatus()
  if (res.data) deploy.value = res.data
}

async function refreshList() {
  const res = await listCredentials()
  if (res.data?.ok) credentials.value = res.data.items
}

async function switchRelease(release: 'transition' | 'static') {
  deployBusy.value = true
  try {
    const res = await switchDeploy(release, '页面操作', `凭据工作台切换发布形态 → ${release}`)
    if (res.data) deploy.value = res.data as DeployStatus
  } finally {
    deployBusy.value = false
  }
}

async function submitIssue() {
  issueBusy.value = true
  issueMessage.value = ''
  try {
    const res = await issueCredential({
      station_key: issueStationKey.value.trim(),
      duty_officer: issueOfficer.value.trim(),
      shift_date: issueDate.value,
    })
    if (res.data?.ok && res.data.credential) {
      issueOk.value = true
      issueMessage.value = `已签发，送件号 ${res.data.credential.delivery_no}（上传前生成），正在打开…`
      await refreshList()
      await router.push({ name: 'sampling-credential', params: { deliveryNo: res.data.credential.delivery_no } })
    } else {
      issueOk.value = false
      issueMessage.value = res.data?.message ?? `签发失败（HTTP ${res.status}）`
    }
  } catch (error) {
    issueOk.value = false
    issueMessage.value = error instanceof Error ? error.message : '签发失败'
  } finally {
    issueBusy.value = false
  }
}

async function openDelivery(no: string) {
  loading.value = true
  try {
    const res = await getCredential(no)
    if (res.data?.ok && res.data.credential) {
      cred.value = res.data.credential
      const c = res.data.credential
      formValues.value['监测站点'] = c.station_name
      submitHandler.value = c.current_handler || c.duty_officer || ''
      handoffConfirmer.value = c.duty_officer || ''
      claimHandler.value = c.successor || ''
      if (c.status === '已交班') {
        handoffView.value = {
          shift_id: c.shift?.shift_id ?? '',
          station_key: c.station_key,
          station_name: c.station_name,
          delivery_no: c.delivery_no,
          closed: true,
          collection_status: c.shift?.collection_status ?? '已交班',
          confirmed_by: c.shift?.confirmed_by ?? '',
          confirmed_at: c.shift?.confirmed_at ?? '',
          current_handler: c.current_handler,
          adopted_reading: c.adopted_reading,
          quality_entry_id: c.quality_entry_id ?? 0,
        }
      }
    } else {
      cred.value = null
    }
  } finally {
    loading.value = false
  }
}

async function doClaim() {
  if (!cred.value) return
  claimBusy.value = true
  claimMessage.value = ''
  try {
    const res = await claimCredential(cred.value.delivery_no, claimHandler.value.trim(), claimRole.value)
    claimOk.value = res.data?.ok === true
    claimMessage.value = res.data?.message ?? `接办请求失败（HTTP ${res.status}）`
    if (res.data?.credential) cred.value = res.data.credential
    else await openDelivery(cred.value.delivery_no)
  } catch (error) {
    claimOk.value = false
    claimMessage.value = error instanceof Error ? error.message : '接办失败'
  } finally {
    claimBusy.value = false
  }
}

async function doSubmit() {
  if (!cred.value) return
  submitBusy.value = true
  submitBanner.value = null
  try {
    const res = await submitCredentialReport(cred.value.delivery_no, {
      handler: submitHandler.value.trim(),
      values: { ...formValues.value },
    })
    const d = res.data
    if (d?.ok && d.outcome === 'accepted') {
      submitBanner.value = {
        tone: 'ok',
        title: '本端提交完成原办理（首次入账）',
        message: d.message ?? '',
      }
    } else if (d?.ok && d.deduplicated) {
      submitBanner.value = {
        tone: 'warn',
        title: '送件号已入账，本次提交被幂等去重',
        message: d.message ?? '',
      }
    } else {
      submitBanner.value = {
        tone: 'err',
        title: '提交未入账',
        message: d?.message ?? `提交失败（HTTP ${res.status}）`,
      }
    }
    await openDelivery(cred.value.delivery_no)
  } catch (error) {
    submitBanner.value = {
      tone: 'err',
      title: '请求未送达',
      message: error instanceof Error ? error.message : '提交失败',
    }
  } finally {
    submitBusy.value = false
  }
}

async function doHandoff() {
  if (!cred.value) return
  handoffBusy.value = true
  handoffBlock.value = null
  handoffView.value = null
  try {
    const res = await confirmHandoff(cred.value.delivery_no, handoffConfirmer.value.trim())
    if (res.data?.ok && res.data.handoff) {
      handoffView.value = res.data.handoff
      await openDelivery(cred.value.delivery_no)
    } else {
      handoffBlock.value = {
        message: res.data?.message ?? `确认失败（HTTP ${res.status}）`,
        todo: res.data?.todo,
      }
    }
  } catch (error) {
    handoffBlock.value = { message: error instanceof Error ? error.message : '交班确认失败' }
  } finally {
    handoffBusy.value = false
  }
}

function prettyJson(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
}

function outcomeLabel(outcome: string): string {
  return {
    accepted: '已入账',
    deduplicated: '去重未建账',
    rejected: '校验拒绝',
    interrupted_before_response: '回包前中断',
  }[outcome] ?? outcome
}

function sourceLabel(source: string): string {
  return {
    'old-dev': '旧页·开发代理',
    static: '静态版·同源',
    direct: '直连接口',
  }[source] ?? source
}

function eventKindLabel(kind: string): string {
  return {
    issued: '凭据签发',
    claimed: '接办声明',
    recovery_conflict: '恢复权限冲突',
    upload_interrupted: '首次上传中断',
    submit_rejected: '提交被拒',
    duplicate_submission: '竞争提交去重',
    record_posted: '水质记录入账',
    handoff_blocked: '交班门禁拦截',
    handoff_confirmed: '交班确认完成',
  }[kind] ?? kind
}

onMounted(async () => {
  await Promise.all([refreshDeploy(), refreshList()])
  if (deliveryNo.value) await openDelivery(deliveryNo.value)
})
</script>

<style scoped>
.sampling-page { display: flex; flex-direction: column; gap: 14px; }
.mode-badge { font-size: 12px; padding: 6px 12px; border-radius: 999px; border: 1px solid; white-space: nowrap; }
.mode-badge.old-dev { background: #fff4e5; border-color: #ffc069; color: #ad4e00; }
.mode-badge.static { background: #e6f4ea; border-color: #7bc493; color: #1e6b3a; }
.deploy-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
  background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px; }
.deploy-current { display: flex; align-items: center; gap: 10px; font-size: 13px; }
.deploy-label { color: var(--muted); }
.deploy-current strong { font-size: 16px; color: #175849; text-transform: uppercase; letter-spacing: .5px; }
.deploy-hint { color: var(--muted); font-size: 12px; }
.deploy-actions { display: flex; gap: 8px; }
.card { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 16px; }
.card h3 { margin: 0 0 8px; font-size: 15px; color: #173c32; }
.card-hint { margin: 0 0 10px; font-size: 12px; color: var(--muted); line-height: 1.6; }
.issue-grid { display: grid; grid-template-columns: minmax(320px, 420px) 1fr; gap: 14px; align-items: start; }
.issue-form { display: flex; flex-direction: column; gap: 10px; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.field em { color: #c0392b; font-style: normal; margin-left: 2px; }
.field input, .claim-row input, .claim-row select { padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
.inline-msg { margin: 4px 0 0; font-size: 13px; padding: 8px 10px; border-radius: 6px; }
.inline-msg.ok { background: #ecfdf3; color: #067647; }
.inline-msg.err { background: #fef3f2; color: #b42318; }
.mini-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.mini-table th, .mini-table td { border-bottom: 1px solid #eef2f0; padding: 8px; text-align: left; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.loading-card, .error-card { text-align: center; color: var(--muted); padding: 40px; display: flex; flex-direction: column; gap: 12px; align-items: center; }
.cred-workspace { display: flex; flex-direction: column; gap: 14px; }
.cred-head-card { border-left: 4px solid #1f6feb; }
.cred-title-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.delivery-no { font-size: 20px; font-weight: 700; color: #1a5276; margin: 4px 0 0; letter-spacing: .5px; }
.tag { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #eef2f0; color: #50665e; border: 1px solid var(--border); white-space: nowrap; }
.tag.big { font-size: 13px; padding: 4px 14px; }
.tag[data-status='已入账'] { background: #e8f8f0; color: #1e6b3a; border-color: #7bc493; }
.tag[data-status='已交班'] { background: #e8f4fd; color: #155e9e; border-color: #9cc8ee; }
.tag[data-status='补接中'] { background: #fff4e5; color: #ad4e00; border-color: #ffc069; }
.tag[data-outcome='accepted'] { background: #e8f8f0; color: #1e6b3a; }
.tag[data-outcome='deduplicated'] { background: #fff4e5; color: #ad4e00; }
.tag[data-outcome='interrupted_before_response'] { background: #fef3f2; color: #b42318; }
.tag[data-outcome='rejected'] { background: #fef3f2; color: #b42318; }
.cred-meta { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 20px; margin: 14px 0; }
.cred-meta div { display: flex; gap: 8px; font-size: 13px; }
.cred-meta dt { color: var(--muted); flex: 0 0 96px; }
.cred-meta dd { margin: 0; }
.muted { color: var(--muted); }
.cred-nav { display: flex; gap: 8px; }
.cred-columns { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(320px, 1fr); gap: 14px; align-items: start; }
.cred-main { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.cred-side { min-width: 0; }
.claim-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.claim-row input { flex: 1; min-width: 200px; }
.claim-row select { min-width: 120px; }
.report-form { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 12px; }
.report-form .span-2 { grid-column: 1 / -1; }
.source-chip { font-size: 11px; font-weight: 400; padding: 2px 8px; border-radius: 999px; margin-left: 8px; vertical-align: middle; }
.source-chip.old-dev { background: #fff4e5; color: #ad4e00; }
.source-chip.static { background: #e6f4ea; color: #1e6b3a; }
.form-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.form-hint { font-size: 12px; color: var(--muted); }
.inline-banner { margin-top: 12px; border-radius: 8px; padding: 10px 12px; font-size: 13px; }
.inline-banner p { margin: 4px 0 0; line-height: 1.6; }
.inline-banner.ok { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; }
.inline-banner.warn { background: #fffaeb; border: 1px solid #fedf89; color: #b54708; }
.inline-banner.err { background: #fef3f2; border: 1px solid #fecdca; color: #b42318; }
.todo-line { margin: 6px 0 0 !important; }
.shift-line { margin: 10px 0 0; font-size: 12px; color: var(--muted); }
.audit-card h4 { margin: 14px 0 6px; font-size: 13px; color: #173c32; border-top: 1px dashed var(--border); padding-top: 12px; }
.attempt-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.attempt { border: 1px solid var(--border); border-radius: 8px; padding: 10px; background: #fbfdfc; }
.attempt[data-outcome='interrupted_before_response'] { border-color: #fecdca; background: #fff7f6; }
.attempt-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.seq { font-weight: 700; color: #175849; }
.attempt-source { color: #155e9e; background: #e8f4fd; padding: 1px 6px; border-radius: 4px; }
.attempt-time { color: var(--muted); margin-left: auto; }
.attempt-meta { font-size: 12px; color: #445; margin: 6px 0; }
.attempt details { margin-top: 4px; }
.attempt summary { cursor: pointer; font-size: 12px; color: #1f6feb; }
.raw-json { background: #1e293b; color: #d7e3f4; border-radius: 6px; padding: 8px; font-size: 11px;
  max-height: 220px; overflow: auto; margin: 6px 0 0; white-space: pre-wrap; word-break: break-all; }
.attempt-note { font-size: 12px; color: #b54708; margin: 6px 0 0; }
.event-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; font-size: 12px; }
.event-list li { display: flex; gap: 8px; align-items: baseline; padding: 4px 0; border-bottom: 1px dotted #eef2f0; }
.event-time { color: var(--muted); font-family: ui-monospace, monospace; font-size: 11px; }
.event-kind { color: #175849; font-weight: 600; }
.event-actor { color: #50665e; margin-left: auto; }
@media (max-width: 1100px) {
  .issue-grid, .cred-columns { grid-template-columns: 1fr; }
  .report-form { grid-template-columns: 1fr; }
}
</style>
