<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <section v-if="meta.key === 'wetland'" class="quota-ledger" data-testid="quota-ledger">
      <h3>分时段排放额度余额</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>保护区</th>
            <th>时段</th>
            <th>时段上限(吨)</th>
            <th>已占用(吨)</th>
            <th>待释放(吨)</th>
            <th>余额(吨)</th>
            <th>下一笔可核准(吨)</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="slot in quotaLedger"
            :key="`${slot.保护区}-${slot.时段标签}`"
            :data-testid="`slot-${slot.保护区}-${slot.时段标签}`"
          >
            <td>{{ slot.保护区 }}</td>
            <td>{{ slot.时段标签 }}</td>
            <td>{{ slot.时段上限 ?? '—' }}</td>
            <td>{{ slot.已占用 }}</td>
            <td>
              {{ slot.待释放占用 }}
              <span v-if="slotHasPendingRelease(slot)" class="quota-hint">待现场岗归零</span>
            </td>
            <td :class="{ 'error-text': slotExhausted(slot) }">{{ slot.余额 ?? '—' }}</td>
            <td>{{ slot.下一笔可核准 ?? '—' }}</td>
          </tr>
          <tr v-if="!quotaLedger.length">
            <td colspan="7" class="empty-state">暂无分时段额度配置</td>
          </tr>
        </tbody>
      </table>
    </section>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'discharge_rec'"
              class="link"
              type="button"
              :data-testid="`quota-${row.id}`"
              @click="openQuotaDetail(Number(row.id))"
            >
              额度详情
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="quotaDetail" class="modal-backdrop" data-testid="quota-detail">
      <div class="modal">
        <h3>排放详情 · 分时额度（{{ quotaDetail.登记编号 }}）</h3>
        <dl class="quota-summary">
          <dt>排放时段</dt>
          <dd>{{ quotaDetail.排放时段 }}（{{ quotaDetail.时段标签 ?? '—' }}）</dd>
          <dt>保护区</dt>
          <dd>{{ quotaDetail.保护区 ?? '—' }}</dd>
          <dt>申请量</dt>
          <dd>{{ quotaDetail.申请量 ?? '—' }} 吨</dd>
          <dt>额度状态 / 开工状态</dt>
          <dd>{{ quotaDetail.额度状态 }} / {{ quotaDetail.开工状态 }}</dd>
        </dl>

        <section v-if="quotaDetail.receipt" class="quota-receipt" data-testid="quota-receipt">
          <h4>额度回执 {{ quotaDetail.receipt.回执编号 }}（{{ quotaDetail.receipt.状态 }}）</h4>
          <p>
            核定量 {{ quotaDetail.receipt.核定量 }} 吨｜时段上限 {{ quotaDetail.receipt.时段上限 }} 吨｜
            保护等级（核准时）{{ quotaDetail.receipt.保护等级 || '—' }}
          </p>
          <p>核准人 {{ quotaDetail.receipt.核准人 }}｜核准时刻 {{ quotaDetail.receipt.核准时刻 }}</p>
          <p v-if="quotaDetail.receipt.归零时刻">
            归零 {{ quotaDetail.receipt.归零确认人 }}｜{{ quotaDetail.receipt.归零时刻 }}
          </p>
        </section>
        <p v-else class="page-desc">暂无额度回执</p>

        <p class="quota-balance" data-testid="quota-balance">时段余额：{{ balanceText(quotaDetail) }}</p>

        <h4>处理进度</h4>
        <ul class="quota-progress" data-testid="quota-progress">
          <li v-for="(item, idx) in quotaDetail.处理进度" :key="idx">
            {{ item.时刻 }}｜{{ item.环节 }}｜{{ item.说明 }}
          </li>
          <li v-if="!quotaDetail.处理进度.length">暂无进度记录</li>
        </ul>

        <p class="page-desc" data-testid="quota-can-start">开工判断：{{ quotaDetail.can_start_reason }}</p>

        <div class="page-actions">
          <button
            v-for="action in quotaActions"
            :key="action.key"
            class="btn"
            :class="{ primary: action.key === 'apply' }"
            type="button"
            :disabled="!action.enabled"
            :title="action.reason"
            :data-testid="`quota-${action.key}`"
            @click="runQuotaAction(action.key)"
          >
            {{ action.label }}
          </button>
          <button class="btn ghost" type="button" data-testid="quota-close" @click="closeQuotaDetail">关闭</button>
        </div>
        <p v-if="quotaMessage" class="quota-message" data-testid="quota-message">{{ quotaMessage }}</p>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  applyDischargeQuota,
  cancelDischargeQuota,
  confirmQuotaZeroing,
  createEntry,
  downloadEntries,
  fetchDischargeQuota,
  fetchQuotaLedger,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  startDischarge,
} from '@/api/backend-service'
import type { QuotaDetail, SlotBalance } from '@/api/backend-service'
import { balanceText, quotaActionsFor, type QuotaActionKey } from '@/domain/discharge_rec'
import { slotExhausted, slotHasPendingRelease } from '@/domain/wetland'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const quotaLedger = ref<SlotBalance[]>([])
const quotaDetail = ref<QuotaDetail | null>(null)
const quotaMessage = ref('')
const quotaActions = computed(() => (quotaDetail.value ? quotaActionsFor(quotaDetail.value) : []))
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function openQuotaDetail(id: number) {
  quotaMessage.value = ''
  errorMessage.value = ''
  try {
    quotaDetail.value = await fetchDischargeQuota(id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '额度详情读取失败'
  }
}

function closeQuotaDetail() {
  quotaDetail.value = null
  quotaMessage.value = ''
}

async function runQuotaAction(key: QuotaActionKey) {
  if (!quotaDetail.value) return
  const id = quotaDetail.value.discharge_id
  quotaMessage.value = ''
  try {
    const result =
      key === 'apply'
        ? await applyDischargeQuota(id)
        : key === 'cancel'
          ? await cancelDischargeQuota(id)
          : key === 'zero'
            ? await confirmQuotaZeroing(id)
            : await startDischarge(id)
    quotaMessage.value = result.message
    await reload()
    await refreshQuota()
  } catch (error) {
    quotaMessage.value = error instanceof Error ? error.message : '额度操作失败'
  }
}

async function refreshQuota() {
  if (meta.key === 'wetland') {
    try {
      quotaLedger.value = await fetchQuotaLedger()
    } catch {
      quotaLedger.value = []
    }
  }
  if (quotaDetail.value) {
    quotaDetail.value = await fetchDischargeQuota(quotaDetail.value.discharge_id)
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  await reload()
  await refreshQuota()
})
</script>
