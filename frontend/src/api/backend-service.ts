import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ============================================================
// 湿地保护区 分时段排放额度（总量上限 + 额度回执）
// ============================================================

export type SlotBalance = {
  保护区: string
  时段标签: string
  时段上限: number | null
  已占用: number
  待释放占用: number
  余额: number | null
  下一笔可核准: number | null
  回执数: number
}

export type QuotaReceipt = {
  回执编号: string
  discharge_id: number
  保护区: string
  时段标签: string
  排放时段: string
  核定量: number
  时段上限: number
  保护等级: string
  核准人: string
  核准时刻: string
  状态: string
  归零确认人: string | null
  归零时刻: string | null
}

export type QuotaProgress = { 时刻: string; 环节: string; 说明: string }

export type QuotaDetail = {
  discharge_id: number
  登记编号: string
  排放时段: string
  保护区: string | null
  时段标签: string | null
  申请量: number | null
  额度状态: string
  回执编号: string | null
  开工状态: string
  receipt: QuotaReceipt | null
  balance: SlotBalance | null
  can_start: boolean
  can_start_reason: string
  处理进度: QuotaProgress[]
}

export type QuotaActionResult = {
  ok: boolean
  message: string
  receipt?: QuotaReceipt | null
  balance?: SlotBalance | null
}

export async function fetchQuotaLedger(): Promise<SlotBalance[]> {
  const response = await request('/api/biz/quota-ledger')
  if (!response.ok) throw new Error('分时额度余额读取失败')
  return (await response.json()).slots
}

export async function fetchDischargeQuota(id: number): Promise<QuotaDetail> {
  const response = await request(`/api/biz/discharge-quota/${id}`)
  if (!response.ok) throw new Error('排放额度详情读取失败')
  return await response.json()
}

async function postQuotaAction(
  id: number,
  action: string,
  operator?: string,
): Promise<QuotaActionResult> {
  const response = await request(`/api/biz/discharge-quota/${id}/${action}`, {
    method: 'POST',
    body: JSON.stringify(operator ? { operator } : {}),
  })
  return await response.json()
}

export function applyDischargeQuota(id: number, operator = '值班员') {
  return postQuotaAction(id, 'apply', operator)
}

export function cancelDischargeQuota(id: number) {
  return postQuotaAction(id, 'cancel')
}

export function confirmQuotaZeroing(id: number, operator = '现场岗') {
  return postQuotaAction(id, 'zero-confirm', operator)
}

export function startDischarge(id: number) {
  return postQuotaAction(id, 'start')
}
