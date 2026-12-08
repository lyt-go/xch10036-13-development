/** 批量部署办理工作流接口封装：办理单受理、补证、纠偏、待校验与追溯。 */
import { request } from './client'

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const payload = await response.json()
  if (!response.ok || payload.ok === false) {
    throw new Error(payload.message || `接口返回 ${response.status}`)
  }
  return payload as T
}

function post<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return call<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

/** 生成稳定的幂等键，回包中断后同一操作重试只生效一次。 */
export function requestKey(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

export type Decision = { item_id: number; decision: 'accept' | 'reject'; reason?: string }

export const workflowApi = {
  tickets: () => call<{ items: WorkflowTicket[] }>('/api/workflow/tickets'),
  ticket: (id: number) => call<WorkflowTicket>(`/api/workflow/tickets/${id}`),
  accept: (id: number, decisions: Decision[], key: string) =>
    post<WorkflowMessage>(`/api/workflow/tickets/${id}/accept`, { decisions, request_key: key }),
  pending: (bridgeName?: string) =>
    call<{ items: PendingView[] }>(
      `/api/workflow/pending${bridgeName ? `?bridge_name=${encodeURIComponent(bridgeName)}` : ''}`,
    ),
  reopen: (receiptId: number) =>
    call<ReopenView>(`/api/workflow/receipts/${receiptId}/reopen`),
  serialCheck: (eventId: number, serialNo: string, key: string, operator?: string) =>
    post<WorkflowMessage>(`/api/workflow/events/${eventId}/serial-check`, {
      serial_no: serialNo,
      operator,
      request_key: key,
    }),
  correct: (eventId: number, position: string, key: string, operator?: string) =>
    post<WorkflowMessage>(`/api/workflow/events/${eventId}/correct-position`, {
      corrected_position: position,
      operator,
      request_key: key,
    }),
  countersign: (pendingId: number, role: string, name: string, key: string) =>
    post<WorkflowMessage>(`/api/workflow/pending/${pendingId}/countersign`, {
      role,
      name,
      request_key: key,
    }),
  confirmStrain: (pendingId: number, value: string, operator: string, key: string) =>
    post<StrainConfirmResponse>(`/api/workflow/pending/${pendingId}/strain-confirm`, {
      reading_value: value,
      operator,
      request_key: key,
    }),
  supplement: (itemId: number, evidence: EvidenceInput[], key: string) =>
    post<WorkflowMessage>(`/api/workflow/items/${itemId}/supplement`, {
      evidence,
      request_key: key,
    }),
  results: () => call<{ items: VerifyResult[] }>('/api/workflow/results'),
  trace: (deviceNo: string) =>
    call<DeviceTrace>(`/api/workflow/devices/${encodeURIComponent(deviceNo)}/trace`),
  constants: () => call<WorkflowConstants>('/api/workflow/constants'),
}

export type WorkflowMessage = {
  ok: boolean
  message: string
  replayed?: boolean
  [key: string]: unknown
}

export type Evidence = {
  evidence_no: string
  type: string
  bridge_name: string
  position: string
  valid: boolean
  issue: string
  actual_serial?: string
}

export type TicketItem = {
  id: number
  ticket_id: number
  line_no: number
  device_no: string
  device_type: string
  bridge_name: string
  intended_position: string
  status: string
  old_receipt_id: number | null
  evidence: Evidence[]
  reject_reasons: string[]
  install_id: number | null
  sensor_id: number | null
  pending_ids: number[]
  event_id: number | null
}

export type WorkflowTicket = {
  id: number
  ticket_no: string
  bridge_name: string
  status: string
  submitter: string
  created_at: string
  item_ids: number[]
  remark: string
  items: TicketItem[]
}

export type PendingView = {
  pending_id: number
  device_no: string
  bridge_name: string
  ticket_item_id: number
  receipt_id: number
  event_id: number
  install_id: number
  leg: string
  position: string
  status: string
  required_countersigners: string[]
  signatures: { role: string; name: string; scope: string; point_scope: string; signed_at: string }[]
  can_submit: boolean
  blocking_reasons: string[]
  last_result_id: number | null
  event?: { id: number; event_no: string; status: string; conflict: boolean }
  receipt?: { id: number; receipt_no: string; position: string }
}

export type ReopenView = {
  ok: boolean
  message: string
  can_submit: boolean
  missing_countersigners: string[]
  receipt: { id: number; receipt_no: string; position: string; status: string }
  legs: PendingView[]
}

export type VerifyResult = {
  id: number
  result_no: string
  device_no: string
  bridge_name: string
  event_id: number
  pending_id: number
  leg: string
  position: string
  install_no: string
  outcome: string
  reading_value: string
  required_countersigners: string[]
  operator: string
  confirmed_at: string
}

export type EvidenceInput = {
  evidence_no?: string
  type: string
  bridge_name: string
  position: string
  valid: boolean
  issue?: string
}

export type DeviceTrace = {
  device_no: string
  installs: { id: number; install_no: string; position: string; serial_no: string; superseded_by: number | null; sensor_id: number | null }[]
  receipts: { id: number; receipt_no: string; position: string; correction_of: number | null }[]
  readings: { id: number; reading_no: string; install_id: number; value: string; status: string }[]
  events: { id: number; event_no: string; status: string; conflict: boolean; legs: { leg: string; position: string; receipt_id: number; install_id: number }[] }[]
  pendings: PendingView[]
  results: VerifyResult[]
  timeline: { at: string; type: string; [key: string]: unknown }[]
}

export type WorkflowConstants = {
  engineer: string
  reviewer: string
  registrar: string
  valid_evidence_types: string[]
}

type StrainConfirmResponse = WorkflowMessage & {
  result: VerifyResult
}
