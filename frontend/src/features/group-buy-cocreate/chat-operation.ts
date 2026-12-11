import type { CoCreateChatOperation } from './types'

export const activeChatStatuses = new Set<CoCreateChatOperation['status']>([
  'queued',
  'running',
  'repairing',
  'retrying',
  'cancel_requested',
])

export function isChatOperationActive(operation: CoCreateChatOperation | null | undefined) {
  return Boolean(operation && activeChatStatuses.has(operation.status))
}

export function isPlainChatReplyOperation(
  operation: CoCreateChatOperation | null | undefined,
) {
  return Boolean(
    operation
      && operation.stale !== true
      && ['discussion', 'clarification'].includes(operation.response_type || ''),
  )
}

export function shouldShowChatOperationBubble(
  operation: CoCreateChatOperation | null | undefined,
  assistantMessageDelivered: boolean,
) {
  if (!operation) return false
  if (operation.status !== 'succeeded') return true
  const hasAssistantIdentity = operation.assistant_message_id != null
    && String(operation.assistant_message_id).trim() !== ''
  return !(
    isPlainChatReplyOperation(operation)
      && hasAssistantIdentity
      && assistantMessageDelivered
  )
}

function failureCode(operation: CoCreateChatOperation) {
  return (operation.failure_code || operation.error_code || '').trim().toLowerCase()
}

function repairKind(operation: CoCreateChatOperation) {
  const value = `${operation.repair_kind || ''} ${operation.next_action || ''} ${failureCode(operation)}`.toLowerCase()
  if (/too_long|too_dense|speech_budget|dialogue_length|compact|shorten/.test(value)) {
    return 'compact'
  }
  if (/visual_timeline|target_duration|timeline_allocation/.test(value)) {
    return 'timeline'
  }
  if (/partition|boundary|pause|seam|stitch|dialogue_timeline|duration_extension_incomplete/.test(value)) {
    return 'pause'
  }
  return operation.retry_mode === 'repair' ? 'generic' : null
}

function repairProgressCopy(operation: CoCreateChatOperation) {
  const kind = repairKind(operation)
  const round = Math.max(0, Math.round(operation.repair_round || 0))
  return {
    title: kind === 'compact'
      ? '口播稍长，正在自动精简'
      : kind === 'pause'
        ? '正在重新安排口播停顿'
        : kind === 'timeline'
          ? '正在重新安排画面与口播时间'
        : '正在检查并修正口播安排',
    detail: `${round ? `正在进行第 ${round} 次自动修正。` : ''}左侧原稿保持不变，修好后再给你确认。`,
  }
}

function roundedSeconds(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return null
  return Math.max(1, Math.round(numeric))
}

function failureCopy(operation: CoCreateChatOperation) {
  const category = (operation.error_category || '').trim().toLowerCase()
  const code = failureCode(operation)
  const details = operation.error_details || {}
  const targetSeconds = roundedSeconds(details.target_seconds)
  const estimatedSeconds = roundedSeconds(details.estimated_seconds)
  const overflowSeconds = roundedSeconds(details.overflow_seconds)
    || (estimatedSeconds && targetSeconds && estimatedSeconds > targetSeconds
      ? estimatedSeconds - targetSeconds
      : null)
  const segmentIndex = Math.max(0, Math.round(Number(details.segment_index) || 0))

  if (/script_too_long|dialogue_too_dense|speech_budget|dialogue_length/.test(code)) {
    const segmentSeconds = roundedSeconds(details.segment_duration_seconds)
    const actualUnits = Math.max(0, Math.round(Number(details.actual_units) || 0))
    if (/dialogue_too_dense/.test(code) && segmentSeconds && actualUnits) {
      return `${segmentIndex ? `第 ${segmentIndex} 段` : '这段'}有 ${actualUnits} 个有效口播字，只安排了 ${segmentSeconds} 秒，语速会太赶。左侧原稿没有变化。`
    }
    if (estimatedSeconds && targetSeconds) {
      return `这版口播预计需要约 ${estimatedSeconds} 秒，目标是 ${targetSeconds} 秒${overflowSeconds ? `，大约多出 ${overflowSeconds} 秒` : ''}。左侧原稿没有变化。`
    }
    return `${segmentIndex ? `第 ${segmentIndex} 段` : '这版'}口播按当前时长会说得太赶。左侧原稿没有变化。`
  }
  if (/dialogue_generation_partition_invalid|partition|boundary|pause|seam|stitch/.test(code)) {
    return `${segmentIndex ? `第 ${segmentIndex} 段口播` : '口播'}没有在视频拼接位置留出自然停顿。左侧原稿没有变化。`
  }
  if (/timeline|duration_extension_incomplete/.test(code)) {
    return `${segmentIndex ? `第 ${segmentIndex} 段` : '这版'}画面与口播时间没有安排完整。左侧原稿没有变化。`
  }
  if (/timeout|timed_out|deadline/.test(category)) {
    return 'AI 这次响应超时了，左侧原稿没有变化。可以再试一次。'
  }
  if (/busy|capacity|overload|rate|queue/.test(category)) {
    return 'AI 服务现在比较忙，左侧原稿没有变化。稍后可以再试一次。'
  }
  if (/network|connection|transport/.test(category)) {
    return '连接 AI 服务时中断了，左侧原稿没有变化。可以再试一次。'
  }
  if (category === 'invalid_response') {
    return 'AI 这次没有整理出可用的完整方案，左侧原稿没有变化。可以再试一次。'
  }
  if (/content|safety|policy|validation/.test(category)) {
    return '这次要求没有通过处理，左侧原稿没有变化。换一种说法后再试。'
  }
  if (/provider|server|internal|upstream/.test(category)) {
    return 'AI 服务暂时没有完成这次修改，左侧原稿没有变化。可以再试一次。'
  }
  if (/interrupted|dispatch/.test(category)) {
    return '这次 AI 任务没有完整启动，左侧原稿没有变化。可以再试一次。'
  }
  if (/ai_model_unavailable|missing_api_key/.test(category)) {
    return 'AI 服务还没有配置好，左侧原稿没有变化。请联系管理员检查后再试。'
  }
  return '这次修改没有完成，左侧原稿没有变化。可以再试一次。'
}

function failureTitle(operation: CoCreateChatOperation) {
  const kind = repairKind(operation)
  if (kind === 'compact') return '口播还是稍长'
  if (kind === 'pause') return '口播停顿还没排好'
  if (kind === 'timeline') return '画面与口播时间还没排好'
  return '这次修改没有完成'
}

export interface ChatOperationPresentation {
  tone: 'working' | 'success' | 'warning' | 'error'
  title: string
  detail: string
  active: boolean
  canCancel: boolean
  canRetry: boolean
  canRefresh: boolean
  retryLabel: string
}

export function chatOperationPresentation(
  operation: CoCreateChatOperation,
  hasPendingChanges: boolean,
  changeCount: number,
): ChatOperationPresentation {
  const statusMessage = operation.status_message?.trim()
  const repair = repairKind(operation)
  const repairProgress = repairProgressCopy(operation)
  if (operation.status === 'queued') {
    if (operation.retry_mode === 'repair' || repair) {
      return {
        tone: 'working',
        ...repairProgress,
        active: true,
        canCancel: true,
        canRetry: false,
        canRefresh: false,
        retryLabel: '自动精简并重排',
      }
    }
    const queuedAgain = operation.attempt > 0
      || /busy|queue|繁忙|排队/i.test(statusMessage || '')
    return {
      tone: 'working',
      title: queuedAgain ? 'AI 服务繁忙，已经排队等待' : '已经收到，正在准备修改',
      detail: statusMessage || '左侧原稿会保持不变，AI 完成后会自动显示建议。',
      active: true,
      canCancel: true,
      canRetry: false,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'running' || operation.status === 'repairing') {
    if (operation.status === 'repairing' || operation.retry_mode === 'repair' || repair) {
      return {
        tone: 'working',
        ...repairProgress,
        active: true,
        canCancel: true,
        canRetry: false,
        canRefresh: false,
        retryLabel: '自动精简并重排',
      }
    }
    return {
      tone: 'working',
      title: '正在按你的需求调整',
      detail: statusMessage || '正在重新整理画面、口播和时长，请稍等。',
      active: true,
      canCancel: true,
      canRetry: false,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'retrying') {
    if (operation.retry_mode === 'repair' || repair) {
      return {
        tone: 'working',
        ...repairProgress,
        active: true,
        canCancel: true,
        canRetry: false,
        canRefresh: false,
        retryLabel: '自动精简并重排',
      }
    }
    const busy = /busy|capacity|overload|rate|queue|繁忙|排队/i.test(
      `${operation.error_category || ''} ${statusMessage || ''}`,
    )
    return {
      tone: 'warning',
      title: busy ? 'AI 服务繁忙，正在重新排队' : '这次响应有点慢，正在自动重试',
      detail: statusMessage
        || `正在进行第 ${Math.max(1, operation.attempt)} 次尝试，最多 ${operation.max_attempts} 次。`,
      active: true,
      canCancel: true,
      canRetry: false,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'cancel_requested') {
    return {
      tone: 'warning',
      title: '正在停止这次生成',
      detail: '停止完成后会保留左侧原稿，不会同步这一轮修改。',
      active: true,
      canCancel: false,
      canRetry: false,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'cancelled') {
    return {
      tone: 'warning',
      title: '这次生成已停止',
      detail: '左侧原稿没有变化。需要时可以重新生成同一个要求。',
      active: false,
      canCancel: false,
      canRetry: true,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'succeeded') {
    return {
      tone: 'success',
      title: hasPendingChanges ? `修改建议已完成 · ${changeCount} 处` : 'AI 已完成这次回复',
      detail: operation.stale
        ? '生成期间左侧原稿已经更新，这一轮回复不会覆盖当前稿。可以继续提出新的要求。'
        : hasPendingChanges
        ? '左侧已生成完整 AI 新稿，可以和当前稿对照；确认前不会覆盖。'
        : statusMessage || '这次没有生成需要覆盖左侧的新修改，可以继续沟通。',
      active: false,
      canCancel: false,
      canRetry: false,
      canRefresh: false,
      retryLabel: '再试一次',
    }
  }
  if (operation.status === 'unknown') {
    return {
      tone: 'warning',
      title: '请求状态还没确认',
      detail: operation.status_message?.trim()
        || '网络刚才中断了，暂时无法确认 AI 是否已经收到。请刷新状态，左侧原稿不会自动改变。',
      active: false,
      canCancel: false,
      canRetry: false,
      canRefresh: true,
      retryLabel: '再试一次',
    }
  }
  return {
    tone: 'error',
    title: failureTitle(operation),
    detail: failureCopy(operation),
    active: false,
    canCancel: false,
    canRetry: operation.retryable,
    canRefresh: false,
    retryLabel: repair ? '自动精简并重排' : '再试一次',
  }
}
