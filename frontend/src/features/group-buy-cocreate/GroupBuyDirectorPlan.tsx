import { useMemo, useState, type FormEvent } from 'react'
import type {
  CoCreateDirectorPlan,
  CoCreateExecutionPlan,
  CoCreateExecutionSegment,
} from './types'

const assetRoleLabels: Record<string, string> = {
  store_interior: '真实门店内景',
  store_exterior: '门店外景',
  store_scene: '真实门店场景',
  service_detail: '服务过程细节',
  product: '项目用品或仪器',
  equipment: '项目仪器',
  person: '人物参考',
  character: '人物参考',
  voice: '参考声音',
  reference_audio: '参考声音',
}

function assetRoleLabel(value: string) {
  const key = value.trim().toLowerCase()
  if (assetRoleLabels[key]) return assetRoleLabels[key]
  if (/store|scene|room|interior|environment/.test(key)) return '真实门店场景'
  if (/person|character|presenter|portrait/.test(key)) return '人物参考'
  if (/voice|audio|speaker/.test(key)) return '参考声音'
  if (/product|equipment|device|item/.test(key)) return '项目用品或仪器'
  return '其他必要参考素材'
}

function transitionLabel(value: string) {
  const key = value.trim().toLowerCase()
  if (key === 'cut_on_complete_sentence') return '完整句结束后自然切换'
  if (key === 'natural_close') return '自然收尾'
  return value.trim() || '自然衔接'
}

function referenceLabel(value: string) {
  const key = value.trim().toLowerCase()
  if (key === 'locked_assets') return '沿用本次锁定素材'
  if (key === 'locked_assets_plus_previous_end_frame') return '沿用锁定素材，并按规划保持前后状态一致'
  return value.trim() || '保持门店、人物与画面风格一致'
}

function timelineFor(segments: CoCreateExecutionSegment[]) {
  let cursor = 0
  return segments.map((segment) => {
    const start = cursor
    cursor += Math.max(0, segment.duration_seconds)
    return { segment, start, end: cursor }
  })
}

function formatCost(value: number) {
  return Math.max(0, value).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

export function GroupBuyDirectorPlan({
  directorPlan,
  executionPlan,
  billingName = '光影点',
  replanning,
  confirming,
  onReplan,
  onConfirm,
  onReviewScript,
}: {
  directorPlan: CoCreateDirectorPlan
  executionPlan: CoCreateExecutionPlan
  billingName?: string
  replanning: boolean
  confirming: boolean
  onReplan: (instruction: string) => Promise<boolean>
  onConfirm: () => Promise<void>
  onReviewScript: () => void
}) {
  const [adjusting, setAdjusting] = useState(false)
  const [instruction, setInstruction] = useState(directorPlan.last_instruction || '')
  const confirmed = directorPlan.status === 'confirmed'
  const busy = replanning || confirming
  const timeline = useMemo(
    () => timelineFor(executionPlan.segments),
    [executionPlan.segments],
  )
  const materialLabels = Array.from(new Set(
    (executionPlan.effective_required_asset_roles || executionPlan.required_asset_roles)
      .map(assetRoleLabel),
  ))
  const confirmable = Boolean(
    executionPlan.plan_hash
    && executionPlan.segment_count > 0
    && executionPlan.segments.length === executionPlan.segment_count,
  )

  async function submitAdjustment(event: FormEvent) {
    event.preventDefault()
    const content = instruction.trim()
    if (content.length < 2 || busy || confirmed) return
    if (await onReplan(content)) setAdjusting(false)
  }

  return (
    <section
      className={`gcc-director-plan${confirmed ? ' is-confirmed' : ''}`}
      aria-labelledby="gcc-director-plan-title"
    >
      <header className="gcc-director-plan__head">
        <span className="gcc-director-plan__mark" aria-hidden="true">AI</span>
        <div>
          <small>脚本已确认 · AI 导演方案</small>
          <h2 id="gcc-director-plan-title">
            {confirmed ? '制作方案已确认，正在创建任务' : '先看清怎么拍，再开始生成'}
          </h2>
          <p>{executionPlan.rationale || '系统已根据完整台词安排成片时长、生成片段和衔接方式。'}</p>
        </div>
        <span className={`gcc-director-plan__status${confirmed ? ' is-confirmed' : ''}`}>
          {confirmed ? '已确认' : `第 ${directorPlan.version} 版`}
        </span>
      </header>

      <dl className="gcc-director-plan__summary" aria-label="导演方案摘要">
        <div><dt>总时长</dt><dd>{executionPlan.total_duration_seconds} 秒</dd></div>
        <div><dt>生成片段</dt><dd>{executionPlan.segment_count} 段</dd></div>
        <div><dt>自动交付</dt><dd>{executionPlan.segment_count > 1 ? '生成后自动拼接' : '单段直接成片'}</dd></div>
        <div><dt>预计费用</dt><dd>{formatCost(executionPlan.estimated_coin_cost)} {billingName}</dd></div>
      </dl>

      <ol className="gcc-director-plan__segments" aria-label="生成片段安排">
        {timeline.map(({ segment, start, end }) => (
          <li key={`${segment.index}-${start}`}>
            <header>
              <span>片段 {segment.index}</span>
              <b>{start}–{end} 秒 · {segment.duration_seconds} 秒</b>
            </header>
            <div className="gcc-director-plan__segment-body">
              <div>
                <small>这一段怎么拍</small>
                <p>{segment.visual_intent}</p>
              </div>
              <div>
                <small>这一段说什么</small>
                <p>{segment.dialogue}</p>
              </div>
            </div>
            <footer>
              <span>{referenceLabel(segment.reference_strategy)}</span>
              <span>{transitionLabel(segment.transition)}</span>
            </footer>
          </li>
        ))}
      </ol>

      <div className="gcc-director-plan__materials">
        <div>
          <small>制作前需要准备</small>
          <p>{materialLabels.length ? materialLabels.join('、') : '系统会按这版脚本核对必要素材'}</p>
        </div>
        <span>下一步会逐项选择真实素材</span>
      </div>

      {Boolean(executionPlan.adapter_warnings?.length) && (
        <p className="gcc-director-plan__fallback" role="status">
          当前制作先按无人物画外音和真实门店素材执行；人物出镜和参考声音不会在本次自动绑定。
        </p>
      )}

      {directorPlan.last_instruction && !adjusting && (
        <p className="gcc-director-plan__last-instruction">
          已按你的要求调整：{directorPlan.last_instruction}
        </p>
      )}

      {directorPlan.planner_warning && (
        <p className="gcc-director-plan__fallback" role="status">
          AI 的初次规划没有通过执行检查，系统已自动换成可稳定生成的方案。
        </p>
      )}

      {adjusting && !confirmed && (
        <form className="gcc-director-plan__adjust" onSubmit={submitAdjustment}>
          <label htmlFor="gcc-director-instruction">告诉 AI 想怎么调整制作方案</label>
          <textarea
            id="gcc-director-instruction"
            autoFocus
            rows={3}
            maxLength={500}
            value={instruction}
            placeholder="比如：控制在 30 秒以内；第一段节奏再快一点；尽量少用人物画面"
            disabled={busy}
            onChange={event => setInstruction(event.target.value)}
          />
          <div>
            <span>只调整时长、分段、画面与衔接，不会改动已确认台词和团购事实。</span>
            <button
              type="button"
              className="gcc-button gcc-button--secondary"
              disabled={busy}
              onClick={() => setAdjusting(false)}
            >
              取消
            </button>
            <button
              type="submit"
              className="gcc-button gcc-button--primary"
              disabled={busy || instruction.trim().length < 2}
            >
              {replanning ? 'AI 正在重新规划…' : '生成调整后的方案'}
            </button>
          </div>
        </form>
      )}

      <footer className="gcc-director-plan__actions">
        <div>
          <button
            type="button"
            className="gcc-button gcc-button--secondary"
            disabled={busy}
            onClick={onReviewScript}
          >
            查看已确认脚本
          </button>
          {!confirmed && (
            <button
              type="button"
              className="gcc-button gcc-button--secondary"
              aria-expanded={adjusting}
              disabled={busy}
              onClick={() => setAdjusting(current => !current)}
            >
              让 AI 调整
            </button>
          )}
        </div>
        <div>
          <span>
            {confirmed
              ? '任务创建完成后会自动进入素材准备。'
              : '确认前不会生成视频，也不会扣除费用。'}
          </span>
          <button
            type="button"
            className="gcc-button gcc-button--primary"
            disabled={busy || !confirmable}
            onClick={() => void onConfirm()}
          >
            {confirming
              ? '正在创建制作任务…'
              : confirmed
                ? '继续创建制作任务'
                : `按此方案制作 · ${formatCost(executionPlan.estimated_coin_cost)} ${billingName}`}
          </button>
        </div>
      </footer>
    </section>
  )
}
