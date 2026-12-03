/** 采样报送凭据 / 交班确认 / 发布切换接口封装。
 *
 * 所有路径都以相对 /api 开头：
 * - Vite 开发（过渡版，5173）由 dev proxy 同源转发到 FastAPI；
 * - 静态发布（构建产物由 FastAPI 托管）与接口同源，直接可用。
 */
import { request } from './client'

/** 当前前端运行形态：dev 即仍跑在开发代理上的过渡版；生产构建即静态发布版。 */
export const DEPLOY_SOURCE: 'old-dev' | 'static' = import.meta.env.DEV ? 'old-dev' : 'static'
export const DEPLOY_MODE_LABEL = import.meta.env.DEV
  ? '过渡版 · Vite 开发代理（旧入口 5173）'
  : '静态发布版 · 同源 /api（构建产物）'

export type DeployRelease = 'transition' | 'static'

export type CredentialAttempt = {
  id: number
  delivery_no: string
  seq: number
  source: string
  handler: string
  raw_payload: string
  outcome: 'accepted' | 'deduplicated' | 'rejected' | 'interrupted_before_response' | string
  response_status: number | null
  response_body: string
  quality_entry_id: number | null
  note: string
  created_at: string
}

export type CredentialEvent = {
  id: number
  delivery_no: string
  station_key: string
  kind: string
  actor: string
  role: string
  detail: Record<string, unknown>
  created_at: string
}

export type ShiftState = {
  shift_id: string
  station_key: string
  station_name: string
  shift_date: string
  duty_officer: string
  current_handler: string
  todo_owner: string
  collection_status: '采集中' | '采集已入账' | '已交班' | string
  delivery_no: string
  quality_entry_id: number | null
  adopted_reading: string
  confirmed_by: string
  confirmed_at: string | null
  created_at: string
  updated_at: string
}

export type SamplingCredential = {
  delivery_no: string
  station_key: string
  station_code: string
  station_name: string
  duty_officer: string
  successor: string
  current_handler: string
  status: '已签发' | '补接中' | '已入账' | '已交班' | string
  issued_via: string
  shift_id: string
  shift_date: string
  template: Record<string, string>
  quality_entry_id: number | null
  adopted_reading: string
  claimed_at: string | null
  created_at: string
  updated_at: string
  attempts: CredentialAttempt[]
  events: CredentialEvent[]
  shift: ShiftState | null
}

export type DeployStatus = {
  ok: boolean
  current_release: DeployRelease | string
  releases: string[]
  static_served_same_origin: boolean
  events: Array<{ id: number; release: string; actor: string; note: string; created_at: string }>
  credential_count: number
  station_st8_credential: {
    delivery_no: string
    status: string
    current_handler: string
    adopted_reading: string
    quality_entry_id: number | null
  } | null
  server_time: string
}

export type ApiEnvelope<T> = { ok: boolean; status: number; data: T }

async function call<T>(path: string, init?: RequestInit): Promise<ApiEnvelope<T>> {
  const response = await request(path, init)
  let data: unknown = null
  try {
    data = await response.json()
  } catch {
    data = null
  }
  return { ok: response.ok, status: response.status, data: data as T }
}

function postJson<T>(path: string, body: Record<string, unknown>): Promise<ApiEnvelope<T>> {
  return call<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export function getDeployStatus(): Promise<ApiEnvelope<DeployStatus>> {
  return call<DeployStatus>('/api/sampling/deploy/status')
}

export function switchDeploy(release: DeployRelease, actor: string, note: string) {
  return postJson<DeployStatus & { message?: string }>('/api/sampling/deploy/switch', {
    release,
    actor,
    note,
  })
}

export function listCredentials(stationKey?: string) {
  const query = stationKey ? `?station_key=${encodeURIComponent(stationKey)}` : ''
  return call<{ ok: boolean; items: SamplingCredential[]; total: number }>(
    `/api/sampling/credentials${query}`,
  )
}

export function issueCredential(body: {
  station_key: string
  duty_officer?: string
  shift_date?: string
  issued_via?: string
  station_name?: string
  template?: Record<string, string>
  note?: string
}) {
  return postJson<{ ok: boolean; message: string; credential: SamplingCredential }>(
    '/api/sampling/credentials',
    { issued_via: DEPLOY_SOURCE, ...body },
  )
}

export function getCredential(deliveryNo: string) {
  return call<{ ok: boolean; credential: SamplingCredential }>(
    `/api/sampling/credentials/${encodeURIComponent(deliveryNo)}`,
  )
}

export function claimCredential(deliveryNo: string, handler: string, role: 'successor' | 'duty' = 'successor') {
  return postJson<{
    ok: boolean
    code?: string
    message: string
    current_handler?: string
    credential?: SamplingCredential
  }>(`/api/sampling/credentials/${encodeURIComponent(deliveryNo)}/claim`, { handler, role })
}

export type SubmitReportBody = {
  handler: string
  values: Record<string, string>
  source?: 'old-dev' | 'static'
}

export function submitCredentialReport(deliveryNo: string, body: SubmitReportBody) {
  return postJson<{
    ok: boolean
    deduplicated?: boolean
    outcome?: string
    message: string
    delivery_no?: string
    adopted_reading?: string
    proposed_reading?: string
    entry?: Record<string, unknown> | null
    credential?: SamplingCredential
  }>(`/api/sampling/credentials/${encodeURIComponent(deliveryNo)}/submit`, {
    source: DEPLOY_SOURCE,
    ...body,
  })
}

export function confirmHandoff(deliveryNo: string, confirmer: string, note?: string) {
  return postJson<{
    ok: boolean
    code?: string
    message: string
    already_confirmed?: boolean
    todo?: {
      station_key: string
      station_name: string
      delivery_no: string
      collection_status: string
      todo_owner: string
      reason: string
    }
    handoff?: {
      shift_id: string
      station_key: string
      station_name: string
      delivery_no: string
      closed: boolean
      collection_status: string
      confirmed_by: string
      confirmed_at: string
      current_handler: string
      adopted_reading: string
      quality_entry_id: number
      water_row?: Record<string, unknown>
    }
  }>(`/api/sampling/credentials/${encodeURIComponent(deliveryNo)}/handoff-confirm`, {
    confirmer,
    note: note ?? '',
  })
}
