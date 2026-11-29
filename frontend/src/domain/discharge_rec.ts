import type { QuotaDetail } from '@/api/backend-service'

// 排放记录模块的前端业务规则：湿地分时额度的动作准入与开工判断文案。
// 与后端 app/business_engine.py 的回执状态流转保持一致：
// 有效 -> 取消申请中 -> 已归零。

export type QuotaActionKey = 'apply' | 'cancel' | 'zero' | 'start'

export type QuotaAction = {
  key: QuotaActionKey
  label: string
  enabled: boolean
  reason: string
}

/** 按当前额度详情给出四个岗位动作（值班员核准/申请取消/现场岗归零/开工）的可用性。 */
export function quotaActionsFor(detail: QuotaDetail): QuotaAction[] {
  const receipt = detail.receipt
  const linked = Boolean(detail.保护区 && detail.时段标签)
  const status = receipt?.状态 ?? ''
  return [
    {
      key: 'apply',
      label: '核准额度（值班员）',
      enabled: linked && (!receipt || status === '已归零'),
      reason: !linked
        ? '未关联湿地保护区和时段标签'
        : receipt && status !== '已归零'
          ? `回执${status}，无需重复核准`
          : '',
    },
    {
      key: 'cancel',
      label: '申请取消',
      enabled: status === '有效',
      reason: status === '有效' ? '' : '仅有效回执可申请取消',
    },
    {
      key: 'zero',
      label: '归零确认（现场岗）',
      enabled: status === '取消申请中',
      reason: status === '取消申请中' ? '' : '仅取消申请中的回执待归零确认',
    },
    {
      key: 'start',
      label: '尝试开工',
      enabled: detail.can_start,
      reason: detail.can_start ? '' : detail.can_start_reason,
    },
  ]
}

/** 时段余额一句话摘要，用于排放详情页核对。 */
export function balanceText(detail: QuotaDetail): string {
  const balance = detail.balance
  if (!balance) return '非湿地分时管控记录'
  if (balance.时段上限 == null) return `${balance.保护区}${balance.时段标签}时段未配置总量上限`
  return (
    `上限${balance.时段上限}吨，已占用${balance.已占用}吨` +
    `（含待释放${balance.待释放占用}吨），余额${balance.余额}吨，` +
    `下一笔可核准${balance.下一笔可核准}吨`
  )
}
