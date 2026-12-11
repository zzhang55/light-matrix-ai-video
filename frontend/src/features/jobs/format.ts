import type { VideoJob } from './types'

export const activeStatuses = new Set([
  'planning', 'pending', 'queued', 'running', 'generating',
  'composing',
])

export function isActiveStatus(status: string) {
  return activeStatuses.has(status) || /^generating_shot_[1-9]\d*$/.test(status)
}

export function statusLabel(status: string) {
  const shot = status.match(/^generating_shot_(\d+)$/)
  if (shot) return `正在生成第 ${shot[1]} 段`
  return ({
    planning: '规划中', pending: '排队中', queued: '排队中', running: '生成中',
    generating: '生成中', composing: '合成中', success: '已完成', failed: '生成失败', rejected: '已拦截',
  } as Record<string, string>)[status] || status
}

export function qualityLabel(value = '') {
  return ({ low: '轻量档', mid: '标准档', high: '臻享档', standard: '标准两镜头' } as Record<string, string>)[value] || value || '—'
}

export function presenterName(job: VideoJob) {
  if (job.presenter_mode === 'none') return '无人物'
  if (job.presenter_mode === 'generated') return job.person_name || 'AI 剧情人物'
  return job.person_name || '—'
}

export function formatDate(value?: string) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export function providerLabel(value?: string | null) {
  return ({ PENDING: '排队中', RUNNING: '生成中', SUCCEEDED: '已完成', FAILED: '生成失败', CANCELED: '任务已取消' } as Record<string, string>)[value || ''] || ''
}
