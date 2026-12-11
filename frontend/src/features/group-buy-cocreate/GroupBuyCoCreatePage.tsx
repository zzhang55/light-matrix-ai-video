import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '../../api/client'
import {
  applyCoCreateRevision,
  cancelCoCreateChatOperation,
  countSpeechUnits,
  confirmCoCreateDirectorPlan,
  confirmCoCreateScript,
  createCoCreateSession,
  discardPendingCoCreateDraft,
  getCoCreateMessages,
  getCoCreateSession,
  normalizeChatOperation,
  reopenCoCreateProduction,
  retryCoCreateChatOperation,
  saveCoCreateDraft,
  savePendingCoCreateDraft,
  sendCoCreateMessage,
} from './api'
import { ChatOperationBubble } from './ChatOperationBubble'
import {
  isChatOperationActive,
  isPlainChatReplyOperation,
  shouldShowChatOperationBubble,
} from './chat-operation'
import { DualTrackTimeline, RevisionComparisonTimeline } from './DualTrackTimeline'
import { GroupBuyMaterialPreparation } from './GroupBuyMaterialPreparation'
import { ProgressiveAssistantMessage } from './ProgressiveAssistantMessage'
import { buildProposalDiff } from './ProposalDiff'
import type {
  CoCreateApplySection,
  CoCreateChatOperation,
  CoCreateDirectorPlanUpdate,
  CoCreateDialogueSegment,
  CoCreateMessage,
  CoCreateMessageSubmission,
  CoCreateProductionQuote,
  CoCreateRevision,
  CoCreateSessionId,
  CoCreateSessionSnapshot,
  CoCreateVisualBeat,
  GroupBuyCoCreatePageProps,
} from './types'
import './group-buy-cocreate.css'

type MobilePane = 'script' | 'chat'
type SaveState = 'idle' | 'saving' | 'saved' | 'error'
const NATURAL_SPEECH_UNITS_PER_SECOND = 4.1
const MAX_SPEECH_UNITS_PER_SECOND = 6
const SYNC_UNDO_WINDOW_MS = 12_000
const APPLY_SECTIONS: CoCreateApplySection[] = ['dialogue', 'visual', 'meta']

interface SyncUndoState {
  revision: CoCreateRevision
  expiresAt: number
}

interface DeferredLeaveIntent {
  action: () => void
  waitedForInitialSubmission: boolean
  waitedForWrite: boolean
}

const quickInstructions = [
  '你觉得现在最该先改哪里？',
  '第二句从热敷画面开始',
  '开头更直接一点，先说顾客最关心的问题',
]

const sectionLabels: Record<CoCreateApplySection, string> = {
  dialogue: '口播',
  visual: '画面',
  meta: '标题与时长',
}

function requestId(prefix: string) {
  const uuid = typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `${prefix}-${uuid}`.slice(0, 96)
}

function errorText(reason: unknown, fallback: string) {
  if (reason instanceof ApiError) {
    if (blockingTaskPath(reason)) return reason.message || fallback
    if (reason.status === 409) return `${reason.message} 页面已帮你保留当前输入，可以刷新后继续。`
    return reason.message || fallback
  }
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}

function internalPath(value: unknown) {
  const path = typeof value === 'string' ? value.trim() : ''
  if (!path.startsWith('/') || path.startsWith('//')) return ''
  return path.replace(/^\/react(?=\/|$)/, '') || '/'
}

function blockingTaskPath(reason: unknown) {
  if (!(reason instanceof ApiError) || reason.status !== 409) return ''
  const details = record(reason.payload.details)
  const blockingRun = record(details.blocking_run || reason.payload.blocking_run)
  return internalPath(
    blockingRun.task_path
      || blockingRun.active_path
      || details.active_path
      || reason.payload.active_path,
  )
}

function mergeDirectorUpdate(
  current: CoCreateSessionSnapshot,
  update: CoCreateDirectorPlanUpdate,
) {
  const next = update.snapshot
  return {
    ...current,
    ...next,
    session: next ? { ...current.session, ...next.session } : current.session,
    current_revision: next?.current_revision || current.current_revision,
    pending_revision: next?.pending_revision ?? current.pending_revision,
    confirmed_revision: next?.confirmed_revision ?? current.confirmed_revision,
    handoff: next?.handoff ?? current.handoff,
    director_plan: update.director_plan || next?.director_plan || current.director_plan || null,
    execution_plan: update.execution_plan || next?.execution_plan || current.execution_plan || null,
    production_preparation: update.production_preparation
      || next?.production_preparation
      || current.production_preparation
      || null,
  }
}

function revisionSegments(revision: CoCreateRevision | null | undefined) {
  return revision?.dialogue_segments?.length
    ? revision.dialogue_segments
    : [{ segment_id: 'opening', label: '口播', exact_text: '', start: 0, end: 15 }]
}

function revisionVisualBeats(revision: CoCreateRevision | null | undefined) {
  return revision?.visual_beats?.length ? revision.visual_beats : []
}

function revisionLabel(revision: CoCreateRevision | null | undefined) {
  if (!revision) return '尚未形成脚本'
  return `第 ${revision.revision} 版`
}

function formatTime(value?: string) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function secondsText(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function messageKey(message: CoCreateMessage, index: number) {
  return String(message.id || message.client_message_id || `${message.role}-${index}`)
}

function sameCoCreateMessage(left: CoCreateMessage, right: CoCreateMessage) {
  return left.id === right.id
    && left.client_message_id === right.client_message_id
    && left.role === right.role
    && left.kind === right.kind
    && left.content === right.content
    && left.operation_status === right.operation_status
    && left.operation_request_id === right.operation_request_id
    && left.error_category === right.error_category
    && left.error_code === right.error_code
    && left.created_at === right.created_at
    && left.optimistic === right.optimistic
}

function mergeCoCreateMessages(
  current: CoCreateMessage[],
  incoming: CoCreateMessage[],
) {
  const merged = new Map<string, CoCreateMessage>()
  ;[...current, ...incoming].forEach((message, index) => {
    const identity = message.client_message_id
      ? `client:${message.client_message_id}`
      : message.id != null
        ? `id:${message.id}`
        : `local:${message.role}:${message.created_at || index}:${message.content}`
    merged.set(identity, message)
  })
  const next = [...merged.values()].sort((left, right) => {
    const leftTime = new Date(left.created_at || 0).getTime()
    const rightTime = new Date(right.created_at || 0).getTime()
    return leftTime - rightTime
  })
  return next.length === current.length
    && next.every((message, index) => sameCoCreateMessage(message, current[index]))
    ? current
    : next
}

async function getCoCreateMessageHistory(sessionId: CoCreateSessionId) {
  const items: CoCreateMessage[] = []
  let cursor: string | null = null
  for (let pageNumber = 0; pageNumber < 100; pageNumber += 1) {
    const page = await getCoCreateMessages(sessionId, cursor)
    items.push(...page.items)
    const nextCursor = page.next_cursor || null
    if (!page.has_more || !nextCursor || nextCursor === cursor) {
      return { items, next_cursor: nextCursor, has_more: false }
    }
    cursor = nextCursor
  }
  return { items, next_cursor: cursor, has_more: true }
}

function matchesChatOperation(
  operation: CoCreateChatOperation | null | undefined,
  operationRequestId: string,
  clientMessageId?: string,
) {
  if (!operation) return false
  return operation.request_id === operationRequestId
    || Boolean(
      clientMessageId
        && operation.client_message_id
        && operation.client_message_id === clientMessageId,
    )
}

function normalizeConfirmationText(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/[\s，,。.!！?？、；;：:“”'"（）()【】\[\]]/gu, '')
}

function isExplicitSyncConfirmation(value: string) {
  return new Set([
    '好就这样',
    '就这样',
    '按这个改',
    '就按这个改',
    '同步到左边',
    '全部应用',
    '应用这版',
  ]).has(normalizeConfirmationText(value))
}

function sectionListText(sections: CoCreateApplySection[]) {
  return sections.map(section => sectionLabels[section]).join('、')
}

function naturalSectionListText(sections: CoCreateApplySection[]) {
  const labels = sections.map(section => sectionLabels[section])
  if (labels.length <= 1) return labels[0] || ''
  return `${labels.slice(0, -1).join('、')}和${labels.at(-1)}`
}

function snapshotStoreName(snapshot: CoCreateSessionSnapshot | null, fallback?: string) {
  return String(snapshot?.session.store_snapshot?.name || fallback || '已确认门店')
}

function snapshotOfferName(snapshot: CoCreateSessionSnapshot | null, fallback?: string) {
  return String(snapshot?.session.offer_snapshot?.name || fallback || '已确认团购')
}

function snapshotOfferDetail(snapshot: CoCreateSessionSnapshot | null) {
  const offer = snapshot?.session.offer_snapshot
  if (!offer) return ''
  return String(offer.price_text || offer.deal_price || offer.service_duration || '')
}

function LoadingWorkspace() {
  return (
    <div className="gcc-page" aria-busy="true" aria-label="正在打开共创工作台">
      <div className="gcc-loading__top" />
      <div className="gcc-loading__grid">
        <div className="gcc-loading__panel"><i /><i /><i /><i /></div>
        <div className="gcc-loading__panel gcc-loading__panel--chat"><i /><i /><i /></div>
      </div>
    </div>
  )
}

function StartWorkspace({
  brief,
  setBrief,
  storeName,
  offerName,
  loading,
  error,
  onStart,
}: {
  brief: string
  setBrief: (value: string) => void
  storeName?: string
  offerName?: string
  loading: boolean
  error: string
  onStart: (noIdea: boolean) => void
}) {
  return (
    <section className="gcc-start" aria-labelledby="gcc-start-title">
      <div className="gcc-start__context">
        <span>本次已绑定</span>
        <b>{storeName || '当前门店'}</b>
        <small>{offerName || '当前团购项目'}</small>
      </div>
      <div className="gcc-start__copy">
        <span className="gcc-section-label">团购 AI 共创</span>
        <h1 id="gcc-start-title">先告诉我，这条视频想怎么说</h1>
        <p>一句话就可以。进入后，画面与口播会一直放在左边，你可以边聊边改，AI 的建议不会直接覆盖你的内容。</p>
      </div>
      <label className="gcc-start__field">
        <span>这条视频的想法</span>
        <textarea
          autoFocus
          value={brief}
          maxLength={300}
          placeholder="比如：面向附近上班族，开头直接说久坐肩颈紧的问题，语气真诚一点"
          onChange={event => setBrief(event.target.value)}
          disabled={loading}
        />
      </label>
      {error && <div className="gcc-alert gcc-alert--error" role="alert">{error}</div>}
      <div className="gcc-start__actions">
        <button
          type="button"
          className="gcc-button gcc-button--primary"
          disabled={loading || !brief.trim()}
          onClick={() => onStart(false)}
        >
          {loading ? '正在准备工作台…' : '带着这个想法开始'}
        </button>
        <button
          type="button"
          className="gcc-button gcc-button--secondary"
          disabled={loading}
          onClick={() => onStart(true)}
        >
          我没想法，先帮我写一版
        </button>
      </div>
    </section>
  )
}

export function GroupBuyCoCreatePage({
  sessionId: sessionIdProp,
  storeId,
  offerId,
  expectedOfferVersion,
  initialBrief = '',
  storeName,
  offerName,
  billingName = '光影点',
  onSessionCreated,
  onChangeContext,
  onOpenMaterials,
  onOpenWorks,
  renderHandoff,
}: GroupBuyCoCreatePageProps) {
  const params = useParams<{ sessionId?: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const routeSessionId = sessionIdProp ?? params.sessionId ?? null
  const returnSource = internalPath(record(location.state).from).split(/[?#]/u)[0]
  const returnToWorks = returnSource === '/jobs'
  const returnPath = returnToWorks ? '/jobs' : '/group-buy'
  const returnLabel = returnToWorks ? '返回创作与作品' : '返回团购引流'
  const [activeSessionId, setActiveSessionId] = useState<CoCreateSessionId | null>(routeSessionId)
  const [snapshot, setSnapshot] = useState<CoCreateSessionSnapshot | null>(null)
  const [messages, setMessages] = useState<CoCreateMessage[]>([])
  const [loading, setLoading] = useState(Boolean(routeSessionId))
  const [starting, setStarting] = useState(false)
  const [startBrief, setStartBrief] = useState(initialBrief)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [title, setTitle] = useState('')
  const [segments, setSegments] = useState<CoCreateDialogueSegment[]>([])
  const [visualBeats, setVisualBeats] = useState<CoCreateVisualBeat[]>([])
  const [targetDuration, setTargetDuration] = useState(15)
  const [visualBrief, setVisualBrief] = useState('')
  const [dirty, setDirty] = useState(false)
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [chatInput, setChatInput] = useState('')
  const [submittingMessage, setSubmittingMessage] = useState(false)
  const [chatOperation, setChatOperation] = useState<CoCreateChatOperation | null>(null)
  const [progressiveAssistantMessageId, setProgressiveAssistantMessageId] = useState('')
  const [stoppingChat, setStoppingChat] = useState(false)
  const [retryingChat, setRetryingChat] = useState(false)
  const [refreshingChat, setRefreshingChat] = useState(false)
  const [applying, setApplying] = useState(false)
  const [discarding, setDiscarding] = useState(false)
  const [undoing, setUndoing] = useState(false)
  const [syncFeedback, setSyncFeedback] = useState<CoCreateApplySection[]>([])
  const [syncUndo, setSyncUndo] = useState<SyncUndoState | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [confirmingDirector, setConfirmingDirector] = useState(false)
  const [reopeningProduction, setReopeningProduction] = useState(false)
  const [blockingPath, setBlockingPath] = useState('')
  const [mobilePane, setMobilePane] = useState<MobilePane>('script')
  const [pendingTitle, setPendingTitle] = useState('')
  const [pendingSegments, setPendingSegments] = useState<CoCreateDialogueSegment[]>([])
  const [pendingVisualBeats, setPendingVisualBeats] = useState<CoCreateVisualBeat[]>([])
  const [pendingTargetDuration, setPendingTargetDuration] = useState(15)
  const [pendingVisualBrief, setPendingVisualBrief] = useState('')
  const [pendingDirty, setPendingDirty] = useState(false)
  const [pendingSaveState, setPendingSaveState] = useState<SaveState>('idle')
  const [pendingTitleTouched, setPendingTitleTouched] = useState(false)
  const [pendingVisualTouched, setPendingVisualTouched] = useState<Set<string>>(() => new Set())
  const [pendingDialogueTouched, setPendingDialogueTouched] = useState<Set<string>>(() => new Set())
  const [leaveIntentPending, setLeaveIntentPending] = useState(false)
  const chatMessagesRef = useRef<HTMLDivElement>(null)
  const chatShouldFollowRef = useRef(true)
  const lastChatScrollKey = useRef('')
  const observedIncompleteChatOperations = useRef<Set<string>>(new Set())
  const playedAssistantMessages = useRef<Set<string>>(new Set())
  const chatHistoryHydrated = useRef(false)
  const saveSequence = useRef(0)
  const pendingSaveSequence = useRef(0)
  const pendingSaveInFlight = useRef(false)
  const refreshSequence = useRef(0)
  const editGeneration = useRef(0)
  const pendingEditGeneration = useRef(0)
  const loadedRevisionId = useRef<string | number | null>(null)
  const loadedPendingRevisionId = useRef<string | number | null>(null)
  const pendingSaveBase = useRef<{
    revisionId: string | number
    draftHash: string
    sessionVersion: number
    currentRevision: number
  } | null>(null)
  const firstLoad = useRef(true)
  const deferredLeaveIntent = useRef<DeferredLeaveIntent | null>(null)
  const processingLeaveIntent = useRef(false)
  const initialSubmissionRejected = useRef(false)
  const shortWriteFailed = useRef(false)

  const currentRevision = snapshot?.current_revision || null
  const snapshotPendingRevision = snapshot?.pending_revision || null
  const chatOperationUnknown = chatOperation?.status === 'unknown'
  const canStopChatOperation = submittingMessage || isChatOperationActive(chatOperation)
  const sending = canStopChatOperation || chatOperationUnknown
  const shortWriteInProgress = applying
    || undoing
    || confirming
    || confirmingDirector
    || reopeningProduction
  const sessionPendingRevisionId = snapshot?.session.pending_revision_id
  const snapshotPendingRevisionId = snapshotPendingRevision?.id
  const pendingRevision = currentRevision
    && snapshotPendingRevision
    && sessionPendingRevisionId != null
    && String(sessionPendingRevisionId).trim() !== ''
    && snapshotPendingRevisionId != null
    && String(snapshotPendingRevisionId).trim() !== ''
    && snapshotPendingRevision.status === 'pending'
    && Number(snapshotPendingRevision.parent_revision) === Number(currentRevision.revision)
    && String(sessionPendingRevisionId) === String(snapshotPendingRevisionId)
    ? snapshotPendingRevision
    : null
  const assistantMessageDelivered = Boolean(
    chatOperation?.assistant_message_id != null
      && String(chatOperation.assistant_message_id).trim() !== ''
      && messages.some(message => (
        message.role === 'assistant'
          && message.id != null
          && String(message.id) === String(chatOperation.assistant_message_id)
      )),
  )
  const showChatOperationBubble = shouldShowChatOperationBubble(
    chatOperation,
    assistantMessageDelivered,
  )
  const chatOperationOwnsPendingProposal = Boolean(
    chatOperation?.status === 'succeeded'
      && chatOperation.response_type === 'proposal'
      && chatOperation.stale !== true
      && chatOperation.proposal_revision_id != null
      && String(chatOperation.proposal_revision_id).trim() !== ''
      && pendingRevision?.id != null
      && String(pendingRevision.id).trim() !== ''
      && String(chatOperation.proposal_revision_id) === String(pendingRevision.id),
  )
  const sessionState = snapshot?.session.state || ''
  const directorPlan = snapshot?.director_plan || null
  const executionPlan = snapshot?.execution_plan || null
  const productionPreparation = snapshot?.production_preparation || null
  const scriptConfirmed = ['handoff_ready', 'handed_off', 'confirming'].includes(sessionState)
    || Boolean(snapshot?.session.confirmed_revision_id)
    || Boolean(directorPlan)
  const productionStarted = Boolean(
    snapshot?.session.creation_run_id || snapshot?.handoff?.creation_run_id,
  )
  const cancelled = sessionState === 'cancelled'
  const locked = scriptConfirmed || cancelled
  const latestChatMessage = messages[messages.length - 1]
  const chatScrollKey = [
    latestChatMessage?.id ?? latestChatMessage?.client_message_id ?? '',
    latestChatMessage?.created_at ?? '',
    latestChatMessage?.content ?? '',
    chatOperation?.status ?? '',
    chatOperation?.attempt ?? '',
    pendingRevision?.id ?? '',
    sending ? 'sending' : 'idle',
  ].join('|')
  const timelineUpgradeError = currentRevision?.timeline_upgrade_error || null
  const speechUnitCount = useMemo(
    () => segments.reduce((sum, segment) => sum + countSpeechUnits(segment.exact_text), 0),
    [segments],
  )
  const estimatedSpeechSeconds = Math.ceil(
    speechUnitCount / NATURAL_SPEECH_UNITS_PER_SECOND,
  )
  const dialogueDensityIssue = useMemo(() => (
    segments.map((segment, index) => {
      const duration = Math.max(0, Number(segment.end) - Number(segment.start))
      const units = countSpeechUnits(segment.exact_text)
      return {
        index: index + 1,
        duration,
        units,
        maximumUnits: Math.floor(duration * MAX_SPEECH_UNITS_PER_SECOND),
      }
    }).find(item => item.units > item.maximumUnits) || null
  ), [segments])
  const dialogueTooDense = Boolean(dialogueDensityIssue)
  const proposalDiff = useMemo(
    () => buildProposalDiff(currentRevision, pendingRevision),
    [currentRevision, pendingRevision],
  )
  const proposalChangedSections = proposalDiff.changedSections
  const unchangedProposalSections = APPLY_SECTIONS.filter(
    section => !proposalChangedSections.includes(section),
  )
  const proposalReviewVisible = Boolean(pendingRevision && !locked)
  const savingAny = saveState === 'saving' || pendingSaveState === 'saving'
  const editorFrozen = locked
    || confirming
    || applying
    || discarding
    || undoing
    || sending
    || proposalReviewVisible
  const pendingSpeechUnitCount = useMemo(
    () => pendingSegments.reduce((sum, segment) => sum + countSpeechUnits(segment.exact_text), 0),
    [pendingSegments],
  )
  const pendingDialogueDensityIssue = useMemo(() => (
    pendingSegments.map((segment, index) => {
      const duration = Math.max(0, Number(segment.end) - Number(segment.start))
      const units = countSpeechUnits(segment.exact_text)
      return {
        index: index + 1,
        duration,
        units,
        maximumUnits: Math.floor(duration * MAX_SPEECH_UNITS_PER_SECOND),
      }
    }).find(item => item.units > item.maximumUnits) || null
  ), [pendingSegments])
  const pendingDialogueEnd = pendingSegments.reduce(
    (latest, segment) => segment.exact_text.trim()
      ? Math.max(latest, Number(segment.end || 0))
      : latest,
    0,
  )
  const pendingSilentTail = Math.max(0, pendingTargetDuration - pendingDialogueEnd)
  const pendingSilenceNotice = pendingRevision && pendingSilentTail >= .5
    ? `新稿共 ${secondsText(pendingTargetDuration)} 秒，口播在 ${secondsText(pendingDialogueEnd)} 秒结束，后 ${secondsText(pendingSilentTail)} 秒为无口播画面。`
    : ''

  useEffect(() => {
    if (!syncFeedback.length) return
    const timer = window.setTimeout(() => setSyncFeedback([]), 2800)
    return () => window.clearTimeout(timer)
  }, [syncFeedback])

  useEffect(() => {
    if (!syncUndo) return
    const remaining = Math.max(0, syncUndo.expiresAt - Date.now())
    const timer = window.setTimeout(() => setSyncUndo(null), remaining)
    return () => window.clearTimeout(timer)
  }, [syncUndo])

  const setEditorFromRevision = useCallback((revision: CoCreateRevision | null | undefined) => {
    if (!revision) return
    loadedRevisionId.current = revision.id ?? revision.revision
    setTitle(revision.title || '团购引流脚本')
    setSegments(revisionSegments(revision).map(segment => ({ ...segment })))
    setVisualBeats(revisionVisualBeats(revision).map(beat => ({
      ...beat,
      reference_roles: [...(beat.reference_roles || [])],
    })))
    setTargetDuration(revision.target_duration || revision.total_duration || 15)
    setVisualBrief(revision.visual_brief || '')
    setDirty(false)
    setSaveState('idle')
  }, [])

  const setPendingEditorFromRevision = useCallback((
    revision: CoCreateRevision,
    baseSnapshot: CoCreateSessionSnapshot,
    preserveTouched = false,
  ) => {
    const revisionId = revision.id ?? revision.revision
    loadedPendingRevisionId.current = revisionId
    pendingSaveBase.current = {
      revisionId,
      draftHash: String(revision.draft_hash || ''),
      sessionVersion: baseSnapshot.session.session_version,
      currentRevision: Number(baseSnapshot.current_revision?.revision || revision.parent_revision || 0),
    }
    setPendingTitle(revision.title || '团购引流脚本')
    setPendingSegments(revisionSegments(revision).map(segment => ({ ...segment })))
    setPendingVisualBeats(revisionVisualBeats(revision).map(beat => ({
      ...beat,
      reference_roles: [...(beat.reference_roles || [])],
    })))
    setPendingTargetDuration(revision.target_duration || revision.total_duration || 15)
    setPendingVisualBrief(revision.visual_brief || '')
    setPendingDirty(false)
    setPendingSaveState('idle')
    if (!preserveTouched) {
      setPendingTitleTouched(false)
      setPendingVisualTouched(new Set())
      setPendingDialogueTouched(new Set())
    }
  }, [])

  const observeChatOperation = useCallback((operation: CoCreateChatOperation | null) => {
    if (!operation) return
    if (operation.status !== 'succeeded') {
      observedIncompleteChatOperations.current.add(operation.request_id)
      return
    }
    if (!observedIncompleteChatOperations.current.has(operation.request_id)) return

    if (operation.stale === true || operation.response_type === 'proposal') {
      observedIncompleteChatOperations.current.delete(operation.request_id)
      return
    }
    if (!isPlainChatReplyOperation(operation)) {
      // A response that has not received its final metadata yet stays eligible
      // for the next reconciliation; an explicit non-chat response does not.
      if (operation.response_type) {
        observedIncompleteChatOperations.current.delete(operation.request_id)
      }
      return
    }
    if (operation.assistant_message_id == null) return
    const messageId = String(operation.assistant_message_id).trim()
    if (!messageId) return

    observedIncompleteChatOperations.current.delete(operation.request_id)
    if (playedAssistantMessages.current.has(messageId)) return
    playedAssistantMessages.current.add(messageId)
    setProgressiveAssistantMessageId(messageId)
  }, [])

  const followProgressiveAssistantMessage = useCallback(() => {
    const container = chatMessagesRef.current
    if (!container || !chatShouldFollowRef.current) return
    container.scrollTo({ top: container.scrollHeight, behavior: 'auto' })
  }, [])

  const refresh = useCallback(async (id: CoCreateSessionId, quiet = false) => {
    const sequence = ++refreshSequence.current
    if (!quiet) setLoading(true)
    try {
      const [nextSnapshot, messagePage] = await Promise.all([
        getCoCreateSession(id),
        getCoCreateMessageHistory(id).catch(() => null),
      ])
      if (sequence === refreshSequence.current) {
        const nextChatOperation = nextSnapshot.active_chat_operation
          || nextSnapshot.latest_chat_operation
          || null
        if (!chatHistoryHydrated.current) {
          messagePage?.items.forEach(message => {
            if (message.role === 'assistant' && message.id != null) {
              playedAssistantMessages.current.add(String(message.id))
            }
          })
          chatHistoryHydrated.current = true
        }
        observeChatOperation(nextChatOperation)
        setSnapshot(nextSnapshot)
        setChatOperation(nextChatOperation)
        if (!quiet && isChatOperationActive(nextChatOperation)) {
          setMobilePane('chat')
        }
        if (messagePage) {
          setMessages(current => mergeCoCreateMessages(current, messagePage.items))
        }
        setError('')
        setBlockingPath('')
      }
      return nextSnapshot
    } catch (reason) {
      if (sequence === refreshSequence.current) {
        setError(errorText(reason, '共创工作台暂时没有打开，请稍后重试。'))
      }
      return null
    } finally {
      if (!quiet && sequence === refreshSequence.current) setLoading(false)
    }
  }, [observeChatOperation])

  const reconcileChatRequest = useCallback(async (
    id: CoCreateSessionId,
    operationRequestId: string,
    clientMessageId?: string,
  ) => {
    const sequence = ++refreshSequence.current
    const [nextSnapshot, messagePage] = await Promise.all([
      getCoCreateSession(id),
      getCoCreateMessageHistory(id).catch(() => null),
    ])
    const operation = [
      nextSnapshot.active_chat_operation,
      nextSnapshot.latest_chat_operation,
    ].find(candidate => matchesChatOperation(
      candidate,
      operationRequestId,
      clientMessageId,
    )) || null
    if (sequence === refreshSequence.current) {
      observeChatOperation(operation)
      setSnapshot(nextSnapshot)
      if (messagePage) {
        setMessages(current => mergeCoCreateMessages(current, messagePage.items))
      }
      if (operation) setChatOperation(operation)
      setError('')
    }
    return sequence === refreshSequence.current
      ? { snapshot: nextSnapshot, operation }
      : null
  }, [observeChatOperation])

  useEffect(() => {
    setActiveSessionId(routeSessionId)
    if (!routeSessionId) {
      setLoading(false)
      return
    }
    void refresh(routeSessionId)
  }, [refresh, routeSessionId])

  useEffect(() => {
    firstLoad.current = true
    chatShouldFollowRef.current = true
    lastChatScrollKey.current = ''
    observedIncompleteChatOperations.current.clear()
    playedAssistantMessages.current.clear()
    chatHistoryHydrated.current = false
    setProgressiveAssistantMessageId('')
    loadedPendingRevisionId.current = null
    pendingSaveBase.current = null
  }, [activeSessionId])

  useEffect(() => {
    if (!currentRevision) return
    const nextId = currentRevision.id ?? currentRevision.revision
    if (loadedRevisionId.current === nextId) return
    if (dirty) return
    setEditorFromRevision(currentRevision)
  }, [currentRevision, dirty, setEditorFromRevision])

  useEffect(() => {
    if (!pendingRevision || !snapshot) {
      if (!pendingDirty) {
        loadedPendingRevisionId.current = null
        pendingSaveBase.current = null
        setPendingTitle('')
        setPendingSegments([])
        setPendingVisualBeats([])
        setPendingTitleTouched(false)
        setPendingVisualTouched(new Set())
        setPendingDialogueTouched(new Set())
        setPendingSaveState('idle')
      }
      return
    }
    const nextId = pendingRevision.id ?? pendingRevision.revision
    if (loadedPendingRevisionId.current === nextId || pendingDirty) return
    setPendingEditorFromRevision(pendingRevision, snapshot)
  }, [pendingDirty, pendingRevision, setPendingEditorFromRevision, snapshot])

  useEffect(() => {
    const container = chatMessagesRef.current
    if (!container || !messages.length || locked) return
    if (lastChatScrollKey.current === chatScrollKey) return
    lastChatScrollKey.current = chatScrollKey
    const initial = firstLoad.current
    firstLoad.current = false
    if (!initial && !chatShouldFollowRef.current) return
    const behavior = initial ? 'auto' : 'smooth'
    container.scrollTo({ top: container.scrollHeight, behavior })
  }, [chatScrollKey, locked, messages.length])

  useEffect(() => {
    if (
      !activeSessionId
      || submittingMessage
      || (!isChatOperationActive(chatOperation) && !chatOperationUnknown)
    ) return
    let disposed = false
    let timer = 0
    const poll = async () => {
      if (chatOperationUnknown && chatOperation) {
        try {
          await reconcileChatRequest(
            activeSessionId,
            chatOperation.request_id,
            chatOperation.client_message_id,
          )
        } catch {
          // Keep the unknown state visible; the next low-frequency poll can retry.
        }
      } else {
        await refresh(activeSessionId, true)
      }
      if (!disposed) {
        timer = window.setTimeout(poll, chatOperationUnknown ? 4000 : 1600)
      }
    }
    timer = window.setTimeout(poll, chatOperationUnknown ? 4000 : 1600)
    return () => {
      disposed = true
      window.clearTimeout(timer)
    }
  }, [
    activeSessionId,
    chatOperation?.client_message_id,
    chatOperation?.request_id,
    chatOperation?.status,
    chatOperationUnknown,
    reconcileChatRequest,
    refresh,
    submittingMessage,
  ])

  useEffect(() => {
    if (isChatOperationActive(chatOperation)) return
    setStoppingChat(false)
  }, [chatOperation])

  useEffect(() => {
    if (!activeSessionId || !scriptConfirmed) return
    const timer = window.setInterval(() => {
      void refresh(activeSessionId, true)
    }, 5000)
    return () => window.clearInterval(timer)
  }, [activeSessionId, refresh, scriptConfirmed])

  async function startSession(noIdea: boolean) {
    if (!storeId || !offerId || !expectedOfferVersion) {
      setError('缺少已确认的门店或团购资料，请返回上一步重新确认。')
      return
    }
    setStarting(true)
    setError('')
    try {
      const created = await createCoCreateSession({
        store_id: storeId,
        offer_id: offerId,
        expected_offer_version: expectedOfferVersion,
        request_id: requestId('create'),
        initial_message: noIdea ? '我没想法，先帮我写一版。' : startBrief.trim(),
        start_from_blank: noIdea,
      })
      setSnapshot(created)
      setActiveSessionId(created.session.id)
      onSessionCreated?.(created)
      navigate(`/group-buy/ai/${created.session.id}`, {
        replace: true,
        state: location.state,
      })
    } catch (reason) {
      setError(errorText(reason, '工作台创建失败，请稍后重试。'))
    } finally {
      setStarting(false)
    }
  }

  function updateSegment(segmentId: string, exactText: string) {
    if (editorFrozen) return
    editGeneration.current += 1
    setSyncUndo(null)
    setSyncFeedback([])
    setSegments(current => current.map(segment => (
      segment.segment_id === segmentId ? { ...segment, exact_text: exactText } : segment
    )))
    setDirty(true)
    setSaveState('idle')
    setNotice('')
  }

  function updateVisualBeat(beatId: string, patch: Partial<CoCreateVisualBeat>) {
    if (editorFrozen) return
    editGeneration.current += 1
    setSyncUndo(null)
    setSyncFeedback([])
    setVisualBeats(current => current.map(beat => (
      beat.id === beatId ? { ...beat, ...patch } : beat
    )))
    setDirty(true)
    setSaveState('idle')
    setNotice('')
  }

  function updateTitle(value: string) {
    if (editorFrozen) return
    editGeneration.current += 1
    setSyncUndo(null)
    setSyncFeedback([])
    setTitle(value)
    setDirty(true)
    setSaveState('idle')
    setNotice('')
  }

  function updatePendingTitle(value: string) {
    if (locked || sending || applying || discarding || confirming) return
    pendingEditGeneration.current += 1
    setPendingTitle(value)
    setPendingTitleTouched(true)
    setPendingDirty(true)
    setPendingSaveState(current => current === 'saving' ? current : 'idle')
    setError('')
  }

  function updatePendingSegment(segmentId: string, exactText: string) {
    if (locked || sending || applying || discarding || confirming) return
    pendingEditGeneration.current += 1
    setPendingSegments(current => current.map(segment => (
      segment.segment_id === segmentId ? { ...segment, exact_text: exactText } : segment
    )))
    setPendingDialogueTouched(current => new Set(current).add(segmentId))
    setPendingDirty(true)
    setPendingSaveState(current => current === 'saving' ? current : 'idle')
    setError('')
  }

  function updatePendingVisualBeat(beatId: string, patch: Partial<CoCreateVisualBeat>) {
    if (locked || sending || applying || discarding || confirming) return
    pendingEditGeneration.current += 1
    setPendingVisualBeats(current => current.map(beat => (
      beat.id === beatId ? { ...beat, ...patch } : beat
    )))
    setPendingVisualTouched(current => new Set(current).add(beatId))
    setPendingDirty(true)
    setPendingSaveState(current => current === 'saving' ? current : 'idle')
    setError('')
  }

  const saveEditor = useCallback(async () => {
    if (
      !activeSessionId
      || !snapshot
      || !currentRevision
      || editorFrozen
      || (!dirty && !timelineUpgradeError)
    ) return snapshot
    if (segments.some(segment => !segment.exact_text.trim())) {
      setSaveState('error')
      setError('每一段口播都需要有内容，补全后会继续自动保存。')
      return null
    }
    if (dialogueDensityIssue) {
      setSaveState('error')
      setError(
        `第 ${dialogueDensityIssue.index} 段有 ${dialogueDensityIssue.units} 个有效口播字，只安排了 ${secondsText(dialogueDensityIssue.duration)} 秒，语速会太赶。请精简这一段，或告诉右侧 AI 重新安排时间。`,
      )
      return null
    }
    if (!visualBeats.length || visualBeats.some(beat => !beat.title.trim() || !beat.visual.trim())) {
      setSaveState('error')
      setError('每个画面都需要有名称和画面内容，补全后会继续自动保存。')
      return null
    }
    const sequence = ++saveSequence.current
    const generation = editGeneration.current
    shortWriteFailed.current = false
    setSaveState('saving')
    setError('')
    try {
      const saved = await saveCoCreateDraft(activeSessionId, {
        request_id: requestId('draft'),
        base_revision: currentRevision.revision,
        session_version: snapshot.session.session_version,
        title: title.trim() || '团购引流脚本',
        target_duration: targetDuration,
        dialogue_segments: segments.map(segment => ({
          ...segment,
          exact_text: segment.exact_text.trim(),
        })),
        visual_beats: visualBeats.map(beat => ({
          ...beat,
          title: beat.title.trim(),
          visual: beat.visual.trim(),
          action: beat.action.trim(),
          camera: beat.camera.trim(),
          reference_roles: [...(beat.reference_roles || [])],
        })),
        visual_brief: visualBrief.trim(),
        asset_requirements: currentRevision.asset_requirements,
      })
      if (saveSequence.current === sequence) {
        setSnapshot(saved)
        if (editGeneration.current === generation) {
          setEditorFromRevision(saved.current_revision)
          setSaveState('saved')
          window.setTimeout(() => {
            setSaveState(current => current === 'saved' ? 'idle' : current)
          }, 2200)
        } else {
          // The merchant typed again while this request was in flight. Keep
          // those newer local words visible and queue another save against the
          // just-persisted revision instead of restoring the older response.
          setDirty(true)
          setSaveState('idle')
        }
      }
      // A follow-up action (chat or confirm) must never continue with the
      // older saved text when the merchant typed again during this request.
      return editGeneration.current === generation ? saved : null
    } catch (reason) {
      shortWriteFailed.current = true
      if (saveSequence.current === sequence) setSaveState('error')
      setError(errorText(reason, '画面与口播暂时没有保存，请重试。'))
      return null
    }
  }, [
    activeSessionId,
    currentRevision,
    dialogueDensityIssue,
    dirty,
    editorFrozen,
    segments,
    setEditorFromRevision,
    snapshot,
    targetDuration,
    title,
    timelineUpgradeError,
    visualBeats,
    visualBrief,
  ])

  const savePendingEditor = useCallback(async () => {
    if (pendingSaveInFlight.current) return null
    if (
      !activeSessionId
      || !snapshot
      || !currentRevision
      || !pendingRevision
      || locked
      || sending
      || applying
      || discarding
      || confirming
      || !pendingDirty
    ) return snapshot
    if (pendingSegments.some(segment => !segment.exact_text.trim())) {
      setPendingSaveState('error')
      setError('AI 新稿的每一段口播都需要有内容，补全后会继续自动保存。')
      return null
    }
    if (pendingDialogueDensityIssue) {
      setPendingSaveState('error')
      setError(
        `AI 新稿第 ${pendingDialogueDensityIssue.index} 段有 ${pendingDialogueDensityIssue.units} 个有效口播字，只安排了 ${secondsText(pendingDialogueDensityIssue.duration)} 秒。请精简这一段，或让右侧 AI 重新安排时间。`,
      )
      return null
    }
    if (
      !pendingVisualBeats.length
      || pendingVisualBeats.some(beat => !beat.title.trim() || !beat.visual.trim())
    ) {
      setPendingSaveState('error')
      setError('AI 新稿的每个画面都需要有名称和画面内容，补全后会继续自动保存。')
      return null
    }
    const base = pendingSaveBase.current
    if (!base || !base.draftHash) {
      setPendingSaveState('error')
      setError('这版 AI 新稿缺少校验信息，请刷新后再修改；当前输入不会被覆盖。')
      return null
    }
    const sequence = ++pendingSaveSequence.current
    const generation = pendingEditGeneration.current
    pendingSaveInFlight.current = true
    shortWriteFailed.current = false
    setPendingSaveState('saving')
    setError('')
    try {
      const saved = await savePendingCoCreateDraft(activeSessionId, base.revisionId, {
        request_id: requestId('pending-draft'),
        base_revision: base.currentRevision,
        session_version: base.sessionVersion,
        expected_pending_hash: base.draftHash,
        draft: {
          title: pendingTitle.trim() || '团购引流脚本',
          target_duration: pendingTargetDuration,
          dialogue_segments: pendingSegments.map(segment => ({
            ...segment,
            exact_text: segment.exact_text.trim(),
          })),
          visual_beats: pendingVisualBeats.map(beat => ({
            ...beat,
            title: beat.title.trim(),
            visual: beat.visual.trim(),
            action: beat.action.trim(),
            camera: beat.camera.trim(),
            reference_roles: [...(beat.reference_roles || [])],
          })),
          visual_brief: pendingVisualBrief.trim(),
          asset_requirements: pendingRevision.asset_requirements,
        },
      })
      const savedPending = saved.pending_revision
      if (!savedPending) throw new Error('保存响应缺少 AI 新稿，请刷新后重试。')
      if (pendingSaveSequence.current === sequence) {
        setSnapshot(saved)
        const savedId = savedPending.id ?? savedPending.revision
        loadedPendingRevisionId.current = savedId
        pendingSaveBase.current = {
          revisionId: savedId,
          draftHash: String(savedPending.draft_hash || ''),
          sessionVersion: saved.session.session_version,
          currentRevision: Number(saved.current_revision?.revision || base.currentRevision),
        }
        if (pendingEditGeneration.current === generation) {
          setPendingEditorFromRevision(savedPending, saved, true)
          setPendingSaveState('saved')
          window.setTimeout(() => {
            setPendingSaveState(current => current === 'saved' ? 'idle' : current)
          }, 2200)
        } else {
          // The response establishes the next CAS base, but the newer local
          // words stay visible and are saved in a follow-up request.
          setPendingDirty(true)
          setPendingSaveState('idle')
        }
      }
      return pendingEditGeneration.current === generation ? saved : null
    } catch (reason) {
      shortWriteFailed.current = true
      if (pendingSaveSequence.current === sequence) setPendingSaveState('error')
      if (reason instanceof ApiError && reason.status === 409) {
        try {
          const reconciled = await getCoCreateSession(activeSessionId)
          const latestPending = reconciled.pending_revision
          const latestId = latestPending?.id ?? latestPending?.revision
          if (latestPending && latestId != null && latestPending.draft_hash) {
            setSnapshot(reconciled)
            loadedPendingRevisionId.current = latestId
            pendingSaveBase.current = {
              revisionId: latestId,
              draftHash: latestPending.draft_hash,
              sessionVersion: reconciled.session.session_version,
              currentRevision: Number(
                reconciled.current_revision?.revision || latestPending.parent_revision || 0,
              ),
            }
            setError('服务端刚刚也更新了 AI 新稿。你的输入仍保留；点击“重试保存”会把当前看到的版本保存为最新新稿。')
            return null
          }
        } catch {
          // Fall through to the ordinary error while keeping all local fields.
        }
      }
      setError(errorText(reason, 'AI 新稿暂时没有保存，当前输入仍然保留，请重试。'))
      return null
    } finally {
      pendingSaveInFlight.current = false
    }
  }, [
    activeSessionId,
    applying,
    confirming,
    currentRevision,
    discarding,
    locked,
    pendingDialogueDensityIssue,
    pendingDirty,
    pendingRevision,
    pendingSegments,
    pendingTargetDuration,
    pendingTitle,
    pendingVisualBeats,
    pendingVisualBrief,
    sending,
    setPendingEditorFromRevision,
    snapshot,
  ])

  useEffect(() => {
    if (!dirty || locked || sending || applying || undoing || confirming) return
    const timer = window.setTimeout(() => { void saveEditor() }, 900)
    return () => window.clearTimeout(timer)
  }, [applying, confirming, dirty, locked, saveEditor, sending, undoing])

  useEffect(() => {
    if (
      !pendingDirty
      || locked
      || sending
      || applying
      || discarding
      || undoing
      || confirming
    ) return
    const timer = window.setTimeout(() => { void savePendingEditor() }, 900)
    return () => window.clearTimeout(timer)
  }, [
    applying,
    confirming,
    discarding,
    locked,
    pendingDirty,
    savePendingEditor,
    sending,
    undoing,
  ])

  useEffect(() => {
    if (!dirty && !pendingDirty) return
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnBeforeUnload)
    return () => window.removeEventListener('beforeunload', warnBeforeUnload)
  }, [dirty, pendingDirty])

  const completeDeferredLeave = useCallback(async () => {
    const intent = deferredLeaveIntent.current
    if (
      !intent
      || processingLeaveIntent.current
      || submittingMessage
      || shortWriteInProgress
      || savingAny
    ) return

    processingLeaveIntent.current = true
    try {
      if (intent.waitedForInitialSubmission && initialSubmissionRejected.current) {
        deferredLeaveIntent.current = null
        setLeaveIntentPending(false)
        setNotice('刚才的消息没有提交成功，所以没有离开。请重试发送，或再次点击返回。')
        return
      }
      if (intent.waitedForWrite && shortWriteFailed.current) {
        deferredLeaveIntent.current = null
        setLeaveIntentPending(false)
        setNotice('刚才的操作没有保存成功，所以没有离开。请检查提示后重试。')
        return
      }
      if (dirty) {
        if (editorFrozen) {
          setNotice('当前修改还没保存；这次操作完成后会自动保存并返回。')
          return
        }
        const saved = await saveEditor()
        if (!saved) {
          deferredLeaveIntent.current = null
          setLeaveIntentPending(false)
          setNotice('当前修改保存失败，所以没有离开。请检查提示后重试。')
          return
        }
      }
      if (pendingDirty) {
        const saved = await savePendingEditor()
        if (!saved) {
          deferredLeaveIntent.current = null
          setLeaveIntentPending(false)
          setNotice('AI 新稿保存失败，所以没有离开。请检查提示后重试。')
          return
        }
      }
      deferredLeaveIntent.current = null
      setLeaveIntentPending(false)
      intent.action()
    } finally {
      processingLeaveIntent.current = false
    }
  }, [
    dirty,
    editorFrozen,
    pendingDirty,
    saveEditor,
    savePendingEditor,
    savingAny,
    shortWriteInProgress,
    submittingMessage,
  ])

  useEffect(() => {
    if (!leaveIntentPending) return
    void completeDeferredLeave()
  }, [completeDeferredLeave, leaveIntentPending])

  function leaveAfterSaving(action: () => void) {
    if (deferredLeaveIntent.current) return
    const waitedForInitialSubmission = submittingMessage
    const waitedForWrite = shortWriteInProgress || savingAny
    if (!waitedForInitialSubmission && !waitedForWrite) {
      shortWriteFailed.current = false
    }
    deferredLeaveIntent.current = {
      action,
      waitedForInitialSubmission,
      waitedForWrite,
    }
    setLeaveIntentPending(true)
    if (waitedForInitialSubmission) {
      setNotice('这条消息受理后会自动返回，AI 会在后台继续处理。')
    } else if (waitedForWrite) {
      setNotice('当前操作完成后会自动返回，不需要再点一次。')
    } else if (dirty || pendingDirty) {
      setNotice('正在保存画面与口播，保存成功后会自动返回。')
    } else {
      void completeDeferredLeave()
    }
  }

  function handleMobileTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, pane: MobilePane) {
    let nextPane: MobilePane | null = null
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      nextPane = pane === 'script' ? 'chat' : 'script'
    } else if (event.key === 'Home') {
      nextPane = 'script'
    } else if (event.key === 'End') {
      nextPane = 'chat'
    }
    if (!nextPane) return
    event.preventDefault()
    setMobilePane(nextPane)
    window.requestAnimationFrame(() => {
      document.getElementById(`gcc-tab-${nextPane}`)?.focus()
    })
  }

  function showPendingProposal(section?: CoCreateApplySection) {
    if (sending) {
      setNotice('正在根据新回复更新 AI 建议，完成后会自动显示最新修改。')
      return false
    }
    if (!pendingRevision) {
      setNotice('当前没有待确认的 AI 新稿。')
      return false
    }
    setMobilePane('script')
    window.requestAnimationFrame(() => {
      const targetId = section
        ? section === 'meta'
          ? 'gcc-comparison-meta'
          : `gcc-comparison-${section}`
        : 'gcc-comparison-start'
      const target = document.getElementById(targetId)
      target?.scrollIntoView({
        behavior: 'smooth',
        block: 'start',
      })
      target?.focus({ preventScroll: true })
    })
    return true
  }

  function acceptChatSubmission(
    next: CoCreateMessageSubmission,
    clientMessageId: string,
    sessionId: CoCreateSessionId,
  ) {
    refreshSequence.current += 1
    observeChatOperation(next.operation)
    setSnapshot(next)
    setChatOperation(next.operation)
    if (next.user_message) {
      setMessages(items => items.map(item => (
        item.client_message_id === clientMessageId
          ? { ...next.user_message as CoCreateMessage, optimistic: false }
          : item
      )))
    }
    void getCoCreateMessageHistory(sessionId)
      .then(page => setMessages(current => mergeCoCreateMessages(current, page.items)))
      .catch(() => undefined)
    setNotice('')
  }

  async function submitMessage(event?: FormEvent) {
    event?.preventDefault()
    const content = chatInput.trim()
    if (
      !content
      || !activeSessionId
      || !snapshot
      || !currentRevision
      || sending
      || locked
      || applying
      || discarding
      || undoing
      || confirming
      || savingAny
    ) return
    if (pendingRevision && isExplicitSyncConfirmation(content)) {
      if (!proposalChangedSections.length) {
        setNotice('这一版没有和左侧不同的内容，不需要同步。你可以继续告诉 AI 想怎么改。')
        return
      }
      if (showPendingProposal()) {
        setChatInput('')
        setNotice('当前稿和 AI 新稿已经完整放在左侧对比。确认后再用底部按钮替换。')
      }
      return
    }
    let base = snapshot
    if (pendingRevision && pendingDirty) {
      const saved = await savePendingEditor()
      if (!saved) return
      base = saved
    } else if (dirty) {
      const saved = await saveEditor()
      if (!saved) return
      base = saved
    }
    const baseRevision = base.current_revision?.revision || currentRevision.revision
    const clientMessageId = requestId('message')
    const operationRequestId = requestId('chat')
    const optimistic: CoCreateMessage = {
      client_message_id: clientMessageId,
      role: 'user',
      content,
      created_at: new Date().toISOString(),
      optimistic: true,
    }
    chatShouldFollowRef.current = true
    observedIncompleteChatOperations.current.add(operationRequestId)
    setMessages(items => [...items, optimistic])
    setChatInput('')
    initialSubmissionRejected.current = false
    setSubmittingMessage(true)
    if (deferredLeaveIntent.current) {
      // A return click may have happened while the dirty script was being
      // saved, just before this POST started. Treat that as waiting for this
      // submission too, so a confirmed rejection keeps the user on the page.
      deferredLeaveIntent.current.waitedForInitialSubmission = true
    }
    setChatOperation({
      request_id: operationRequestId,
      client_message_id: clientMessageId,
      status: 'queued',
      attempt: 0,
      max_attempts: 3,
      status_message: '正在提交给 AI…',
      retryable: false,
      created_at: optimistic.created_at,
      updated_at: optimistic.created_at,
    })
    setSyncUndo(null)
    setSyncFeedback([])
    setError('')
    setMobilePane('chat')
    const messageRequest = {
      request_id: operationRequestId,
      client_message_id: clientMessageId,
      base_revision: baseRevision,
      session_version: base.session.session_version,
      content,
      intent: 'auto' as const,
      action: 'auto' as const,
    }
    try {
      const next = await sendCoCreateMessage(activeSessionId, messageRequest)
      acceptChatSubmission(next, clientMessageId, activeSessionId)
    } catch (reason) {
      const payload = reason instanceof ApiError ? record(reason.payload) : {}
      // A parsed HTTP error is a confirmed synchronous failure, not an
      // ambiguous transport break. Only a request with no HTTP response needs
      // the reconcile/replay path below.
      if (reason instanceof ApiError) {
        const payloadDetails = record(
          payload.error_details || payload.failure_details || payload.details,
        )
        const failureCode = String(
          payload.failure_code || payload.error_code || payload.code || 'request_rejected',
        )
        const normalizedFailureDetails = normalizeChatOperation({
          request_id: operationRequestId,
          status: 'failed',
          failure_code: failureCode,
          failure_details: payloadDetails,
        })?.error_details
        initialSubmissionRejected.current = true
        setMessages(items => items.filter(item => (
          item.client_message_id !== clientMessageId || !item.optimistic
        )))
        setChatInput(current => current.trim() ? current : content)
        const failureMessage = errorText(reason, '这次要求没有通过处理。')
        setChatOperation({
          request_id: operationRequestId,
          client_message_id: clientMessageId,
          status: 'failed',
          attempt: 1,
          max_attempts: 1,
          error_category: String(
            payload.error_category || payload.category || failureCode,
          ),
          failure_code: failureCode,
          error_code: String(payload.error_code || failureCode),
          error_details: normalizedFailureDetails,
          error_message: failureMessage,
          status_message: failureMessage,
          retryable: payload.retryable === true,
          retry_mode: typeof payload.retry_mode === 'string' ? payload.retry_mode : undefined,
          repair_kind: typeof payload.repair_kind === 'string' ? payload.repair_kind : undefined,
          repair_round: Number.isFinite(Number(payload.repair_round))
            ? Number(payload.repair_round)
            : undefined,
          next_action: typeof payload.next_action === 'string' ? payload.next_action : undefined,
          created_at: optimistic.created_at,
          updated_at: new Date().toISOString(),
          completed_at: new Date().toISOString(),
        })
      } else {
        initialSubmissionRejected.current = false
        let recovered: Awaited<ReturnType<typeof reconcileChatRequest>> = null
        let reconciliationFailed = false
        try {
          recovered = await reconcileChatRequest(
            activeSessionId,
            operationRequestId,
            clientMessageId,
          )
        } catch {
          reconciliationFailed = true
        }
        if (!recovered?.operation && recovered && !reconciliationFailed) {
          try {
            const replayed = await sendCoCreateMessage(activeSessionId, messageRequest)
            acceptChatSubmission(replayed, clientMessageId, activeSessionId)
            recovered = { snapshot: replayed, operation: replayed.operation }
          } catch {
            try {
              recovered = await reconcileChatRequest(
                activeSessionId,
                operationRequestId,
                clientMessageId,
              )
            } catch {
              reconciliationFailed = true
            }
          }
        }
        if (!recovered?.operation) {
          setChatOperation({
            request_id: operationRequestId,
            client_message_id: clientMessageId,
            status: 'unknown',
            attempt: 0,
            max_attempts: 3,
            status_message: '网络刚才中断了，暂时无法确认 AI 是否已经收到。请刷新状态，左侧原稿不会自动改变。',
            retryable: false,
            created_at: optimistic.created_at,
            updated_at: new Date().toISOString(),
          })
        } else {
          setMobilePane('chat')
          setNotice('')
        }
      }
      setError('')
    } finally {
      setSubmittingMessage(false)
    }
  }

  function sendQuickInstruction(instruction: string) {
    setChatInput(instruction)
  }

  async function stopChatOperation() {
    if (
      !activeSessionId
      || !chatOperation
      || !isChatOperationActive(chatOperation)
      || chatOperation.status === 'cancel_requested'
      || submittingMessage
      || stoppingChat
    ) return
    const previous = chatOperation
    setStoppingChat(true)
    setChatOperation({
      ...chatOperation,
      status: 'cancel_requested',
      status_message: '正在停止这次生成…',
      updated_at: new Date().toISOString(),
    })
    try {
      const next = await cancelCoCreateChatOperation(
        activeSessionId,
        previous.request_id,
      )
      refreshSequence.current += 1
      setSnapshot(next)
      setChatOperation(
        next.active_chat_operation
          || next.latest_chat_operation
          || {
            ...previous,
            status: 'cancelled',
            retryable: true,
            completed_at: new Date().toISOString(),
          },
      )
      setNotice('已请求停止。左侧原稿不会因为这一轮生成而变化。')
    } catch (reason) {
      setChatOperation(previous)
      setError(errorText(reason, '这次生成暂时没有停止，请重试。'))
    } finally {
      setStoppingChat(false)
    }
  }

  async function retryChatOperation() {
    if (
      !activeSessionId
      || !chatOperation
      || isChatOperationActive(chatOperation)
      || !['failed', 'cancelled'].includes(chatOperation.status)
      || retryingChat
      || applying
      || discarding
      || savingAny
    ) return
    if (pendingRevision && pendingDirty) {
      const saved = await savePendingEditor()
      if (!saved) return
    }
    const sourceOperation = chatOperation
    const retryRequestId = requestId('chat-retry')
    observedIncompleteChatOperations.current.add(retryRequestId)
    setRetryingChat(true)
    setError('')
    try {
      const next = await retryCoCreateChatOperation(
        activeSessionId,
        sourceOperation.request_id,
        retryRequestId,
      )
      acceptChatSubmission(
        next,
        sourceOperation.client_message_id || '',
        activeSessionId,
      )
      setMobilePane('chat')
      setNotice('已重新生成同一个要求，不会重复添加你的消息。')
    } catch (reason) {
      const clientRejection = reason instanceof ApiError
        && reason.status >= 400
        && reason.status < 500
      if (clientRejection) {
        setError(errorText(reason, '暂时无法重新生成，请稍后再试。'))
      } else {
        let recovered: Awaited<ReturnType<typeof reconcileChatRequest>> = null
        try {
          recovered = await reconcileChatRequest(
            activeSessionId,
            retryRequestId,
          )
        } catch {
          recovered = null
        }
        if (recovered && !recovered.operation) {
          try {
            const replayed = await retryCoCreateChatOperation(
              activeSessionId,
              sourceOperation.request_id,
              retryRequestId,
            )
            acceptChatSubmission(
              replayed,
              sourceOperation.client_message_id || '',
              activeSessionId,
            )
            recovered = { snapshot: replayed, operation: replayed.operation }
          } catch {
            try {
              recovered = await reconcileChatRequest(
                activeSessionId,
                retryRequestId,
              )
            } catch {
              recovered = null
            }
          }
        }
        if (!recovered?.operation) {
          setChatOperation({
            ...sourceOperation,
            request_id: retryRequestId,
            retry_of_request_id: sourceOperation.request_id,
            status: 'unknown',
            status_message: '重新生成的请求状态还没确认。请刷新状态，左侧原稿不会自动改变。',
            retryable: false,
            updated_at: new Date().toISOString(),
          })
        } else {
          setMobilePane('chat')
          setNotice('已重新生成同一个要求，不会重复添加你的消息。')
        }
      }
    } finally {
      setRetryingChat(false)
    }
  }

  async function refreshChatOperation() {
    if (!activeSessionId || !chatOperation || refreshingChat) return
    const operationToFind = chatOperation
    setRefreshingChat(true)
    setError('')
    try {
      const recovered = await reconcileChatRequest(
        activeSessionId,
        operationToFind.request_id,
        operationToFind.client_message_id,
      )
      if (!recovered?.operation) {
        setChatOperation(current => current?.request_id === operationToFind.request_id
          ? {
              ...current,
              status: 'unknown',
              status_message: '服务端暂时还没有查到这次请求。可以稍后再刷新，左侧原稿不会自动改变。',
              updated_at: new Date().toISOString(),
            }
          : current)
      }
    } catch {
      setChatOperation(current => current?.request_id === operationToFind.request_id
        ? {
            ...current,
            status: 'unknown',
            status_message: '暂时没有刷新成功。请稍后再试，左侧原稿不会自动改变。',
            updated_at: new Date().toISOString(),
          }
        : current)
    } finally {
      setRefreshingChat(false)
    }
  }

  async function applyPending(confirmationMessage = '') {
    if (
      !activeSessionId
      || !snapshot
      || !currentRevision
      || !pendingRevision
      || applying
      || discarding
      || undoing
      || sending
      || confirming
      || dirty
      || pendingDirty
      || savingAny
    ) return
    const effectiveSections = [...APPLY_SECTIONS]
    const confirmationClientId = confirmationMessage ? requestId('message') : ''
    if (confirmationMessage) {
      const optimistic: CoCreateMessage = {
        client_message_id: confirmationClientId,
        role: 'user',
        content: confirmationMessage,
        created_at: new Date().toISOString(),
        optimistic: true,
      }
      setMessages(items => [...items, optimistic])
      setChatInput('')
      setMobilePane('chat')
    }
    const previousRevision = currentRevision
    const changedAppliedSections = effectiveSections.filter(section => (
      proposalChangedSections.includes(section)
    ))
    shortWriteFailed.current = false
    setApplying(true)
    setError('')
    try {
      const revisionRef = pendingRevision.id ?? pendingRevision.revision
      const next = await applyCoCreateRevision(activeSessionId, revisionRef, {
        request_id: requestId('apply'),
        base_revision: currentRevision.revision,
        session_version: snapshot.session.session_version,
        sections: effectiveSections,
        ...(confirmationMessage ? {
          confirmation_message: confirmationMessage,
          client_message_id: confirmationClientId,
        } : {}),
      })
      setSnapshot(next)
      setEditorFromRevision(next.current_revision)
      setSyncFeedback(changedAppliedSections)
      setSyncUndo(changedAppliedSections.length ? {
        revision: previousRevision,
        expiresAt: Date.now() + SYNC_UNDO_WINDOW_MS,
      } : null)
      setNotice(changedAppliedSections.length
        ? '已用 AI 新稿替换当前稿，旧稿仍保留在版本记录中。'
        : '这版新稿与当前稿一致，不需要额外替换。')
      setMobilePane('script')
      if (confirmationMessage) {
        try {
          const page = await getCoCreateMessageHistory(activeSessionId)
          if (page.items.length) setMessages(page.items)
        } catch {
          // The confirmed words stay visible as an optimistic message if the
          // history refresh is temporarily unavailable.
        }
      }
    } catch (reason) {
      shortWriteFailed.current = true
      if (confirmationClientId) {
        setMessages(items => items.filter(item => item.client_message_id !== confirmationClientId))
        setChatInput(confirmationMessage)
        setMobilePane('chat')
      }
      setError(errorText(reason, '这次修改暂时没有同步，请重试。'))
    } finally {
      setApplying(false)
    }
  }

  async function discardPending() {
    if (
      !activeSessionId
      || !snapshot
      || !currentRevision
      || !pendingRevision
      || applying
      || discarding
      || undoing
      || sending
      || confirming
      || pendingSaveState === 'saving'
    ) return
    const base = pendingSaveBase.current
    if (!base || !base.draftHash) {
      setError('这版 AI 新稿缺少校验信息，请刷新后再选择保留当前稿。')
      return
    }
    shortWriteFailed.current = false
    setDiscarding(true)
    setError('')
    try {
      const next = await discardPendingCoCreateDraft(activeSessionId, base.revisionId, {
        request_id: requestId('discard-pending'),
        base_revision: base.currentRevision,
        session_version: base.sessionVersion,
        expected_pending_hash: base.draftHash,
      })
      pendingEditGeneration.current += 1
      loadedPendingRevisionId.current = null
      pendingSaveBase.current = null
      setSnapshot(next)
      setPendingDirty(false)
      setPendingSaveState('idle')
      setPendingTitleTouched(false)
      setPendingVisualTouched(new Set())
      setPendingDialogueTouched(new Set())
      setNotice('已保留当前稿，AI 新稿已放弃。')
      setMobilePane('script')
    } catch (reason) {
      shortWriteFailed.current = true
      setError(errorText(reason, '暂时没有放弃 AI 新稿，当前内容仍然保留。'))
    } finally {
      setDiscarding(false)
    }
  }

  async function undoLastSync() {
    if (
      !syncUndo
      || Date.now() >= syncUndo.expiresAt
      || !activeSessionId
      || !snapshot
      || !currentRevision
      || dirty
      || sending
      || applying
      || undoing
      || confirming
      || locked
      || savingAny
    ) return
    const previous = syncUndo.revision
    shortWriteFailed.current = false
    setUndoing(true)
    setError('')
    try {
      const restored = await saveCoCreateDraft(activeSessionId, {
        request_id: requestId('undo-sync'),
        base_revision: currentRevision.revision,
        session_version: snapshot.session.session_version,
        title: previous.title || '团购引流脚本',
        target_duration: previous.target_duration,
        dialogue_segments: previous.dialogue_segments.map(segment => ({ ...segment })),
        visual_beats: (previous.visual_beats || []).map(beat => ({
          ...beat,
          reference_roles: [...(beat.reference_roles || [])],
        })),
        visual_brief: previous.visual_brief || '',
        asset_requirements: previous.asset_requirements,
      })
      setSnapshot(restored)
      setEditorFromRevision(restored.current_revision)
      setSyncFeedback([])
      setSyncUndo(null)
      setNotice('已撤销刚才的同步，左侧恢复为同步前版本。')
      setMobilePane('script')
    } catch (reason) {
      shortWriteFailed.current = true
      setSyncUndo(current => current ? {
        ...current,
        expiresAt: Date.now() + 8000,
      } : current)
      setError(errorText(reason, '暂时无法撤销这次同步，请重试。'))
    } finally {
      setUndoing(false)
    }
  }

  async function confirmScript() {
    if (
      !activeSessionId
      || !snapshot
      || !currentRevision
      || pendingRevision
      || confirming
      || applying
      || discarding
      || undoing
      || sending
      || savingAny
      || cancelled
      || dialogueTooDense
      || timelineUpgradeError
    ) return
    let base = snapshot
    if (dirty) {
      const saved = await saveEditor()
      if (!saved) return
      base = saved
    }
    const revision = base.current_revision
    if (!revision?.draft_hash) {
      setError('当前版本信息还没准备好，请刷新后再确认。')
      return
    }
    setSyncUndo(null)
    setSyncFeedback([])
    shortWriteFailed.current = false
    setConfirming(true)
    setError('')
    setBlockingPath('')
    try {
      const next = await confirmCoCreateScript(activeSessionId, {
        request_id: requestId('confirm'),
        revision: revision.revision,
        draft_hash: revision.draft_hash,
        session_version: base.session.session_version,
      })
      setSnapshot(next)
      setNotice('画面与口播已锁定，AI 正在判断这版视频需要哪些参考素材。')
    } catch (reason) {
      shortWriteFailed.current = true
      setError(errorText(reason, '画面与口播暂时没有确认，请重试。'))
      setBlockingPath(blockingTaskPath(reason))
    } finally {
      setConfirming(false)
    }
  }

  async function confirmDirector(quote: CoCreateProductionQuote) {
    if (
      !activeSessionId
      || !snapshot
      || !directorPlan
      || !executionPlan
      || !productionPreparation
      || confirmingDirector
    ) return false

    shortWriteFailed.current = false
    setConfirmingDirector(true)
    setError('')
    setBlockingPath('')
    try {
      const update = await confirmCoCreateDirectorPlan(activeSessionId, {
        request_id: requestId('director-confirm'),
        plan_id: directorPlan.id,
        expected_version: directorPlan.version,
        expected_plan_hash: executionPlan.plan_hash,
        quote_hash: quote.quote_hash,
        max_video_coin_cost: Math.max(0, Math.ceil(quote.estimated_coin_cost)),
      })
      setSnapshot(current => current ? mergeDirectorUpdate(current, update) : update.snapshot)
      setNotice('素材和费用已确认，正在创建这条视频的唯一生成任务。')
      return true
    } catch (reason) {
      shortWriteFailed.current = true
      const nextBlockingPath = blockingTaskPath(reason)
      setError(errorText(reason, '制作任务暂时没有创建，请重试。'))
      setBlockingPath(nextBlockingPath)
      if (reason instanceof ApiError && reason.status === 409 && !nextBlockingPath) {
        await refresh(activeSessionId, true).catch(() => undefined)
      }
      return false
    } finally {
      setConfirmingDirector(false)
    }
  }

  async function reopenProduction() {
    if (
      !activeSessionId
      || !snapshot
      || productionStarted
      || reopeningProduction
      || confirmingDirector
    ) return
    shortWriteFailed.current = false
    setReopeningProduction(true)
    setError('')
    setBlockingPath('')
    try {
      const next = await reopenCoCreateProduction(
        activeSessionId,
        {
          request_id: requestId('production-reopen'),
          session_version: snapshot.session.session_version,
        },
      )
      setSnapshot(next)
      setEditorFromRevision(next.current_revision)
      setMobilePane('script')
      setNotice('已经回到脚本共创。刚才的素材检查和报价已失效，修改完成后再继续即可。')
      window.requestAnimationFrame(() => {
        document.getElementById('gcc-script-heading')?.scrollIntoView({
          behavior: 'smooth',
          block: 'start',
        })
      })
    } catch (reason) {
      shortWriteFailed.current = true
      const nextBlockingPath = blockingTaskPath(reason)
      setError(errorText(reason, '暂时没能返回脚本修改，请重试。'))
      setBlockingPath(nextBlockingPath)
      if (reason instanceof ApiError && reason.status === 409 && !nextBlockingPath) {
        await refresh(activeSessionId, true).catch(() => undefined)
      }
    } finally {
      setReopeningProduction(false)
    }
  }

  if (!activeSessionId) {
    return (
      <div className="gcc-page gcc-page--start">
        <StartWorkspace
          brief={startBrief}
          setBrief={setStartBrief}
          storeName={storeName}
          offerName={offerName}
          loading={starting}
          error={error}
          onStart={startSession}
        />
      </div>
    )
  }

  if (loading && !snapshot) return <LoadingWorkspace />

  if (!snapshot || !currentRevision) {
    return (
      <div className="gcc-page">
        <section className="gcc-fatal" role="alert">
          <span aria-hidden="true">!</span>
          <h1>共创内容还没有打开</h1>
          <p>{error || '暂时无法读取这次共创内容，请重新加载。'}</p>
          <button type="button" className="gcc-button gcc-button--primary" onClick={() => void refresh(activeSessionId)}>
            重新加载
          </button>
          <button
            type="button"
            className="gcc-button gcc-button--secondary"
            onClick={() => navigate(returnPath)}
          >
            {returnLabel}
          </button>
        </section>
      </div>
    )
  }

  const store = snapshotStoreName(snapshot, storeName)
  const offer = snapshotOfferName(snapshot, offerName)
  const offerDetail = snapshotOfferDetail(snapshot)
  const handoffStage = snapshot.handoff?.stage
  const handoffMessage = snapshot.handoff?.message
    || (handoffStage === 'awaiting_materials'
      ? '画面与口播已经锁定，接下来补齐这版内容实际需要的素材。'
      : '画面与口播已经锁定，系统正在准备素材与生成任务。')
  const proposalControlsDisabled = applying
    || discarding
    || undoing
    || sending
    || confirming
    || dirty
    || pendingDirty
    || savingAny
    || !pendingSpeechUnitCount
    || Boolean(pendingDialogueDensityIssue)
  const pendingEditorReady = Boolean(
    pendingRevision
      && loadedPendingRevisionId.current === (pendingRevision.id ?? pendingRevision.revision),
  )
  const comparisonTitle = pendingEditorReady
    ? pendingTitle
    : pendingRevision?.title || '团购引流脚本'
  const comparisonDuration = pendingEditorReady
    ? pendingTargetDuration
    : Number(pendingRevision?.target_duration || pendingRevision?.total_duration || 15)
  const comparisonVisualBeats = pendingEditorReady
    ? pendingVisualBeats
    : revisionVisualBeats(pendingRevision)
  const comparisonSegments = pendingEditorReady
    ? pendingSegments
    : revisionSegments(pendingRevision)

  return (
    <div className="gcc-page">
      <header className="gcc-header">
        <div className="gcc-header__title">
          <button
            type="button"
            className={`gcc-back${leaveIntentPending ? ' is-pending' : ''}`}
            disabled={leaveIntentPending}
            onClick={() => leaveAfterSaving(() => navigate(returnPath))}
            aria-label={leaveIntentPending ? '操作完成后自动返回' : returnLabel}
            aria-busy={leaveIntentPending}
          >
            <span className="gcc-back__arrow" aria-hidden="true">←</span>
            <span>{leaveIntentPending ? '完成后自动返回…' : returnLabel}</span>
          </button>
          <div>
            <span className="gcc-section-label">
              {scriptConfirmed && !productionStarted ? '团购视频制作' : '团购 AI 共创'}
            </span>
            <h1>
              {scriptConfirmed && !productionStarted
                ? '选择参考素材并查看费用'
                : productionStarted
                  ? '查看本次视频制作'
                  : '边聊边确定画面与口播'}
            </h1>
          </div>
        </div>
        <div className="gcc-context" aria-label="本次绑定资料">
          <div><small>门店</small><b>{store}</b></div>
          <span aria-hidden="true">·</span>
          <div><small>团购</small><b>{offer}</b>{offerDetail && <em>{offerDetail}</em>}</div>
          {onChangeContext && !locked && (
            <button
              type="button"
              disabled={applying || discarding || undoing || confirming || sending || savingAny}
              onClick={() => leaveAfterSaving(onChangeContext)}
            >
              更换
            </button>
          )}
        </div>
      </header>

      {(!scriptConfirmed || productionStarted) && (
      <nav className="gcc-mobile-tabs" aria-label="共创工作区" role="tablist">
        <button
          id="gcc-tab-script"
          type="button"
          role="tab"
          aria-selected={mobilePane === 'script'}
          aria-controls="gcc-panel-script"
          tabIndex={mobilePane === 'script' ? 0 : -1}
          className={mobilePane === 'script' ? 'is-active' : ''}
          onClick={() => setMobilePane('script')}
          onKeyDown={event => handleMobileTabKeyDown(event, 'script')}
        >
          画面与口播
          {(dirty || syncFeedback.length > 0) && (
            <i
              aria-label={
                dirty
                  ? '有未保存修改'
                  : '刚刚同步了 AI 修改'
              }
            />
          )}
        </button>
        <button
          id="gcc-tab-chat"
          type="button"
          role="tab"
          aria-selected={mobilePane === 'chat'}
          aria-controls="gcc-panel-chat"
          tabIndex={mobilePane === 'chat' ? 0 : -1}
          className={mobilePane === 'chat' ? 'is-active' : ''}
          onClick={() => setMobilePane('chat')}
          onKeyDown={event => handleMobileTabKeyDown(event, 'chat')}
        >
          和 AI 沟通
          {pendingRevision && !locked && <i aria-label="有待同步的 AI 修改" />}
        </button>
      </nav>
      )}

      {error && (
        <div className="gcc-alert gcc-alert--error" role="alert">
          <span>{error}</span>
          <div className="gcc-alert__actions">
            {blockingPath && (
              <button
                type="button"
                className="gcc-alert__link"
                onClick={() => navigate(blockingPath)}
              >
                查看正在处理的任务
              </button>
            )}
            <button
              type="button"
              className="gcc-alert__dismiss"
              aria-label="关闭错误提示"
              onClick={() => {
                setError('')
                setBlockingPath('')
              }}
            >
              ×
            </button>
          </div>
        </div>
      )}
      {notice && (
        <div className="gcc-alert gcc-alert--notice" role="status">
          <span>{notice}</span>
          <div className="gcc-alert__notice-actions">
            {syncUndo && !locked && (
              <button
                type="button"
                className="gcc-alert__notice-action"
                disabled={undoing || applying || discarding || sending || confirming || dirty || savingAny}
                onClick={() => void undoLastSync()}
              >
                {undoing ? '正在撤销…' : '撤销同步'}
              </button>
            )}
            {pendingRevision
              && !locked
              && proposalChangedSections.length > 0
              && !proposalReviewVisible
              && !dirty
              && saveState !== 'saving'
              && !sending
              && (
              <button
                type="button"
                className="gcc-alert__notice-action"
                onClick={() => showPendingProposal()}
              >
                查看 AI 修改
              </button>
            )}
          </div>
        </div>
      )}

      {scriptConfirmed
        && !productionStarted
        && directorPlan
        && executionPlan
        && productionPreparation
        && (
        <GroupBuyMaterialPreparation
          key={`${productionPreparation.plan_id}:${productionPreparation.version}:${productionPreparation.plan_hash}`}
          sessionId={activeSessionId}
          storeId={snapshot.session.store_id}
          preparation={productionPreparation}
          executionPlan={executionPlan}
          billingName={billingName}
          confirming={confirmingDirector}
          reopening={reopeningProduction}
          onConfirm={confirmDirector}
          onReopen={reopenProduction}
        />
      )}

      {scriptConfirmed
        && !productionStarted
        && (!directorPlan || !executionPlan || !productionPreparation)
        && (
        <section className="gcc-director-plan gcc-director-plan--loading" aria-live="polite">
          <span className="gcc-director-plan__mark" aria-hidden="true">AI</span>
          <div>
            <small>画面与口播已经锁定</small>
            <h2>AI 正在判断这版视频需要哪些参考素材</h2>
            <p>准备完成后，你可以自己选择人物、声音和场景；这一步不会生成视频，也不会扣费。</p>
          </div>
          <i aria-hidden="true" />
        </section>
      )}

      {productionStarted && (
        <section className="gcc-handoff" aria-labelledby="gcc-handoff-title">
          <span className="gcc-handoff__mark" aria-hidden="true">✓</span>
          <div>
            <small>已完成画面与口播共创</small>
            <h2 id="gcc-handoff-title">{handoffMessage}</h2>
            <p>门店、团购、脚本、参考素材和费用已经一起锁定。后面的生成进度会继续留在团购引流里。</p>
          </div>
          <div className="gcc-handoff__actions">
            {onOpenMaterials && (
              <button type="button" className="gcc-button gcc-button--primary" onClick={() => onOpenMaterials(snapshot)}>
                {handoffStage === 'awaiting_materials' ? '继续准备素材' : '查看准备进度'}
              </button>
            )}
            {snapshot.handoff?.video_url && onOpenWorks && (
              <button type="button" className="gcc-button gcc-button--secondary" onClick={() => onOpenWorks(snapshot)}>
                查看成片
              </button>
            )}
          </div>
        </section>
      )}

      {productionStarted && renderHandoff?.(snapshot)}

      {(!scriptConfirmed || productionStarted) && (
      <div className={`gcc-workspace gcc-workspace--${mobilePane}`}>
        <section
          id="gcc-panel-script"
          className="gcc-script"
          role="tabpanel"
          aria-labelledby="gcc-tab-script"
        >
          <div className="gcc-panel-head">
            <div>
              <span>{proposalReviewVisible ? '双版本工作台' : '唯一工作稿'}</span>
              <h2 id="gcc-script-heading">{proposalReviewVisible ? 'AI 修改对比' : '画面与口播'}</h2>
              <p className="gcc-panel-head__summary">
                {proposalReviewVisible
                  ? `${currentRevision.target_duration} 秒当前稿 → ${comparisonDuration} 秒 AI 新稿`
                  : `${targetDuration} 秒 · ${visualBeats.length} 个画面 · ${segments.length} 段口播`}
              </p>
            </div>
            <div
              className={`gcc-save gcc-save--${proposalReviewVisible ? pendingSaveState : syncFeedback.length ? 'saved' : saveState}`}
              role="status"
              aria-live="polite"
            >
              <span>
                {locked
                  ? '已锁定'
                  : discarding
                    ? '正在放弃新稿…'
                  : proposalReviewVisible
                    ? pendingSaveState === 'saving'
                      ? '正在保存 AI 新稿…'
                      : pendingSaveState === 'saved'
                        ? 'AI 新稿已保存'
                        : pendingSaveState === 'error'
                          ? 'AI 新稿保存失败'
                          : pendingDirty
                            ? 'AI 新稿等待保存'
                            : '当前稿未改变'
                  : undoing
                    ? '正在撤销同步…'
                    : syncFeedback.length
                      ? `已同步${sectionListText(syncFeedback)}`
                  : saveState === 'saving'
                    ? '正在保存…'
                    : saveState === 'saved'
                      ? '已自动保存'
                      : saveState === 'error'
                        ? '保存失败'
                        : dirty
                          ? '等待自动保存'
                          : revisionLabel(currentRevision)}
              </span>
              {(proposalReviewVisible ? pendingSaveState === 'error' : saveState === 'error') && (
                <button
                  type="button"
                  onClick={() => void (proposalReviewVisible ? savePendingEditor() : saveEditor())}
                >
                  重试保存
                </button>
              )}
            </div>
          </div>

          <div className={`gcc-script__body${proposalReviewVisible ? ' gcc-script__body--comparison' : ''}`}>
            {proposalReviewVisible && pendingRevision ? (
              <>
                <RevisionComparisonTimeline
                  currentRevision={currentRevision}
                  candidateTitle={comparisonTitle}
                  candidateDuration={comparisonDuration}
                  candidateVisualBeats={comparisonVisualBeats}
                  candidateDialogueSegments={comparisonSegments}
                  changeCount={proposalDiff.changeCount}
                  locked={sending || applying || discarding || confirming}
                  titleManuallyEdited={pendingTitleTouched}
                  manuallyEditedVisualIds={pendingVisualTouched}
                  manuallyEditedDialogueIds={pendingDialogueTouched}
                  saveStatus={pendingSaveState}
                  onTitleChange={updatePendingTitle}
                  onVisualChange={updatePendingVisualBeat}
                  onDialogueChange={updatePendingSegment}
                />
                {pendingSilenceNotice && (
                  <aside className="gcc-proposal-review__timing-note gcc-comparison-timing-note" role="note">
                    <b>AI 新稿的口播没有覆盖完整时长</b>
                    <span>{pendingSilenceNotice}</span>
                  </aside>
                )}
              </>
            ) : (
              <>
                <label className={`gcc-title-field${syncFeedback.includes('meta') ? ' is-sync-highlight' : ''}`}>
                  <span>视频标题</span>
                  <input
                    value={title}
                    maxLength={80}
                    disabled={editorFrozen}
                    onChange={event => updateTitle(event.target.value)}
                  />
                </label>

                <div className="gcc-dual-summary">
                  <span className={dialogueTooDense ? 'is-too-dense' : ''}>
                    {speechUnitCount} 个有效口播字 · 自然语速约 {estimatedSpeechSeconds} 秒
                  </span>
                  <span>画面和口播分别安排，不要求一一对应</span>
                  <span>事实以已绑定门店和团购为准</span>
                </div>

                {timelineUpgradeError && !locked && (
                  <section className="gcc-timeline-upgrade" role="alert">
                    <div>
                      <b>这份旧稿需要重新保存</b>
                      <p>{timelineUpgradeError.message}</p>
                      <small>你可以先检查或修改下面的画面与口播；保存成功后才能确认制作方案。</small>
                    </div>
                    <button
                      type="button"
                      className="gcc-button gcc-button--secondary"
                      disabled={editorFrozen || saveState === 'saving' || dialogueTooDense}
                      onClick={() => void saveEditor()}
                    >
                      {saveState === 'saving' ? '正在保存…' : '保存为新版时间线'}
                    </button>
                  </section>
                )}

                <DualTrackTimeline
                  targetDuration={targetDuration}
                  visualBeats={visualBeats}
                  dialogueSegments={segments}
                  locked={editorFrozen}
                  highlightSections={syncFeedback}
                  onVisualChange={updateVisualBeat}
                  onDialogueChange={updateSegment}
                />
              </>
            )}
          </div>

          <footer className="gcc-script__footer">
            <div>
              <b>
                {locked
                  ? '画面与口播已经确认'
                  : proposalReviewVisible
                    ? sending
                      ? 'AI 正在继续修改新稿'
                      : '确认是否用新稿替换当前稿'
                    : '确认前可以一直修改'}
              </b>
              <span>
                {locked
                  ? productionStarted
                    ? '后续修改需要重新发起一次共创。'
                    : '参考素材还在选择中；需要改稿可以点上方“返回修改脚本”。'
                  : proposalReviewVisible
                    ? '新稿可以继续修改；替换时会一次应用标题、画面、口播和时长。'
                    : timelineUpgradeError
                      ? '请先检查并保存这份旧稿，再继续选择参考素材。'
                      : '继续后会选择人物、声音和场景，最终确认前不会生成视频。'}
            </span>
            </div>
            {!locked && proposalReviewVisible ? (
              <div className="gcc-comparison-actions">
                <button
                  type="button"
                  className="gcc-button gcc-button--secondary"
                  disabled={applying || discarding || undoing || sending || confirming || pendingSaveState === 'saving'}
                  onClick={() => void discardPending()}
                >
                  {discarding ? '正在保留…' : '保留当前稿'}
                </button>
                <button
                  type="button"
                  className="gcc-button gcc-button--primary gcc-confirm"
                  disabled={proposalControlsDisabled || !proposalChangedSections.length}
                  onClick={() => void applyPending()}
                >
                  {applying
                    ? '正在替换…'
                    : pendingDirty
                      ? '保存新稿后才能替换'
                      : '用这版替换当前稿'}
                </button>
              </div>
            ) : !locked ? (
              <button
                type="button"
                className="gcc-button gcc-button--primary gcc-confirm"
                disabled={
                  confirming
                  || sending
                  || applying
                  || discarding
                  || undoing
                  || savingAny
                  || !speechUnitCount
                  || dialogueTooDense
                  || Boolean(timelineUpgradeError)
                }
                onClick={() => void confirmScript()}
              >
                {confirming ? '正在整理素材需求…' : '继续，选择参考素材'}
              </button>
            ) : null}
          </footer>
        </section>

        <aside
          id="gcc-panel-chat"
          className="gcc-chat"
          role="tabpanel"
          aria-labelledby="gcc-tab-chat"
        >
          <header className="gcc-chat__head">
            <div className="gcc-ai-mark" aria-hidden="true">AI</div>
            <div>
              <h2 id="gcc-chat-heading">画面与口播共创助手</h2>
              <p>
                {locked
                  ? '本次内容已经确认'
                  : confirming
                    ? '正在锁定画面与口播…'
                    : undoing
                      ? '正在撤销刚才的同步…'
                    : applying
                      ? '正在替换当前稿…'
                      : chatOperationUnknown
                        ? '正在确认上一条请求状态…'
                      : sending
                        ? '正在理解你的要求…'
                        : '在线 · 可以讨论，也可以直接提出修改'}
              </p>
            </div>
          </header>

          <div className="gcc-chat__context">
            <span>它已经知道</span>
            <p>{store} · {offer}</p>
          </div>

          <div
            ref={chatMessagesRef}
            className="gcc-chat__messages"
            onScroll={event => {
              const container = event.currentTarget
              chatShouldFollowRef.current = (
                container.scrollHeight - container.scrollTop - container.clientHeight <= 48
              )
            }}
          >
            {!messages.length && (
              <div className="gcc-chat__empty">
                <b>像聊天一样说就行</b>
                <p>可以问“这版哪里最弱”，也可以说“第二句从热敷开始”。形成明确修改后，左侧会出现一份完整的 AI 新稿供你对比。</p>
              </div>
            )}
            {messages.map((message, index) => {
              const key = messageKey(message, index)
              const animateAssistantReply = message.role === 'assistant'
                && message.id != null
                && String(message.id) === progressiveAssistantMessageId
              return (
                <article
                  className={`gcc-message gcc-message--${message.role}${message.kind === 'clarification' ? ' gcc-message--clarification' : ''}`}
                  key={key}
                >
                  <small>{message.role === 'user' ? '你' : message.role === 'system' ? '系统' : '共创助手'} {formatTime(message.created_at)}</small>
                  <p className={animateAssistantReply ? 'gcc-message__progressive' : undefined}>
                    <ProgressiveAssistantMessage
                      key={animateAssistantReply ? `revealing-${key}` : `settled-${key}`}
                      content={message.content}
                      animate={animateAssistantReply}
                      onProgress={followProgressiveAssistantMessage}
                    />
                  </p>
                </article>
              )
            })}
            {chatOperation && showChatOperationBubble && (
              <ChatOperationBubble
                operation={chatOperation}
                hasPendingChanges={
                  chatOperationOwnsPendingProposal
                    && proposalChangedSections.length > 0
                }
                changeCount={chatOperationOwnsPendingProposal ? proposalDiff.changeCount : 0}
                changes={chatOperationOwnsPendingProposal
                  ? proposalDiff.sections.map(section => ({
                      section: section.section,
                      label: section.label,
                      count: section.items.length,
                    }))
                  : []}
                stopping={stoppingChat}
                retrying={retryingChat}
                refreshing={refreshingChat}
                onShowChanges={() => showPendingProposal()}
                onShowSection={section => showPendingProposal(section)}
                onRetry={() => void retryChatOperation()}
                onRefresh={() => void refreshChatOperation()}
              />
            )}
            {pendingRevision
              && !locked
              && !dirty
              && !sending
              && (
                chatOperation?.status !== 'succeeded'
                || !chatOperationOwnsPendingProposal
              )
              && (
              <section
                id="gcc-chat-proposal"
                className="gcc-chat-proposal gcc-chat-proposal--summary"
                aria-labelledby="gcc-chat-proposal-title"
              >
                <header>
                  <small>{proposalChangedSections.length ? 'AI 已整理好修改' : '本轮没有新修改'}</small>
                  <h3 id="gcc-chat-proposal-title">
                    {proposalChangedSections.length
                      ? `AI 建议修改${naturalSectionListText(proposalChangedSections)}（${proposalDiff.changeCount} 处）`
                      : '左侧当前稿不需要同步'}
                  </h3>
                  <p>
                    {proposalChangedSections.length
                      ? `${unchangedProposalSections.length ? `${sectionListText(unchangedProposalSections)}保持不变。` : ''}左侧已同时保留当前稿和完整 AI 新稿。`
                      : 'AI 的这版内容与左侧当前稿一致，可以继续聊天提出更具体的要求。'}
                  </p>
                </header>

                {proposalChangedSections.length > 0 ? (
                  <>
                    <ul className="gcc-chat-proposal__summary-list" aria-label="AI 修改摘要">
                      {proposalDiff.sections.map(section => (
                        <li key={section.section}>
                          <button
                            type="button"
                            onClick={() => showPendingProposal(section.section)}
                          >
                            <span>{section.label}</span>
                            <b>{section.items.length} 处 · 去查看</b>
                          </button>
                        </li>
                      ))}
                    </ul>
                    {pendingSilenceNotice && (
                      <p className="gcc-chat-proposal__timing">{pendingSilenceNotice}</p>
                    )}
                    <footer className="gcc-chat-proposal__open">
                      <button
                        type="button"
                        onClick={() => showPendingProposal()}
                      >
                        定位到左侧完整对比
                      </button>
                    </footer>
                    <p className="gcc-chat-proposal__note">这里仅显示摘要；应用和放弃操作都在左侧。</p>
                  </>
                ) : (
                  <p className="gcc-chat-proposal__note gcc-chat-proposal__note--empty">
                    没有检测到需要覆盖左侧的内容。
                  </p>
                )}
              </section>
            )}
          </div>

          {!locked && (
            <>
              <div className="gcc-chat__quick" aria-label="常用修改要求">
                {quickInstructions.map(instruction => (
                  <button
                    type="button"
                    key={instruction}
                    disabled={sending || applying || discarding || undoing || confirming || savingAny}
                    onClick={() => sendQuickInstruction(instruction)}
                  >
                    {instruction}
                  </button>
                ))}
              </div>
              <form id="gcc-chat-form" className="gcc-chat__form" onSubmit={submitMessage}>
                <label htmlFor="gcc-chat-input" className="gcc-visually-hidden">和 AI 讨论，或告诉 AI 想怎么修改</label>
                <textarea
                  id="gcc-chat-input"
                  value={chatInput}
                  rows={3}
                  maxLength={300}
                  placeholder={chatOperationUnknown
                    ? '可以先写下一条，确认上一条状态后再发送…'
                    : sending
                      ? '可以先写下一条，当前生成完成后再发送…'
                      : '可以问问题，也可以直接说想怎么改…'}
                  disabled={applying || discarding || undoing || confirming || savingAny}
                  onChange={event => setChatInput(event.target.value)}
                  onKeyDown={event => {
                    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                      event.preventDefault()
                      event.currentTarget.form?.requestSubmit()
                    }
                  }}
                />
                <div>
                  <small>
                    {chatOperationUnknown
                      ? '可以继续输入 · 先确认上一条请求状态'
                      : sending
                        ? '可以继续输入 · 当前任务完成后再发送'
                        : 'Enter 发送 · Shift + Enter 换行'}
                  </small>
                  {canStopChatOperation ? (
                    <button
                      type="button"
                      className="gcc-chat__stop"
                      disabled={
                        submittingMessage
                        || stoppingChat
                        || chatOperation?.status === 'cancel_requested'
                      }
                      aria-label={stoppingChat ? '正在停止生成' : '停止生成'}
                      onClick={() => void stopChatOperation()}
                    >
                      <span>{stoppingChat || chatOperation?.status === 'cancel_requested' ? '停止中' : '停止生成'}</span>
                      <b aria-hidden="true">■</b>
                    </button>
                  ) : (
                    <button
                      type="submit"
                      disabled={
                        applying
                        || discarding
                        || undoing
                        || confirming
                        || savingAny
                        || sending
                        || !chatInput.trim()
                      }
                      aria-label="发送给 AI"
                    >
                      <span>发送</span>
                      <b aria-hidden="true">↑</b>
                    </button>
                  )}
                </div>
              </form>
            </>
          )}

          {locked && (
            <div className="gcc-chat__locked">
              <b>{productionStarted ? '这次沟通已经收口' : '脚本已暂时锁定'}</b>
              <p>
                {productionStarted
                  ? '脚本、素材和费用已经锁定，避免生成过程中内容发生变化。'
                  : '正在选择参考素材；需要继续聊天时，点上方“返回修改脚本”。'}
              </p>
            </div>
          )}
        </aside>
      </div>
      )}
    </div>
  )
}
