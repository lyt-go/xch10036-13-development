<template>
  <section class="page workflow-page" data-testid="workflow-page">
    <header class="page-head">
      <div>
        <h2>批量部署办理</h2>
        <p class="page-desc">
          按桥分组送交的传感器批量办理单：逐项核对本桥安装依据，受理设备进入应变待校验清单；
          证据冲突设备走同次校验事件的位置更正与补签流程。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="wf-refresh" @click="reload">刷新数据</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-banner" data-testid="wf-error">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-banner" data-testid="wf-info">{{ infoMessage }}</p>

    <!-- ===================== 1. 办理单受理 ===================== -->
    <article class="wf-card" data-testid="wf-tickets">
      <h3>① 按桥分组办理单</h3>
      <div v-for="ticket in tickets" :key="ticket.id" class="ticket-block" :data-testid="`ticket-${ticket.id}`">
        <div class="ticket-head">
          <div>
            <strong>{{ ticket.ticket_no }}</strong>
            <span class="bridge-tag">{{ ticket.bridge_name }}</span>
            <span class="status-tag" :data-status="ticket.status">{{ ticket.status }}</span>
          </div>
          <div class="ticket-meta">送交：{{ ticket.submitter }} ｜ {{ ticket.created_at }}</div>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>行次</th><th>设备编号</th><th>类型</th><th>申报点位</th><th>安装依据核验</th><th>状态</th><th>受理决定</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in ticket.items" :key="item.id" :data-testid="`ticket-item-${item.id}`">
              <td>{{ item.line_no }}</td>
              <td>{{ item.device_no }}</td>
              <td>{{ item.device_type }}</td>
              <td>{{ item.intended_position }}</td>
              <td>
                <ul class="evidence-list">
                  <li v-for="ev in item.evidence" :key="ev.evidence_no" :class="{ invalid: !ev.valid }">
                    <span class="ev-type">{{ ev.type }}</span>
                    <span>{{ ev.bridge_name }} / {{ ev.position }}</span>
                    <em v-if="ev.issue" class="ev-issue">⚠ {{ ev.issue }}</em>
                  </li>
                </ul>
              </td>
              <td>
                <span class="status-tag" :data-status="item.status">{{ item.status }}</span>
                <div v-for="reason in item.reject_reasons" :key="reason" class="reject-reason">{{ reason }}</div>
              </td>
              <td class="row-actions">
                <template v-if="item.status === '待受理'">
                  <button class="link" type="button" :data-testid="`decide-accept-${item.id}`"
                          @click="setDecision(ticket.id, item.id, 'accept')">受理</button>
                  <button class="link danger" type="button" :data-testid="`decide-reject-${item.id}`"
                          @click="setDecision(ticket.id, item.id, 'reject')">退回补证</button>
                </template>
                <button v-if="item.status === '待补证' || item.status === '已退回'" class="link" type="button"
                        :data-testid="`open-supplement-${item.id}`" @click="openSupplement(item)">补证回复</button>
                <span v-else class="muted">已决定：{{ item.status }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="decisionsFor(ticket.id).length" class="decision-bar">
          <span>已选 {{ decisionsFor(ticket.id).length }} 项</span>
          <button class="btn primary" type="button" :data-testid="`submit-accept-${ticket.id}`"
                  :disabled="busy" @click="submitAccept(ticket.id)">
            提交受理（逐项核对本桥依据）
          </button>
          <button class="btn ghost" type="button" @click="clearDecisions(ticket.id)">清空</button>
        </div>
      </div>
    </article>

    <!-- ===================== 2. 应变待校验清单 ===================== -->
    <article class="wf-card" data-testid="wf-pending">
      <h3>② 应变待校验清单（已关联具体设备的部署结果）</h3>
      <p class="hint">重开回执可核对本次校验能否提交、需要谁补签；点击确认会生成带编号、可追查的受理/待补核结果。</p>
      <table class="data-table">
        <thead>
          <tr>
            <th>待校验编号</th><th>设备</th><th>桥梁</th><th>校验腿/点位</th><th>状态</th>
            <th>待补签</th><th>已有签认</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in pendingRows" :key="row.pending_id" :data-testid="`pending-${row.pending_id}`">
            <td>{{ pendingNo(row.pending_id) }}</td>
            <td>{{ row.device_no }}</td>
            <td>{{ row.bridge_name }}</td>
            <td>
              <span class="leg-tag" :data-leg="row.leg">{{ row.leg }}</span>
              {{ row.position }}
            </td>
            <td><span class="status-tag" :data-status="row.status">{{ row.status }}</span></td>
            <td>
              <span v-if="row.required_countersigners.length" class="need-sign">
                {{ row.required_countersigners.join('、') }}
              </span>
              <span v-else class="muted">无</span>
            </td>
            <td>
              <span v-for="sig in row.signatures" :key="sig.name + sig.signed_at" class="sig-chip">
                {{ sig.role }}·{{ sig.name }}
              </span>
              <span v-if="!row.signatures.length" class="muted">—</span>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`reopen-${row.pending_id}`"
                      @click="reopen(row.receipt_id)">重开回执核对</button>
              <button class="link" type="button" :data-testid="`countersign-${row.pending_id}`"
                      v-if="row.required_countersigners.length"
                      @click="openCountersign(row)">补签</button>
              <button class="link primary" type="button" :data-testid="`confirm-${row.pending_id}`"
                      @click="openConfirm(row)">应变校验确认</button>
            </td>
          </tr>
          <tr v-if="!pendingRows.length">
            <td colspan="8" class="empty-state">暂无待校验项，请先受理办理单</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- ===================== 3. 校验结果（可追查） ===================== -->
    <article class="wf-card" data-testid="wf-results">
      <h3>③ 校验结果台账（受理 / 待补核，均可追查）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>结果编号</th><th>设备</th><th>校验腿/点位</th><th>安装实例</th>
            <th>读数</th><th>结果</th><th>待补签</th><th>操作人/时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in results" :key="r.id" :data-testid="`result-${r.id}`">
            <td class="mono">{{ r.result_no }}</td>
            <td>{{ r.device_no }}</td>
            <td>{{ r.leg }} / {{ r.position }}</td>
            <td class="mono">{{ r.install_no }}</td>
            <td>{{ r.reading_value }}</td>
            <td><span class="status-tag" :data-status="r.outcome">{{ r.outcome }}</span></td>
            <td>{{ r.required_countersigners.join('、') || '—' }}</td>
            <td>{{ r.operator }} / {{ r.confirmed_at }}</td>
          </tr>
          <tr v-if="!results.length">
            <td colspan="8" class="empty-state">暂无校验结果</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- ===================== 4. 设备追溯 ===================== -->
    <article class="wf-card" data-testid="wf-trace">
      <h3>④ 设备接续与读数归属追溯</h3>
      <div class="trace-bar">
        <input v-model="traceDeviceNo" data-testid="trace-input" placeholder="输入设备编号，如 SENS-A1" />
        <button class="btn primary" type="button" data-testid="trace-btn" :disabled="busy" @click="doTrace">追溯</button>
      </div>
      <div v-if="trace" data-testid="trace-device" class="trace-body">
        <p class="hint">
          安装实例 {{ trace.installs.length }} 个 ｜ 回执 {{ trace.receipts.length }} 张 ｜
          读数 {{ trace.readings.length }} 条 ｜ 校验事件 {{ trace.events.length }} 次
        </p>
        <table class="data-table">
          <thead><tr><th>时间</th><th>类型</th><th>关键信息</th></tr></thead>
          <tbody>
            <tr v-for="(item, idx) in trace.timeline" :key="idx" :data-testid="`trace-line-${idx}`">
              <td class="mono">{{ item.at }}</td>
              <td><span class="leg-tag" :data-leg="item.type">{{ item.type }}</span></td>
              <td>{{ describeTimeline(item) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>

    <!-- ===================== 弹窗：补证回复 ===================== -->
    <div v-if="supplementTarget" class="modal-backdrop" data-testid="supplement-modal">
      <form class="modal" @submit.prevent="submitSupplement">
        <h3>补证回复 — {{ supplementTarget.device_no }}</h3>
        <p class="hint">缺测点证明不能作为本桥安装依据；请补充归属「{{ supplementTarget.bridge_name }}」的有效安装回执。</p>
        <label class="create-field"><span>证据类型</span>
          <select v-model="supplementForm.type" data-testid="supplement-type">
            <option v-for="t in constants?.valid_evidence_types" :key="t" :value="t">{{ t }}</option>
          </select>
        </label>
        <label class="create-field"><span>归属桥梁</span>
          <input v-model="supplementForm.bridge_name" data-testid="supplement-bridge" required />
        </label>
        <label class="create-field"><span>点位</span>
          <input v-model="supplementForm.position" data-testid="supplement-position" required />
        </label>
        <label class="create-field"><span>说明（可空）</span>
          <input v-model="supplementForm.issue" data-testid="supplement-issue" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="supplementTarget = null">取消</button>
          <button class="btn primary" type="submit" data-testid="supplement-submit" :disabled="busy">
            提交补证（中断重试不重复部署）
          </button>
        </div>
      </form>
    </div>

    <!-- ===================== 弹窗：序列号校核 / 位置更正 ===================== -->
    <div v-if="correctTarget" class="modal-backdrop" data-testid="correct-modal">
      <form class="modal" @submit.prevent="submitCorrect">
        <h3>证据冲突纠偏 — {{ correctTarget.device_no }}</h3>
        <p class="hint">
          原工程师先提交设备实际序列号校核；登记方确认后生成更正安装实例与新点位待校验项，
          新旧点位同属一次校验事件，旧点位签认不会沿用到新点位。
        </p>
        <label class="create-field"><span>实际序列号（原工程师）</span>
          <input v-model="correctForm.serialNo" data-testid="correct-serial" required />
        </label>
        <label class="create-field"><span>更正后点位（登记方）</span>
          <input v-model="correctForm.position" data-testid="correct-position" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="correctTarget = null">取消</button>
          <button class="btn" type="button" data-testid="correct-serial-btn" :disabled="busy"
                  @click="submitSerialOnly">仅提交序列号校核</button>
          <button class="btn primary" type="submit" data-testid="correct-submit" :disabled="busy">
            提交校核并由登记方确认更正
          </button>
        </div>
      </form>
    </div>

    <!-- ===================== 弹窗：补签 ===================== -->
    <div v-if="countersignTarget" class="modal-backdrop" data-testid="countersign-modal">
      <form class="modal" @submit.prevent="submitCountersign">
        <h3>补签 — {{ countersignTarget.device_no }}（{{ countersignTarget.position }}）</h3>
        <p class="hint">仅允许补签名单内角色就当前点位签认：{{ countersignTarget.required_countersigners.join('、') }}</p>
        <label class="create-field"><span>补签角色</span>
          <select v-model="countersignForm.role" data-testid="countersign-role">
            <option v-for="role in countersignTarget.required_countersigners" :key="role" :value="role">{{ role }}</option>
          </select>
        </label>
        <label class="create-field"><span>签名</span>
          <input v-model="countersignForm.name" data-testid="countersign-name" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="countersignTarget = null">取消</button>
          <button class="btn primary" type="submit" data-testid="countersign-submit" :disabled="busy">确认补签</button>
        </div>
      </form>
    </div>

    <!-- ===================== 弹窗：应变校验确认 ===================== -->
    <div v-if="confirmTarget" class="modal-backdrop" data-testid="confirm-modal">
      <form class="modal" @submit.prevent="submitConfirm">
        <h3>应变校验确认 — {{ confirmTarget.device_no }}</h3>
        <p class="hint">
          {{ confirmTarget.leg }} / {{ confirmTarget.position }} ｜ 当前状态：{{ confirmTarget.status }}
          <template v-if="confirmTarget.required_countersigners.length">
            ｜ 待补签：{{ confirmTarget.required_countersigners.join('、') }}（首次确认将生成「待补核」结果）
          </template>
        </p>
        <label class="create-field"><span>本次应变读数</span>
          <input v-model="confirmForm.value" data-testid="confirm-reading" placeholder="如 205.6με" required />
        </label>
        <label class="create-field"><span>校验人</span>
          <input v-model="confirmForm.operator" data-testid="confirm-operator" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="confirmTarget = null">取消</button>
          <button class="btn primary" type="submit" data-testid="confirm-submit" :disabled="busy">
            生成可追查校验结果
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  workflowApi,
  requestKey,
  type Decision,
  type DeviceTrace,
  type EvidenceInput,
  type PendingView,
  type ReopenView,
  type TicketItem,
  type VerifyResult,
  type WorkflowConstants,
  type WorkflowTicket,
} from '@/api/workflow'

const tickets = ref<WorkflowTicket[]>([])
const pendingRows = ref<PendingView[]>([])
const results = ref<VerifyResult[]>([])
const constants = ref<WorkflowConstants | null>(null)
const errorMessage = ref('')
const infoMessage = ref('')
const busy = ref(false)
const decisionMap = ref<Record<number, Decision[]>>({})

const supplementTarget = ref<TicketItem | null>(null)
const supplementForm = ref({ type: '安装回执', bridge_name: '', position: '', issue: '' })
const correctTarget = ref<PendingView | null>(null)
const correctForm = ref({ serialNo: '', position: '' })
const countersignTarget = ref<PendingView | null>(null)
const countersignForm = ref({ role: '', name: '' })
const confirmTarget = ref<PendingView | null>(null)
const confirmForm = ref({ value: '', operator: '' })
const traceDeviceNo = ref('SENS-A1')
const trace = ref<DeviceTrace | null>(null)

function flash(message: string, ok = true) {
  if (ok) {
    infoMessage.value = message
    errorMessage.value = ''
  } else {
    errorMessage.value = message
    infoMessage.value = ''
  }
}

async function reload() {
  try {
    const [ticketPayload, pendingPayload, resultPayload, constantsPayload] = await Promise.all([
      workflowApi.tickets(),
      workflowApi.pending(),
      workflowApi.results(),
      workflowApi.constants(),
    ])
    tickets.value = ticketPayload.items
    pendingRows.value = pendingPayload.items
    results.value = resultPayload.items
    constants.value = constantsPayload
  } catch (e) {
    flash(e instanceof Error ? e.message : '工作流数据读取失败', false)
  }
}

function decisionsFor(ticketId: number): Decision[] {
  return decisionMap.value[ticketId] ?? []
}

function setDecision(ticketId: number, itemId: number, decision: 'accept' | 'reject') {
  const current = (decisionMap.value[ticketId] ?? []).filter((d) => d.item_id !== itemId)
  current.push({
    item_id: itemId,
    decision,
    reason: decision === 'reject' ? '安装依据不满足受理条件，退回补证' : undefined,
  })
  decisionMap.value = { ...decisionMap.value, [ticketId]: current }
}

function clearDecisions(ticketId: number) {
  delete decisionMap.value[ticketId]
  decisionMap.value = { ...decisionMap.value }
}

async function submitAccept(ticketId: number) {
  busy.value = true
  try {
    const res = await workflowApi.accept(ticketId, decisionsFor(ticketId), requestKey('accept'))
    flash(`${res.message}${res.replayed ? '（幂等重放）' : ''}`)
    clearDecisions(ticketId)
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '受理失败', false)
  } finally {
    busy.value = false
  }
}

function openSupplement(item: TicketItem) {
  supplementTarget.value = item
  supplementForm.value = {
    type: constants.value?.valid_evidence_types[0] ?? '安装回执',
    bridge_name: item.bridge_name,
    position: item.intended_position,
    issue: '',
  }
}

async function submitSupplement() {
  if (!supplementTarget.value) return
  busy.value = true
  try {
    const evidence: EvidenceInput[] = [{
      type: supplementForm.value.type,
      bridge_name: supplementForm.value.bridge_name,
      position: supplementForm.value.position,
      valid: true,
      issue: supplementForm.value.issue,
    }]
    const res = await workflowApi.supplement(supplementTarget.value.id, evidence, requestKey('supplement'))
    flash(`${res.message}${res.replayed ? '（幂等重放，未重复部署）' : ''}`)
    supplementTarget.value = null
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '补证失败', false)
  } finally {
    busy.value = false
  }
}

async function reopen(receiptId: number) {
  try {
    const view: ReopenView = await workflowApi.reopen(receiptId)
    const legs = view.legs
      .map((leg) => `${leg.leg}（${leg.can_submit ? '可提交' : `不可提交：${leg.blocking_reasons.join('；')}`}）`)
      .join('；')
    flash(`回执核对：${view.message} ｜ ${legs}`)
  } catch (e) {
    flash(e instanceof Error ? e.message : '回执重开失败', false)
  }
}

function openCountersign(row: PendingView) {
  countersignTarget.value = row
  countersignForm.value = { role: row.required_countersigners[0] ?? '', name: '' }
}

async function submitCountersign() {
  if (!countersignTarget.value) return
  busy.value = true
  try {
    const res = await workflowApi.countersign(
      countersignTarget.value.pending_id,
      countersignForm.value.role,
      countersignForm.value.name,
      requestKey('countersign'),
    )
    flash(res.message)
    countersignTarget.value = null
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '补签失败', false)
  } finally {
    busy.value = false
  }
}

function openConfirm(row: PendingView) {
  confirmTarget.value = row
  confirmForm.value = { value: '', operator: '' }
  // 冲突设备提供纠偏入口
  if (row.event?.conflict) {
    correctTarget.value = row
    correctForm.value = { serialNo: '', position: row.position }
  }
}

async function submitSerialOnly() {
  if (!correctTarget.value) return
  busy.value = true
  try {
    const res = await workflowApi.serialCheck(
      correctTarget.value.event_id,
      correctForm.value.serialNo,
      requestKey('serial'),
    )
    flash(res.message)
    correctTarget.value = null
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '序列号校核失败', false)
  } finally {
    busy.value = false
  }
}

async function submitCorrect() {
  if (!correctTarget.value) return
  busy.value = true
  try {
    const eventId = correctTarget.value.event_id
    if (correctForm.value.serialNo) {
      await workflowApi.serialCheck(eventId, correctForm.value.serialNo, requestKey('serial'))
    }
    const res = await workflowApi.correct(eventId, correctForm.value.position, requestKey('correct'))
    flash(res.message)
    correctTarget.value = null
    confirmTarget.value = null
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '位置更正失败', false)
  } finally {
    busy.value = false
  }
}

async function submitConfirm() {
  if (!confirmTarget.value) return
  busy.value = true
  try {
    const res = await workflowApi.confirmStrain(
      confirmTarget.value.pending_id,
      confirmForm.value.value,
      confirmForm.value.operator,
      requestKey('strain'),
    )
    flash(`已生成 ${res.result.result_no}：${res.result.outcome}（${res.message}）`)
    confirmTarget.value = null
    await reload()
  } catch (e) {
    flash(e instanceof Error ? e.message : '校验确认失败', false)
  } finally {
    busy.value = false
  }
}

async function doTrace() {
  if (!traceDeviceNo.value.trim()) return
  try {
    trace.value = await workflowApi.trace(traceDeviceNo.value.trim())
  } catch (e) {
    flash(e instanceof Error ? e.message : '追溯失败', false)
  }
}

function pendingNo(id: number): string {
  return `PC-${id.toString().padStart(3, '0')}`
}

function describeTimeline(item: Record<string, unknown>): string {
  return Object.entries(item)
    .filter(([key]) => key !== 'at' && key !== 'type')
    .map(([key, value]) => `${key}=${String(value)}`)
    .join(' ｜ ')
}

onMounted(reload)
</script>

<style scoped>
.workflow-page { display: flex; flex-direction: column; gap: 20px; }
.wf-card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 16px 18px;
}
.wf-card h3 { margin: 0 0 12px; font-size: 16px; color: #0f172a; }
.ticket-block { border: 1px solid #eef2f7; border-radius: 8px; padding: 12px; margin-bottom: 14px; }
.ticket-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; flex-wrap: wrap; gap: 8px; }
.ticket-meta { color: #64748b; font-size: 13px; }
.bridge-tag {
  margin-left: 8px; padding: 2px 8px; border-radius: 999px;
  background: #e0f2fe; color: #0369a1; font-size: 12px;
}
.status-tag {
  margin-left: 8px; padding: 2px 8px; border-radius: 999px;
  background: #f1f5f9; color: #334155; font-size: 12px; white-space: nowrap;
}
.status-tag[data-status='已受理'], .status-tag[data-status='已校验'] { background: #dcfce7; color: #15803d; }
.status-tag[data-status='待补核'], .status-tag[data-status='部分受理'], .status-tag[data-status='待补证'] { background: #fef9c3; color: #a16207; }
.status-tag[data-status='已退回'] { background: #fee2e2; color: #b91c1c; }
.evidence-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 4px; }
.evidence-list li { font-size: 12px; color: #334155; display: flex; gap: 6px; flex-wrap: wrap; }
.evidence-list li.invalid { color: #b91c1c; }
.ev-type { font-weight: 600; }
.ev-issue { font-style: normal; color: #b45309; }
.decision-bar { display: flex; align-items: center; gap: 10px; margin-top: 10px; font-size: 13px; color: #475569; }
.reject-reason { font-size: 12px; color: #b91c1c; margin-top: 2px; }
.leg-tag {
  display: inline-block; padding: 1px 8px; border-radius: 999px;
  background: #ede9fe; color: #6d28d9; font-size: 12px; margin-right: 6px;
}
.leg-tag[data-leg='旧点位'] { background: #f1f5f9; color: #475569; }
.leg-tag[data-leg='更正后点位'] { background: #ffedd5; color: #c2410c; }
.leg-tag[data-leg='读数'] { background: #e0f2fe; color: #0369a1; }
.leg-tag[data-leg='签认'] { background: #dcfce7; color: #15803d; }
.leg-tag[data-leg='校验结果'] { background: #fef9c3; color: #a16207; }
.need-sign { color: #b45309; font-size: 12px; font-weight: 600; }
.sig-chip {
  display: inline-block; padding: 1px 8px; margin: 2px;
  border-radius: 999px; background: #f0fdf4; color: #15803d; font-size: 12px;
}
.muted { color: #94a3b8; font-size: 12px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.hint { color: #64748b; font-size: 13px; margin: 0 0 10px; }
.error-banner { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; padding: 10px 14px; border-radius: 8px; }
.info-banner { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; padding: 10px 14px; border-radius: 8px; }
.trace-bar { display: flex; gap: 10px; margin-bottom: 12px; }
.trace-bar input { flex: 0 0 280px; }
.modal-backdrop {
  position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45);
  display: flex; align-items: center; justify-content: center; z-index: 50;
}
.modal {
  background: #fff; border-radius: 12px; padding: 22px; width: min(560px, 92vw);
  max-height: 88vh; overflow: auto; display: flex; flex-direction: column; gap: 12px;
}
.create-field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: #475569; }
.create-field input, .create-field select { padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 6px; }
.link.danger { color: #b91c1c; }
.link.primary { color: #1d4ed8; font-weight: 600; }
</style>
