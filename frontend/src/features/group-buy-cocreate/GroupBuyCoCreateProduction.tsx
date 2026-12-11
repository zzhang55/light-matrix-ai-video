import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { CreationProgress } from '../creation/CreationProgress'
import { MaterialSelection } from '../creation/MaterialSelection'
import { RoleReferenceSelection } from '../creation/RoleReferenceSelection'
import {
  isCreationRunActive,
  isCreationRunAwaitingAction,
  isCreationRunFailedStatus,
  isCreationRunSuccessStatus,
  normalizeCreationRun,
} from '../creation/normalize'
import type {
  CreationAssetBinding,
  CreationResumePayload,
  CreationRoleReferenceDraft,
  CreationRun,
} from '../creation/types'
import { normalizeProductionProgress } from './api'
import type {
  CoCreateProductionProgress,
  CoCreateSessionId,
  CoCreateSessionSnapshot,
} from './types'
import '../creation/creation.css'

const POLL_INTERVAL_MS = 2500

export interface GroupBuyCoCreateProductionProps {
  snapshot?: CoCreateSessionSnapshot | null
  creationRunId?: string | number | null
  sessionId?: CoCreateSessionId | null
  storeId?: number | null
  billingName?: string
  onRunChange?: (run: CreationRun) => void
  onOpenWorks?: (run: CreationRun) => void
}

function productionError(reason: unknown, fallback: string) {
  if (reason instanceof ApiError) return reason.message || fallback
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function runEndpoint(runId: string | number) {
  return `/api/creation-runs/${encodeURIComponent(runId)}`
}

function progressKey(value: string) {
  return value.trim().toLowerCase().replace(/[_\s-]+/g, '_')
}

function isProgressComplete(value: string) {
  return /success|succeeded|complete|completed|done/.test(progressKey(value))
}

function isProgressFailed(value: string) {
  return /fail|failed|error|cancel/.test(progressKey(value))
}

function isComposing(progress: CoCreateProductionProgress) {
  return /compos|stitch|concat|merge|拼接/.test(
    `${progress.phase} ${progress.compose_status}`.toLowerCase(),
  ) && !isProgressComplete(progress.compose_status)
}

function productionProgressTitle(progress: CoCreateProductionProgress) {
  const total = progress.total_segments
  const current = progress.current_segment
  if (total > 1 && isComposing(progress)) return `正在拼接 ${total} 段视频`
  if (total > 1 && isProgressComplete(progress.compose_status)) return `${total} 段视频已经拼接完成`
  if (current && total) return `正在生成第 ${Math.min(current, total)}/${total} 段`
  if (total && progress.completed_segments >= total) {
    return total > 1 ? `${total} 段视频已经生成，等待拼接` : '视频片段已经生成'
  }
  if (total) return `正在准备生成 ${total} 个视频片段`
  return '正在准备视频片段'
}

function segmentStatusLabel(status: string, isCurrent: boolean) {
  if (isProgressFailed(status)) return '生成失败'
  if (isProgressComplete(status)) return '已生成'
  if (isCurrent || /generat|running|processing|active/.test(progressKey(status))) return '生成中'
  return '待生成'
}

function segmentProgressState(status: string, isCurrent: boolean) {
  if (isProgressFailed(status)) return 'failed'
  if (isProgressComplete(status)) return 'complete'
  if (isCurrent || /generat|running|processing|active/.test(progressKey(status))) return 'active'
  return 'pending'
}

function composeStatusLabel(progress: CoCreateProductionProgress) {
  if (progress.total_segments <= 1) return '单段直接成片，无需拼接'
  if (isProgressFailed(progress.compose_status)) return '拼接失败，可从当前阶段重试'
  if (isProgressComplete(progress.compose_status)) return '所有片段已拼接成完整视频'
  if (isComposing(progress)) return '片段已经生成，正在拼接完整视频'
  return '全部片段生成后会自动拼接'
}

export function GroupBuyCoCreateProduction({
  snapshot,
  creationRunId,
  sessionId,
  storeId,
  billingName = '光影点',
  onRunChange,
  onOpenWorks,
}: GroupBuyCoCreateProductionProps) {
  const resolvedCreationRunId = creationRunId
    ?? snapshot?.session.creation_run_id
    ?? snapshot?.handoff?.creation_run_id
    ?? null
  const resolvedSessionId = sessionId ?? snapshot?.session.id ?? ''
  const resolvedStoreId = storeId ?? snapshot?.session.store_id ?? null
  const [run, setRun] = useState<CreationRun | null>(null)
  const [productionProgress, setProductionProgress] = useState<CoCreateProductionProgress | null>(
    snapshot?.production_progress || null,
  )
  const [loading, setLoading] = useState(Boolean(resolvedCreationRunId))
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [roleReferences, setRoleReferences] = useState<CreationRoleReferenceDraft[]>([])
  const initializedRoleReferencesRef = useRef('')
  const requestSequenceRef = useRef(0)

  const acceptRun = useCallback((
    nextRun: CreationRun,
    nextProgress?: CoCreateProductionProgress | null,
  ) => {
    setRun(nextRun)
    if (nextProgress !== undefined) setProductionProgress(nextProgress)
    setError('')
    onRunChange?.(nextRun)
    return nextRun
  }, [onRunChange])

  const loadRun = useCallback(async (quiet = false, signal?: AbortSignal) => {
    if (resolvedCreationRunId == null || resolvedCreationRunId === '') {
      setRun(null)
      setLoading(false)
      return null
    }
    const sequence = ++requestSequenceRef.current
    if (!quiet) setLoading(true)
    try {
      const response = await api<unknown>(
        runEndpoint(resolvedCreationRunId),
        { cache: 'no-store', signal },
      )
      const nextRun = normalizeCreationRun(response)
      if (!nextRun) throw new Error('服务端没有返回可识别的制作进度')
      if (sequence === requestSequenceRef.current) {
        acceptRun(nextRun, normalizeProductionProgress(response))
      }
      return nextRun
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === 'AbortError') return null
      if (sequence === requestSequenceRef.current) {
        setError(productionError(reason, '制作进度暂时读取失败'))
      }
      return null
    } finally {
      if (!quiet && sequence === requestSequenceRef.current) setLoading(false)
    }
  }, [acceptRun, resolvedCreationRunId])

  useEffect(() => {
    const controller = new AbortController()
    setRun(null)
    setError('')
    setLoading(Boolean(resolvedCreationRunId))
    setProductionProgress(snapshot?.production_progress || null)
    initializedRoleReferencesRef.current = ''
    setRoleReferences([])
    void loadRun(false, controller.signal)
    return () => controller.abort()
  }, [loadRun, resolvedCreationRunId])

  useEffect(() => {
    if (snapshot?.production_progress) {
      setProductionProgress(snapshot.production_progress)
    }
  }, [snapshot?.production_progress])

  const polling = Boolean(run && isCreationRunActive(run))
  useEffect(() => {
    if (!polling) return
    const timer = window.setInterval(() => {
      void loadRun(true)
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [loadRun, polling])

  const roleReferenceKey = run
    ? `${run.id}:${run.roleReferencesSnapshot.map(item => `${item.roleId}:${item.voiceReference?.id || 0}`).join('|')}`
    : ''
  useEffect(() => {
    if (!run || initializedRoleReferencesRef.current === roleReferenceKey) return
    initializedRoleReferencesRef.current = roleReferenceKey
    setRoleReferences(run.roleReferenceSpecs.map((spec) => {
      const saved = run.roleReferencesSnapshot.find(item => item.roleId === spec.roleId)
      return {
        roleId: spec.roleId,
        roleLabel: spec.roleLabel,
        voiceReference: saved?.voiceReference || null,
      }
    }))
  }, [roleReferenceKey, run])

  const postRunAction = useCallback(async (
    action: 'resume' | 'retry',
    body: Record<string, unknown>,
  ) => {
    if (!run || submitting) return null
    setSubmitting(true)
    setError('')
    try {
      const submit = (payload: Record<string, unknown>) => api<unknown>(
        `${runEndpoint(run.id)}/${action}`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      )
      let response: unknown
      try {
        response = await submit(body)
      } catch (reason) {
        const retryNeedsCharge = Boolean(
          action === 'retry'
          && reason instanceof ApiError
          && String(reason.payload.error_code || '') === 'retry_recharge_required',
        )
        if (!retryNeedsCharge || !(reason instanceof ApiError)) throw reason
        const coinCost = Math.max(0, Number(reason.payload.coin_cost || 0))
        const confirmed = window.confirm(
          `这次失败任务的 ${coinCost.toLocaleString('zh-CN')} ${billingName}已经退回。确认重新扣除并只重试未完成的片段吗？`,
        )
        if (!confirmed) return null
        response = await submit({ ...body, confirm_recharge: true })
      }
      const nextRun = normalizeCreationRun(response)
      if (nextRun) {
        return acceptRun(nextRun, normalizeProductionProgress(response))
      }
      return await loadRun(true)
    } catch (reason) {
      setError(productionError(
        reason,
        action === 'retry' ? '暂时无法重试制作' : '暂时无法继续制作',
      ))
      if (reason instanceof ApiError && reason.status === 409) {
        await loadRun(true)
      }
      return null
    } finally {
      setSubmitting(false)
    }
  }, [acceptRun, billingName, loadRun, run, submitting])

  const assetPlan = run?.assetPlanSnapshot || null
  const awaitingAction = isCreationRunAwaitingAction(run)
  const action = run?.requiredAction || null
  const awaitingMaterials = Boolean(
    run
    && assetPlan
    && (
      run.status.toLowerCase() === 'awaiting_materials'
      || (
        awaitingAction
        && /asset|material|素材|场景/.test(
          `${action?.code || ''} ${action?.stage || ''} ${action?.message || ''}`.toLowerCase(),
        )
      )
    ),
  )
  const success = Boolean(run && isCreationRunSuccessStatus(run.status))
  const failed = Boolean(run && isCreationRunFailedStatus(run.status))
  const confirmationCost = Math.max(
    0,
    action?.coinCost || 0,
    run?.estimatedCoinCost || 0,
  )

  async function confirmMaterials(bindings: CreationAssetBinding[]) {
    if (!run) return false
    const personRequirements = new Map(
      (assetPlan?.requirements || [])
        .filter(requirement => requirement.allowedAssetKinds.includes('person'))
        .map(requirement => [requirement.requirementId, requirement]),
    )
    const personAssetIdsByRole = run.roleReferenceSpecs.map(() => null as number | null)
    bindings.forEach((binding) => {
      const requirement = personRequirements.get(binding.requirementId)
      if (!requirement) return
      let roleIndex = binding.requirementId === 'reference_character_2' ? 1 : -1
      if (roleIndex < 0) {
        roleIndex = run.roleReferenceSpecs.findIndex(spec => requirement.label.includes(spec.roleLabel))
      }
      if (roleIndex < 0) {
        roleIndex = personAssetIdsByRole.findIndex(assetId => assetId === null)
      }
      if (roleIndex >= 0 && roleIndex < personAssetIdsByRole.length) {
        personAssetIdsByRole[roleIndex] = binding.assetId
      }
    })

    const resumePayload: CreationResumePayload = {
      run_revision: run.updatedAt,
      asset_bindings: bindings.map(binding => ({
        requirement_id: binding.requirementId,
        asset_id: binding.assetId,
      })),
      role_references: {
        version: 1,
        roles: run.roleReferenceSpecs.map((spec, index) => {
          const role = roleReferences.find(item => item.roleId === spec.roleId)
          const voice = role?.voiceReference
          return {
            role_id: spec.roleId,
            role_label: spec.roleLabel,
            person_asset_id: personAssetIdsByRole[index],
            voice_reference: voice ? {
              ...(voice.id ? { id: voice.id } : {}),
              name: voice.name,
              mime_type: voice.mimeType,
              size_bytes: voice.sizeBytes,
              ...(voice.dataUrl ? {
                data_url: voice.dataUrl,
                consent_confirmed: voice.consentConfirmed === true,
              } : {}),
            } : null,
          }
        }),
      },
    }
    const nextRun = await postRunAction('resume', {
      max_video_coin_cost: confirmationCost,
      max_script_coin_cost: 0,
      ...resumePayload,
    })
    return Boolean(nextRun)
  }

  async function resumeAfterConfirmation() {
    if (!run) return
    const scriptConfirmation = action?.stage === 'script'
    await postRunAction('resume', {
      max_video_coin_cost: scriptConfirmation ? 0 : confirmationCost,
      max_script_coin_cost: scriptConfirmation ? confirmationCost : 0,
      run_revision: run.updatedAt,
    })
  }

  if (!resolvedCreationRunId) return null

  if (loading && !run) {
    return (
      <section className="gcc-production gcc-production--loading" aria-busy="true">
        <div className="gcc-production__loading-line" />
        <div className="gcc-production__loading-line gcc-production__loading-line--short" />
        <span>正在接上成片进度…</span>
      </section>
    )
  }

  if (!run) {
    return (
      <section className="gcc-production gcc-production--empty" role="alert">
        <div>
          <small>制作进度暂时未接上</small>
          <h3>{error || '这条脚本已经保留，可以重新读取成片任务。'}</h3>
        </div>
        <button className="gcc-button gcc-button--secondary" type="button" onClick={() => void loadRun()}>
          重新读取
        </button>
      </section>
    )
  }

  return (
    <section className="gcc-production" aria-labelledby="gcc-production-title">
      <header className="gcc-production__head">
        <div>
          <small>脚本确认后的制作进度</small>
          <h2 id="gcc-production-title">
            {success
              ? '这条团购视频已经做好了'
              : failed
                ? '制作停在了当前阶段'
                : awaitingMaterials
                  ? '按这版脚本补齐素材'
                  : awaitingAction
                    ? '还需要你确认一件事'
                    : '正在把确认的脚本做成视频'}
          </h2>
          <p>脚本不会再走三稿选择，后续素材、费用和生成进度都留在这个页面。</p>
        </div>
        <span className="gcc-production__run-id">任务 {run.id}</span>
      </header>

      {productionProgress && productionProgress.total_segments > 0 && (
        <section className="gcc-production-segments" aria-label="多段视频生成进度" aria-live="polite">
          <header>
            <div>
              <small>多段制作实时进度</small>
              <h3>{productionProgressTitle(productionProgress)}</h3>
            </div>
            <span>
              已完成 {productionProgress.completed_segments}/{productionProgress.total_segments} 段
            </span>
          </header>

          {productionProgress.segments.length > 0 && (
            <ol>
              {productionProgress.segments.map((segment) => {
                const isCurrent = segment.index === productionProgress.current_segment
                const state = segmentProgressState(segment.status, isCurrent)
                return (
                  <li key={segment.index} data-state={state}>
                    <i aria-hidden="true">{state === 'complete' ? '✓' : segment.index}</i>
                    <div>
                      <b>第 {segment.index} 段</b>
                      <small>{segment.duration_seconds > 0 ? `${segment.duration_seconds} 秒` : '时长已锁定'}</small>
                    </div>
                    <span>{segmentStatusLabel(segment.status, isCurrent)}</span>
                  </li>
                )
              })}
            </ol>
          )}

          <footer data-state={
            isProgressFailed(productionProgress.compose_status)
              ? 'failed'
              : isProgressComplete(productionProgress.compose_status)
                ? 'complete'
                : isComposing(productionProgress)
                  ? 'active'
                  : 'pending'
          }>
            <i aria-hidden="true">{isProgressComplete(productionProgress.compose_status) ? '✓' : '↳'}</i>
            <div>
              <b>{productionProgress.total_segments > 1 ? '自动拼接' : '成片交付'}</b>
              <p>{composeStatusLabel(productionProgress)}</p>
            </div>
          </footer>
        </section>
      )}

      <CreationProgress run={run} />

      {awaitingMaterials && assetPlan && (
        <div className="gcc-production__materials">
          <RoleReferenceSelection
            specs={run.roleReferenceSpecs}
            value={roleReferences}
            disabled={submitting}
            onChange={setRoleReferences}
          />
          <MaterialSelection
            plan={assetPlan}
            initialBindings={run.assetBindingsSnapshot}
            submitting={submitting}
            onConfirm={confirmMaterials}
            returnTo={`/group-buy/ai/${encodeURIComponent(resolvedSessionId)}`}
            storeId={resolvedStoreId}
          />
        </div>
      )}

      {error && (
        <div className="gcc-alert gcc-alert--error gcc-production__error" role="alert">
          <span>{error}</span>
          <button type="button" aria-label="关闭错误提示" onClick={() => setError('')}>×</button>
        </div>
      )}

      {failed && (
        <section className="gcc-production__action" role="alert">
          <div>
            <small>已保留完成的步骤</small>
            <h3>可以从这里继续，不需要重做脚本</h3>
            <p>{run.error || '系统会从可恢复的阶段重新尝试。'}</p>
          </div>
          <button
            className="gcc-button gcc-button--primary"
            type="button"
            disabled={submitting || !run.retryable}
            onClick={() => void postRunAction('retry', {})}
          >
            {submitting ? '正在重试…' : run.retryable ? '从这里重试' : '当前不能自动重试'}
          </button>
        </section>
      )}

      {awaitingAction && !awaitingMaterials && !failed && (
        <section className="gcc-production__action" aria-labelledby="gcc-production-action-title">
          <div>
            <small>{action?.stage === 'video' ? '费用确认' : '继续制作前的准备'}</small>
            <h3 id="gcc-production-action-title">{action?.label || run.stageLabel || '继续完成视频'}</h3>
            <p>{action?.message || '确认后会从当前阶段继续，不会重新生成脚本。'}</p>
          </div>
          <button
            className="gcc-button gcc-button--primary"
            type="button"
            disabled={submitting}
            onClick={() => void resumeAfterConfirmation()}
          >
            {submitting
              ? '正在继续…'
              : confirmationCost > 0
                ? `确认 ${confirmationCost} ${billingName}并继续`
                : '我已确认，继续制作'}
          </button>
        </section>
      )}

      {success && (
        <section className="gcc-production__complete">
          <div>
            <small>已完成</small>
            <h3>成片已经保存到作品库</h3>
            <p>可以直接打开查看；这次共创的脚本和绑定资料仍会保留在当前页面。</p>
          </div>
          {onOpenWorks ? (
            <button className="gcc-button gcc-button--primary" type="button" onClick={() => onOpenWorks(run)}>
              打开这条作品
            </button>
          ) : run.jobId ? (
            <Link className="gcc-button gcc-button--primary" to={`/jobs?play=${encodeURIComponent(run.jobId)}`}>
              打开这条作品
            </Link>
          ) : run.resultVideoUrl ? (
            <a className="gcc-button gcc-button--primary" href={run.resultVideoUrl} target="_blank" rel="noreferrer">
              查看成片
            </a>
          ) : null}
        </section>
      )}

      {!success && !failed && !awaitingAction && (
        <footer className="gcc-production__live" aria-live="polite">
          <span aria-hidden="true" />
          页面关闭后任务也会继续，回来会自动接上最新进度。
        </footer>
      )}
    </section>
  )
}
