import type { SlotBalance } from '@/api/backend-service'

// 湿地保护模块的前端业务规则：分时段额度余额的展示与预警。

/** 占用/上限的紧凑展示，如 “7/10 吨”。 */
export function slotUsageText(slot: SlotBalance): string {
  if (slot.时段上限 == null) return '未配置上限'
  return `${slot.已占用}/${slot.时段上限} 吨`
}

/** 余额耗尽（或为负）时工作台给出警示。 */
export function slotExhausted(slot: SlotBalance): boolean {
  return slot.余额 != null && slot.余额 <= 0
}

/** 存在取消申请中、待现场岗归零确认的占用。 */
export function slotHasPendingRelease(slot: SlotBalance): boolean {
  return slot.待释放占用 > 0
}
