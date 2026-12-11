import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError } from '../../api/client'
import {
  isCreationRunActive,
  isCreationRunAwaitingAction,
  isCreationRunAwaitingScript,
  normalizeCreationRun,
  normalizeReadiness,
  normalizeRequiredAction,
} from './normalize'
import type {
  CreationContentMode,
  CreationDialogueEdit,
  CreationMode,
  CreationPlatform,
  CreationReadiness,
  CreationRequiredAction,
  CreationResumePayload,
  CreationRun,
  CreationRunPayload,
  CreationSegmentRewriteRequest,
  CreationSegmentRewriteResponse,
  CreationWholeRewriteRequest,
  CreationWholeRewriteResponse,
  StoredCreationSubmission,
} from './types'

const RECOVERY_WINDOW_MS = 24 * 60 * 60 * 1000
const V2_CREATION_STORAGE_NAMESPACE = 'light-matrix:v2:creation-run:v04'
const PRODUCTION_PREP_WAIT_MS = 12_000

function wait(milliseconds: number) {
  return new Promise<void>(resolve => window.setTimeout(resolve, milliseconds))
}

function productionPreparationFinished(run: CreationRun) {
  return Boolean(run.assetPlanSnapshot) || [
    'awaiting_materials',
    'awaiting_confirmation',
    'submitted',
    'success',
    'failed',
  ].includes(run.status.toLowerCase())
}

function newRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `create-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function readStoredSubmission(storageKey: string): StoredCreationSubmission | null {
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) || 'null') as StoredCreationSubmission | null
    if (
      !parsed
      || parsed.version !== 1
      || !parsed.request_id
      || !parsed.payload
      || parsed.request_id !== parsed.payload.request_id
    ) {
      removeStoredSubmission(storageKey)
      return null
    }
    return parsed
  } catch {
    removeStoredSubmission(storageKey)
    return null
  }
}

function writeStoredSubmission(storageKey: string, value: StoredCreationSubmission) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(value))
    return true
  } catch {
    return false
  }
}

function removeStoredSubmission(storageKey: string) {
  try {
    localStorage.removeItem(storageKey)
  } catch {
    // Storage can be unavailable in browser privacy modes.
  }
}

function wasAborted(reason: unknown) {
  return reason instanceof DOMException && reason.name === 'AbortError'
}

async function loadRunDetail(runId: string, signal?: AbortSignal) {
  return normalizeCreationRun(await api<unknown>(
    `/api/creation-runs/${encodeURIComponent(runId)}/scripts`,
    { signal, cache: 'no-store' },
  ))
}

async function findRunByRequestId(requestId: string, signal?: AbortSignal) {
  try {
    const response = await api<unknown>(
      `/api/creation-runs?request_id=${encodeURIComponent(requestId)}`,
      { signal },
    )
    const run = normalizeCreationRun(response)
    return run?.id ? await loadRunDetail(run.id, signal) || run : run
  } catch (reason) {
    if (reason instanceof ApiError && reason.status === 404) return null
    throw reason
  }
}

async function findActiveRun(signal?: AbortSignal) {
  try {
    const run = normalizeCreationRun(
      await api<unknown>('/api/creation-runs?active=1', { signal }),
    )
    return run?.id ? await loadRunDetail(run.id, signal) || run : run
  } catch (reason) {
    if (reason instanceof ApiError && reason.status === 404) return null
    throw reason
  }
}

export function useCreationRun({
  storeId,
  scopeKey,
  enabled = true,
}: {
  storeId?: number
  scopeKey?: string
  enabled?: boolean
}) {
  const storageKey = useMemo(
    () => (
      `${V2_CREATION_STORAGE_NAMESPACE}:${scopeKey || 'default'}:store-${storeId || 'no-store'}`
    ),
    [scopeKey, storeId],
  )
  const [readiness, setReadiness] = useState<CreationReadiness | null>(null)
  const [readinessLoading, setReadinessLoading] = useState(enabled)
  const [readinessError, setReadinessError] = useState('')
  const [run, setRun] = useState<CreationRun | null>(null)
  const [runRecovered, setRunRecovered] = useState(false)
  const [restoring, setRestoring] = useState(enabled && Boolean(storeId))
  const [submittingMode, setSubmittingMode] = useState<CreationMode | ''>('')
  const [selectingScript, setSelectingScript] = useState(false)
  const [confirmingScript, setConfirmingScript] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const [retryingScriptId, setRetryingScriptId] = useState('')
  const [cancelling, setCancelling] = useState(false)
  const [error, setError] = useState('')
  const [errorAction, setErrorAction] = useState<CreationRequiredAction | null>(null)
  const runRef = useRef<CreationRun | null>(null)
  const refreshingRef = useRef(false)
  const readinessRequestRef = useRef(0)

  useEffect(() => {
    runRef.current = run
  }, [run])

  const persistRun = useCallback((nextRun: CreationRun) => {
    const current = runRef.current
    const sameScriptBatch = Boolean(
      current
      && current.id === nextRun.id
      && current.scriptBatchId
      && current.scriptBatchId === nextRun.scriptBatchId
      && current.scriptAttempt === nextRun.scriptAttempt,
    )
    const nextHasSlotDetail = nextRun.scriptSlots.some(
      slot => Boolean(slot.candidateId || slot.script || slot.failureMessage),
    )
    const hydratedRun = (
      !nextHasSlotDetail
      && current?.scriptSlots.some(slot => Boolean(slot.candidateId || slot.script || slot.failureMessage))
      && sameScriptBatch
    )
      ? {
          ...nextRun,
          scripts: current.scripts,
          scriptSlots: current.scriptSlots,
          scriptSlotCounts: current.scriptSlotCounts,
          scriptBatchStatus: current.scriptBatchStatus,
        }
      : !nextRun.scripts.length && current?.scripts.length && sameScriptBatch
        ? { ...nextRun, scripts: current.scripts }
        : nextRun
    const stored = readStoredSubmission(storageKey)
    if (stored) {
      writeStoredSubmission(storageKey, {
        ...stored,
        run_id: hydratedRun.id,
      })
    }
    runRef.current = hydratedRun
    setRun(hydratedRun)
  }, [storageKey])

  const loadReadiness = useCallback(async (selection?: {
    offerId?: number | null
    platform?: CreationPlatform
    contentMode?: CreationContentMode
    targetDuration?: number
  }) => {
    const requestSequence = ++readinessRequestRef.current
    if (!enabled || !storeId) {
      setReadiness(null)
      setReadinessLoading(false)
      return null
    }
    setReadinessLoading(true)
    setReadinessError('')
    try {
      const params = new URLSearchParams()
      if (selection?.offerId) params.set('offer_id', String(selection.offerId))
      if (selection?.platform) params.set('platform', selection.platform)
      if (selection?.contentMode && selection.contentMode !== 'auto') {
        params.set('content_mode', selection.contentMode)
      }
      if (selection?.targetDuration) {
        params.set('target_duration', String(selection.targetDuration))
      }
      const query = params.toString()
      const next = normalizeReadiness(await api<unknown>(
        `/api/creation-readiness${query ? `?${query}` : ''}`,
      ))
      if (requestSequence === readinessRequestRef.current) setReadiness(next)
      return next
    } catch (reason) {
      if (requestSequence === readinessRequestRef.current) {
        setReadinessError(reason instanceof Error ? reason.message : '创作准备状态读取失败')
      }
      return null
    } finally {
      if (requestSequence === readinessRequestRef.current) setReadinessLoading(false)
    }
  }, [enabled, storeId])

  useEffect(() => {
    void loadReadiness()
  }, [loadReadiness])

  useEffect(() => {
    if (!enabled || !storeId) {
      setRestoring(false)
      return
    }
    let cancelled = false
    const controller = new AbortController()
    setRun(null)
    runRef.current = null
    setRunRecovered(false)
    setRestoring(true)
    setError('')

    const restore = async () => {
      const stored = readStoredSubmission(storageKey)
      try {
        let recovered: CreationRun | null = null
        let storedRecoveryIsTerminal = false
        const discardCancelledRun = (candidate: CreationRun | null) => {
          if (!candidate || !['cancelled', 'canceled'].includes(candidate.status.toLowerCase())) {
            return candidate
          }
          removeStoredSubmission(storageKey)
          storedRecoveryIsTerminal = true
          return null
        }
        if (stored?.run_id) {
          try {
            recovered = discardCancelledRun(
              await loadRunDetail(stored.run_id, controller.signal),
            )
          } catch (reason) {
            if (wasAborted(reason)) return
            if (!(reason instanceof ApiError) || reason.status !== 404) throw reason
          }
        }
        if (cancelled) return
        if (!recovered && !storedRecoveryIsTerminal && stored?.request_id) {
          recovered = discardCancelledRun(
            await findRunByRequestId(stored.request_id, controller.signal),
          )
        }
        if (cancelled) return
        const storedAge = stored
          ? Date.now() - new Date(stored.created_at).getTime()
          : Number.POSITIVE_INFINITY
        const storedIsFresh = Boolean(
          stored && Number.isFinite(storedAge) && storedAge < RECOVERY_WINDOW_MS,
        )
        if (!recovered && !storedRecoveryIsTerminal && stored && storedIsFresh) {
          recovered = discardCancelledRun(
            normalizeCreationRun(await api<unknown>('/api/creation-runs', {
              method: 'POST',
              body: JSON.stringify(stored.payload),
              signal: controller.signal,
            })),
          )
        }
        if (cancelled) return
        if (!recovered) {
          if (stored && !storedIsFresh) removeStoredSubmission(storageKey)
          recovered = await findActiveRun(controller.signal)
        }
        if (!cancelled && recovered) {
          setRunRecovered(true)
          persistRun(recovered)
        }
      } catch (reason) {
        if (wasAborted(reason)) return
        if (!cancelled) {
          setError(
            stored
              ? '上次提交仍保存在本机，暂时没有恢复成功。网络恢复后可继续尝试。'
              : reason instanceof Error ? reason.message : '创作任务恢复失败',
          )
        }
      } finally {
        if (!cancelled) setRestoring(false)
      }
    }

    void restore()
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [enabled, persistRun, storageKey, storeId])

  const refreshRun = useCallback(async () => {
    const current = runRef.current
    if (!current || refreshingRef.current) return current
    refreshingRef.current = true
    try {
      let next: CreationRun | null = null
      if (current.id) {
        next = await loadRunDetail(current.id)
      } else if (current.requestId) {
        next = await findRunByRequestId(current.requestId)
      }
      if (next) {
        persistRun(next)
        setError('')
        setErrorAction(null)
      }
      return next || current
    } catch (reason) {
      if (!(reason instanceof ApiError) || reason.status !== 404) {
        setError(reason instanceof Error ? reason.message : '任务进度更新失败')
      }
      return current
    } finally {
      refreshingRef.current = false
    }
  }, [persistRun])

  const pollingRunKey = (
    isCreationRunActive(run)
    || Boolean(run?.scriptSlots.some(slot => ['queued', 'generating'].includes(slot.status)))
  )
    ? `${run?.id || 'pending'}:${run?.requestId || ''}`
    : ''

  useEffect(() => {
    if (!pollingRunKey) return
    void refreshRun()
    const timer = window.setInterval(() => {
      void refreshRun()
    }, 2500)
    return () => window.clearInterval(timer)
  }, [pollingRunKey, refreshRun])

  const submit = useCallback(async (
    input: Omit<CreationRunPayload, 'request_id' | 'mode'>,
    mode: CreationMode,
  ) => {
    if (
      !enabled
      || submittingMode
      || isCreationRunActive(runRef.current)
      || isCreationRunAwaitingAction(runRef.current)
      || isCreationRunAwaitingScript(runRef.current)
    ) return null
    const requestId = newRequestId()
    const payload: CreationRunPayload = {
      ...input,
      request_id: requestId,
      mode,
    }
    const stored: StoredCreationSubmission = {
      version: 1,
      store_id: storeId,
      request_id: requestId,
      payload,
      created_at: new Date().toISOString(),
    }

    // Persist before the request. A repeated POST uses the same idempotency key.
    if (!writeStoredSubmission(storageKey, stored)) {
      setError('浏览器无法安全保存本次提交，请关闭无痕模式或释放网站存储空间后再试。')
      return null
    }
    setSubmittingMode(mode)
    setRun(null)
    runRef.current = null
    setRunRecovered(false)
    setError('')
    setErrorAction(null)
    try {
      const next = normalizeCreationRun(await api<unknown>('/api/creation-runs', {
        method: 'POST',
        body: JSON.stringify(payload),
      }))
      if (!next) throw new Error('任务已提交，但服务端没有返回可识别的任务编号')
      persistRun(next)
      return next
    } catch (reason) {
      try {
        const recovered = await findRunByRequestId(requestId)
        if (recovered) {
          persistRun(recovered)
          return recovered
        }
      } catch {
        // Keep the original error and the local idempotent payload for later recovery.
      }
      if (reason instanceof ApiError) {
        const payloadRecord = reason.payload
        const activeRun = normalizeCreationRun(payloadRecord.run)
        if (activeRun) {
          const hydrated = await loadRunDetail(activeRun.id).catch(() => activeRun)
          persistRun(hydrated || activeRun)
          removeStoredSubmission(storageKey)
          setError('')
          return hydrated || activeRun
        }
        setErrorAction(normalizeRequiredAction(
          payloadRecord.required_action,
          {
            code: payloadRecord.action_code,
            path: payloadRecord.action_path,
            label: payloadRecord.action_label,
            message: reason.message,
          },
        ))
        if (reason.status >= 400 && reason.status < 500 && ![408, 409, 429].includes(reason.status)) {
          removeStoredSubmission(storageKey)
        }
      }
      setError(
        reason instanceof ApiError
          ? reason.message
          : '提交结果暂时没有返回。请求已安全保存在本机，可点击“恢复任务”继续确认。',
      )
      return null
    } finally {
      setSubmittingMode('')
    }
  }, [enabled, persistRun, storageKey, storeId, submittingMode])

  const recover = useCallback(async () => {
    const stored = readStoredSubmission(storageKey)
    if (!stored) {
      setError('本机没有等待恢复的提交。')
      return null
    }
    setRestoring(true)
    setError('')
    try {
      let next = await findRunByRequestId(stored.request_id)
      if (!next) {
        next = normalizeCreationRun(await api<unknown>('/api/creation-runs', {
          method: 'POST',
          body: JSON.stringify(stored.payload),
        }))
      }
      if (!next) throw new Error('暂时没有找到对应任务')
      setRunRecovered(true)
      persistRun(next)
      return next
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '任务恢复失败')
      return null
    } finally {
      setRestoring(false)
    }
  }, [persistRun, storageKey])

  const selectScript = useCallback(async (
    scriptIndex: number,
    scriptId: string,
    maxVideoCoinCost = 0,
  ) => {
    const current = runRef.current
    if (!current || selectingScript) return null
    const readySlot = current.scriptSlots.find(slot => (
      slot.status === 'ready'
      && Boolean(slot.script?.scriptText.trim())
      && (
        slot.candidateId === scriptId
        || slot.script?.id === scriptId
        || slot.index === scriptIndex
      )
    ))
    if (!readySlot) {
      setError('这条脚本还没有完整生成，请选择标记为“已完成”的脚本')
      return null
    }
    setSelectingScript(true)
    setError('')
    setErrorAction(null)
    try {
      const response = await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/select-script`,
        {
          method: 'POST',
          body: JSON.stringify({
            candidate_id: scriptId,
            index: scriptIndex,
            script_index: scriptIndex,
            selected_index: scriptIndex,
            selected_idea_index: scriptIndex,
            idea_index: scriptIndex,
            script_id: scriptId,
            max_video_coin_cost: maxVideoCoinCost,
          }),
        },
      )
      const next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      return next
    } catch (reason) {
      if (reason instanceof ApiError) {
        setErrorAction(normalizeRequiredAction(reason.payload.required_action, {
          message: reason.message,
        }))
      }
      setError(reason instanceof Error ? reason.message : '脚本选择失败')
      return null
    } finally {
      setSelectingScript(false)
    }
  }, [persistRun, refreshRun, selectingScript])

  const confirmScriptDialogue = useCallback(async (
    candidateId: string,
    sourceHash: string,
    dialogueSegments: CreationDialogueEdit[],
    visualBrief: string,
  ) => {
    const current = runRef.current
    const normalizedCandidateId = candidateId.trim()
    const normalizedSourceHash = sourceHash.trim()
    const normalizedSegments = dialogueSegments.map(segment => ({
      segment_id: segment.segmentId.trim(),
      exact_text: segment.exactText.trim(),
    }))
    const normalizedVisualBrief = visualBrief.trim()
    if (!current || confirmingScript) return null
    if (
      !normalizedCandidateId
      || !normalizedSourceHash
      || normalizedSegments.length < 2
      || normalizedSegments.length > 6
      || normalizedSegments.some(segment => !segment.segment_id || !segment.exact_text)
      || new Set(normalizedSegments.map(segment => segment.segment_id)).size
        !== normalizedSegments.length
      || normalizedVisualBrief.length < 4
      || normalizedVisualBrief.length > 600
    ) {
      setError('台词或画面想法不完整，请恢复 AI 原稿后再确认')
      return null
    }
    if (
      current.scriptEdit
      && current.scriptEdit.candidateId
      && current.scriptEdit.candidateId !== normalizedCandidateId
    ) {
      setError('当前选中的脚本已经变化，请返回脚本列表重新确认')
      return null
    }
    if (
      current.scriptEdit?.sourceHash
      && current.scriptEdit.sourceHash !== normalizedSourceHash
    ) {
      setError('AI 原稿已经更新，请刷新脚本后再确认这版台词')
      return null
    }
    setConfirmingScript(true)
    setError('')
    setErrorAction(null)
    try {
      const response = await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/confirm-script`,
        {
          method: 'POST',
          body: JSON.stringify({
            candidate_id: normalizedCandidateId,
            source_hash: normalizedSourceHash,
            dialogue_segments: normalizedSegments,
            visual_brief: normalizedVisualBrief,
          }),
        },
      )
      let next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      if (
        next?.selectionConfirmed
        && !productionPreparationFinished(next)
      ) {
        const deadline = Date.now() + PRODUCTION_PREP_WAIT_MS
        while (Date.now() < deadline) {
          await wait(350)
          try {
            const refreshed = await loadRunDetail(current.id)
            if (!refreshed) break
            next = refreshed
            persistRun(refreshed)
            if (productionPreparationFinished(refreshed)) break
          } catch {
            // The script is already confirmed. ProductionPage polling will
            // continue safely if this short hand-off refresh is interrupted.
            break
          }
        }
      }
      return next
    } catch (reason) {
      if (reason instanceof ApiError) {
        setErrorAction(normalizeRequiredAction(reason.payload.required_action, {
          message: reason.message,
        }))
      }
      setError(reason instanceof Error ? reason.message : '最终台词确认失败')
      return null
    } finally {
      setConfirmingScript(false)
    }
  }, [confirmingScript, persistRun, refreshRun])

  const rewriteScriptSegment = useCallback(async (
    request: CreationSegmentRewriteRequest,
  ) => {
    const current = runRef.current
    if (!current) return null
    setError('')
    try {
      return await api<CreationSegmentRewriteResponse>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/rewrite-segment`,
        {
          method: 'POST',
          body: JSON.stringify({
            candidate_id: request.candidateId,
            source_hash: request.sourceHash,
            target_kind: request.targetKind,
            segment_id: request.segmentId,
            segment_text: request.segmentText,
            selected_text: request.selectedText,
            instruction: request.instruction,
          }),
        },
      )
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'AI 暂时没能修改这段文字')
      return null
    }
  }, [])

  const rewriteWholeScript = useCallback(async (
    request: CreationWholeRewriteRequest,
  ) => {
    const current = runRef.current
    if (!current) return null
    setError('')
    try {
      return await api<CreationWholeRewriteResponse>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/rewrite-script`,
        {
          method: 'POST',
          body: JSON.stringify({
            candidate_id: request.candidateId,
            source_hash: request.sourceHash,
            rewrite_action: request.action,
            segments: request.segments.map(segment => ({
              segment_id: segment.segmentId,
              exact_text: segment.exactText,
            })),
            visual_brief: request.visualBrief,
            instruction: request.instruction,
            history: request.history,
          }),
        },
      )
    } catch (reason) {
      setError(reason instanceof Error
        ? reason.message
        : request.action === 'discuss'
          ? 'AI 暂时没能分析这条脚本'
          : 'AI 暂时没能生成整版修改')
      return null
    }
  }, [])

  const retry = useCallback(async () => {
    const current = runRef.current
    if (!current || retrying) return null
    setRetrying(true)
    setError('')
    setErrorAction(null)
    try {
      const response = await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/retry`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      const next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      return next
    } catch (reason) {
      if (reason instanceof ApiError) {
        setErrorAction(normalizeRequiredAction(reason.payload.required_action, {
          message: reason.message,
        }))
      }
      setError(reason instanceof Error ? reason.message : '重新尝试失败')
      return null
    } finally {
      setRetrying(false)
    }
  }, [persistRun, refreshRun, retrying])

  const reopenScript = useCallback(async () => {
    const current = runRef.current
    if (!current || retrying) return null
    setRetrying(true)
    setError('')
    setErrorAction(null)
    try {
      const response = await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/edit-script`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      const next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      return next
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '暂时无法返回修改脚本')
      return null
    } finally {
      setRetrying(false)
    }
  }, [persistRun, refreshRun, retrying])

  const retryScriptSlot = useCallback(async (candidateId: string) => {
    const current = runRef.current
    const normalizedCandidateId = candidateId.trim()
    if (
      !current
      || !current.scriptBatchId
      || !normalizedCandidateId
      || retryingScriptId
    ) return null
    const failedSlot = current.scriptSlots.find(
      slot => slot.candidateId === normalizedCandidateId && slot.status === 'failed',
    )
    if (!failedSlot) return null

    setRetryingScriptId(normalizedCandidateId)
    setError('')
    setErrorAction(null)
    persistRun({
      ...current,
      status: 'generating_scripts',
      scriptSlots: current.scriptSlots.map(slot => (
        slot.candidateId === normalizedCandidateId
          ? {
              ...slot,
              status: 'generating',
              failureCategory: '',
              failureMessage: '',
              retryable: false,
            }
          : slot
      )),
      scriptSlotCounts: {
        ...current.scriptSlotCounts,
        failed: Math.max(0, current.scriptSlotCounts.failed - 1),
        generating: current.scriptSlotCounts.generating + 1,
      },
    })
    try {
      const response = await api<unknown>(
        `/api/script-batches/${encodeURIComponent(current.scriptBatchId)}/candidates/${encodeURIComponent(normalizedCandidateId)}/retry`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      const next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      return next
    } catch (reason) {
      persistRun(current)
      setError(reason instanceof Error ? reason.message : '这条脚本暂时无法重写')
      return null
    } finally {
      setRetryingScriptId('')
    }
  }, [persistRun, refreshRun, retryingScriptId])

  const cancel = useCallback(async () => {
    const current = runRef.current
    if (!current || cancelling) return false
    setCancelling(true)
    setError('')
    setErrorAction(null)
    try {
      await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/cancel`,
        {
          method: 'POST',
          body: JSON.stringify({ reason: '用户准备重新填写门店要求' }),
        },
      )
      removeStoredSubmission(storageKey)
      runRef.current = null
      setRun(null)
      setRunRecovered(false)
      return true
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '暂时无法放弃当前脚本')
      return false
    } finally {
      setCancelling(false)
    }
  }, [cancelling, storageKey])

  const resume = useCallback(async (
    maxVideoCoinCost: number,
    maxScriptCoinCost = 0,
    payload: CreationResumePayload = {},
  ) => {
    const current = runRef.current
    if (!current || retrying) return null
    setRetrying(true)
    setError('')
    setErrorAction(null)
    try {
      const response = await api<unknown>(
        `/api/creation-runs/${encodeURIComponent(current.id)}/resume`,
        {
          method: 'POST',
          body: JSON.stringify({
            max_video_coin_cost: maxVideoCoinCost,
            max_script_coin_cost: maxScriptCoinCost,
            run_revision: current.updatedAt,
            ...payload,
          }),
        },
      )
      const next = normalizeCreationRun(response) || await refreshRun()
      if (next) persistRun(next)
      return next
    } catch (reason) {
      if (reason instanceof ApiError) {
        setErrorAction(normalizeRequiredAction(reason.payload.required_action, {
          message: reason.message,
        }))
      }
      setError(reason instanceof Error ? reason.message : '继续制作失败')
      return null
    } finally {
      setRetrying(false)
    }
  }, [persistRun, refreshRun, retrying])

  const dismissRun = useCallback(() => {
    removeStoredSubmission(storageKey)
    setRun(null)
    runRef.current = null
    setRunRecovered(false)
    setError('')
    setErrorAction(null)
  }, [storageKey])

  const forgetStoredSubmission = useCallback(() => {
    removeStoredSubmission(storageKey)
  }, [storageKey])

  const clearError = useCallback(() => {
    setError('')
    setErrorAction(null)
  }, [])

  return {
    readiness,
    readinessLoading,
    readinessError,
    loadReadiness,
    run,
    runRecovered,
    restoring,
    submittingMode,
    selectingScript,
    confirmingScript,
    retrying,
    retryingScriptId,
    cancelling,
    error,
    errorAction,
    submit,
    recover,
    refreshRun,
    selectScript,
    rewriteScriptSegment,
    rewriteWholeScript,
    confirmScriptDialogue,
    cancel,
    retry,
    reopenScript,
    retryScriptSlot,
    resume,
    dismissRun,
    forgetStoredSubmission,
    clearError,
  }
}
