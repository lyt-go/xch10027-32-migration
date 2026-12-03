<template>
  <section class="handoff-panel" data-testid="handoff-panel" :data-state="state">
    <div class="handoff-head">
      <div>
        <h3 class="dash-title">采样交班确认 · 采样报送凭据</h3>
        <p class="handoff-desc">
          交班人凭凭据中的送件号确认本站当班采集已完成。仅当凭据里那条水质记录已入账才会结班；
          换端补写期间待办指向实际接手人，一次上报成功提示不算采完。
        </p>
      </div>
      <RouterLink class="btn ghost" to="/sampling">打开凭据工作台</RouterLink>
    </div>

    <form class="handoff-form" @submit.prevent="confirm">
      <label class="hf-field">
        <span>送件号</span>
        <input
          v-model="deliveryNo"
          data-testid="handoff-delivery-no"
          placeholder="例如 SJ-ST8-20261203-9F3A"
          :disabled="submitting"
        />
      </label>
      <label class="hf-field hf-person">
        <span>交班人</span>
        <input
          v-model="confirmer"
          data-testid="handoff-confirmer"
          placeholder="交班人姓名"
          :disabled="submitting"
        />
      </label>
      <button class="btn primary" data-testid="handoff-submit" type="submit" :disabled="submitting">
        {{ submitting ? '确认中…' : '确认本班采集完成' }}
      </button>
    </form>

    <div v-if="errorMessage" class="handoff-result blocked" data-testid="handoff-error">
      <strong>不能确认交班</strong>
      <p>{{ errorMessage }}</p>
      <p v-if="todo" class="todo-line">
        交班待办 → 实际接手人：<strong data-testid="handoff-todo-owner">{{ todo.todo_owner }}</strong>
        （{{ todo.collection_status }}）
      </p>
    </div>

    <div v-else-if="handoff" class="handoff-result closed" data-testid="handoff-success">
      <strong>当班采集已结掉</strong>
      <dl class="handoff-grid">
        <dt>站点</dt><dd>{{ handoff.station_name }}（{{ handoff.station_key }}）</dd>
        <dt>送件号</dt><dd class="mono">{{ handoff.delivery_no }}</dd>
        <dt>当班状态</dt><dd>{{ handoff.collection_status }}</dd>
        <dt>交班人</dt><dd>{{ handoff.confirmed_by }}</dd>
        <dt>当前办理人</dt>
        <dd data-testid="handoff-current-handler">{{ handoff.current_handler }}</dd>
        <dt>实际采用读数</dt>
        <dd data-testid="handoff-adopted-reading"><strong>{{ handoff.adopted_reading }}</strong></dd>
        <dt>水质记录</dt><dd>#{{ handoff.quality_entry_id }}</dd>
        <dt>确认时间</dt><dd>{{ handoff.confirmed_at }}</dd>
      </dl>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { confirmHandoff } from '@/api/sampling'

const deliveryNo = ref('')
const confirmer = ref('沈值（交班人）')
const submitting = ref(false)
const errorMessage = ref('')
const todo = ref<{ todo_owner: string; collection_status: string } | null>(null)
type HandoffView = NonNullable<NonNullable<Awaited<ReturnType<typeof confirmHandoff>>>['data']['handoff']>
const handoff = ref<HandoffView | null>(null)
const state = ref<'idle' | 'blocked' | 'closed'>('idle')

async function confirm() {
  errorMessage.value = ''
  todo.value = null
  handoff.value = null
  if (!deliveryNo.value.trim()) {
    errorMessage.value = '请填写凭据中的送件号'
    state.value = 'blocked'
    return
  }
  submitting.value = true
  try {
    const res = await confirmHandoff(deliveryNo.value.trim(), confirmer.value.trim())
    if (res.data?.ok && res.data.handoff) {
      handoff.value = res.data.handoff
      state.value = 'closed'
    } else {
      errorMessage.value = res.data?.message ?? `确认失败（HTTP ${res.status}）`
      todo.value = res.data?.todo ?? null
      state.value = 'blocked'
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班确认请求失败'
    state.value = 'blocked'
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.handoff-panel {
  background: #fff;
  border: 1px solid #bdd7ee;
  border-left: 4px solid #1f6feb;
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.handoff-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.handoff-desc { margin: 4px 0 0; font-size: 12px; color: #5b6b7a; line-height: 1.6; max-width: 760px; }
.handoff-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin-top: 12px; }
.hf-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #5b6b7a; }
.hf-field input { min-width: 280px; padding: 8px 10px; border: 1px solid #d8dee6; border-radius: 6px; font-size: 13px; }
.hf-person input { min-width: 180px; }
.handoff-result { margin-top: 12px; border-radius: 8px; padding: 12px 14px; font-size: 13px; }
.handoff-result.blocked { background: #fef3f2; border: 1px solid #fecdca; color: #b42318; }
.handoff-result.closed { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; }
.handoff-result p { margin: 6px 0 0; line-height: 1.6; }
.todo-line { font-size: 13px; }
.handoff-grid { display: grid; grid-template-columns: 110px 1fr; gap: 4px 12px; margin: 8px 0 0; }
.handoff-grid dt { color: #5b6b7a; font-size: 12px; }
.handoff-grid dd { margin: 0; font-size: 13px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.dash-title { margin: 0; font-size: 15px; color: #1a5276; }
</style>
