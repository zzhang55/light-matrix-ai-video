import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, loadMe } from '../../api/client'
import type {
  MeResponse,
  StoreOffer,
  StoreOffersResponse,
  StoreSummary,
  StoresResponse,
} from '../../api/types'
import { createCoCreateSession } from '../group-buy-cocreate'
import {
  cancelUnfinishedCoCreateSession,
  createUnfinishedSessionCancelRequestId,
  loadUnfinishedCoCreateSessions,
} from '../jobs/api'
import type { UnfinishedCoCreateSession } from '../jobs/types'
import type {
  GroupBuyLaunchPayload,
  GroupBuyWorkspacePageProps,
} from './types'
import './group-buy-workspace.css'

const requestExamples = [
  '做一条 15 秒肩颈放松团购视频，语气真诚，不夸大效果',
  '面向附近上班族，开头直接说久坐肩颈紧的问题',
  '突出环境安静和手法专业，结尾自然引导预约',
]

interface GroupBuyRecognitionSelection {
  resolution: 'existing' | 'proposal'
  record?: Record<string, unknown>
  proposal?: Record<string, unknown>
}

interface GroupBuyRecognition {
  store: GroupBuyRecognitionSelection
  offer: GroupBuyRecognitionSelection
  warnings?: Array<{ code?: string; message?: string }>
  organization_source?: 'injected_organizer' | 'deterministic' | string
  organization_warning?: string
}

interface GroupBuyOrganizeResponse { recognition: GroupBuyRecognition }
interface GroupBuyConfirmResponse {
  store: StoreSummary
  offer: StoreOffer
}

interface GroupBuyWorkspaceDraft {
  version: 1
  userId: number
  storeId: number
  offerId: number | null
  contextConfirmed: boolean
  brief: string
  organizerOpen: boolean
  storeInput: string
  offerInput: string
}

function draftStorageKey(userId: number) {
  return `light-matrix:group-buy-workspace:draft:v1:${userId}`
}

function readWorkspaceDraft(me?: MeResponse): GroupBuyWorkspaceDraft | null {
  if (typeof window === 'undefined' || !me?.user?.id) return null
  try {
    const parsed = JSON.parse(window.sessionStorage.getItem(draftStorageKey(me.user.id)) || 'null')
    if (
      !parsed
      || parsed.version !== 1
      || parsed.userId !== me.user.id
      || !Number.isInteger(parsed.storeId)
      || parsed.storeId <= 0
      || (me.store?.id && parsed.storeId !== me.store.id)
    ) return null
    return {
      version: 1,
      userId: me.user.id,
      storeId: parsed.storeId,
      offerId: Number.isInteger(parsed.offerId) && parsed.offerId > 0 ? parsed.offerId : null,
      contextConfirmed: parsed.contextConfirmed === true,
      brief: String(parsed.brief || '').slice(0, 500),
      organizerOpen: parsed.organizerOpen === true,
      storeInput: String(parsed.storeInput || '').slice(0, 1000),
      offerInput: String(parsed.offerInput || '').slice(0, 2000),
    }
  } catch {
    return null
  }
}

function recognitionLabel(selection: GroupBuyRecognitionSelection, key: string) {
  const source = selection.record || selection.proposal || {}
  return String(source[key] || '').trim()
}

function recognitionValue(selection: GroupBuyRecognitionSelection, key: string) {
  const source = selection.record || selection.proposal || {}
  const raw = source[key]
  if (Array.isArray(raw)) {
    return raw.map((item) => {
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>
        return String(record.source_text || record.name || '').trim()
      }
      return String(item || '').trim()
    }).filter(Boolean).join('、')
  }
  return String(raw || '').trim()
}

function RecognitionFacts({
  selection,
  fields,
}: {
  selection: GroupBuyRecognitionSelection
  fields: Array<[string, string]>
}) {
  const rows = fields
    .map(([key, label]) => ({ key, label, value: recognitionValue(selection, key) }))
    .filter(item => item.value)
  if (!rows.length) return <p>其他资料暂未填写，后续可在设置中补充。</p>
  return (
    <dl className="gbw-organizer__facts">
      {rows.map(item => (
        <div key={item.key}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  )
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function offerDescription(offer: StoreOffer) {
  return (
    offer.source_text
    || offer.components?.map(item => item.source_text || item.name).filter(Boolean).join(' + ')
    || offer.service_items?.filter(Boolean).join(' + ')
    || offer.name
  )
}

function offerPrice(offer: StoreOffer) {
  return offer.price_text || offer.deal_price || ''
}

function StatusMessage({ tone = 'neutral', children }: {
  tone?: 'neutral' | 'success' | 'warning' | 'danger'
  children: ReactNode
}) {
  return (
    <div
      className={`gbw-status gbw-status--${tone}`}
      role={tone === 'danger' ? 'alert' : 'status'}
      aria-live={tone === 'danger' ? 'assertive' : 'polite'}
    >
      {children}
    </div>
  )
}

function ResumeDraftActions({
  draft,
  onCancelled,
}: {
  draft: UnfinishedCoCreateSession
  onCancelled: (draftId: number) => Promise<void>
}) {
  const [phase, setPhase] = useState<'idle' | 'confirming' | 'submitting'>('idle')
  const [error, setError] = useState('')
  const cancelButtonRef = useRef<HTMLButtonElement>(null)
  const declineButtonRef = useRef<HTMLButtonElement>(null)
  const requestIdRef = useRef('')

  useEffect(() => {
    if (phase !== 'confirming') return
    const frame = window.requestAnimationFrame(() => declineButtonRef.current?.focus())
    return () => window.cancelAnimationFrame(frame)
  }, [phase])

  function openConfirmation() {
    requestIdRef.current = createUnfinishedSessionCancelRequestId(draft.id)
    setError('')
    setPhase('confirming')
  }

  function closeConfirmation() {
    requestIdRef.current = ''
    setError('')
    setPhase('idle')
    window.requestAnimationFrame(() => cancelButtonRef.current?.focus())
  }

  async function submitCancellation() {
    if (phase === 'submitting') return
    const requestId = requestIdRef.current || createUnfinishedSessionCancelRequestId(draft.id)
    requestIdRef.current = requestId
    setError('')
    setPhase('submitting')
    try {
      await cancelUnfinishedCoCreateSession(draft.id, requestId, draft.session_version)
      await onCancelled(draft.id)
    } catch (reason) {
      setError(errorMessage(reason, '暂时无法取消，请稍后再试。'))
      setPhase('confirming')
    }
  }

  if (phase === 'idle') {
    return (
      <div className="gbw-resume__actions">
        <Link className="gbw-resume__action" to={draft.resume_path} state={{ from: '/group-buy' }}>
          {draft.action_label}<span aria-hidden="true">→</span>
        </Link>
        <button
          ref={cancelButtonRef}
          className="gbw-resume__cancel"
          type="button"
          onClick={openConfirmation}
        >
          取消创作
        </button>
      </div>
    )
  }

  return (
    <div
      className="gbw-resume-cancel"
      role="group"
      aria-label={`取消未完成创作：${draft.title}`}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && phase !== 'submitting') closeConfirmation()
      }}
    >
      <p>{draft.display_status === 'ai_working'
        ? 'AI 正在处理；取消后本轮结果不会保存。已有成片不会受到影响。'
        : '仅移除这条未完成创作，不会影响已经生成的成片。'}</p>
      {error && <span className="gbw-resume-cancel__error" role="alert">{error}</span>}
      <div className="gbw-resume-cancel__buttons">
        <button
          ref={declineButtonRef}
          type="button"
          onClick={closeConfirmation}
          disabled={phase === 'submitting'}
        >
          暂不取消
        </button>
        <button
          className="gbw-resume-cancel__confirm"
          type="button"
          onClick={() => void submitCancellation()}
          disabled={phase === 'submitting'}
        >
          {phase === 'submitting' ? '正在取消…' : '确认取消'}
        </button>
      </div>
    </div>
  )
}

function Stepper({ activeStep }: { activeStep: 1 | 2 }) {
  const steps = [
    ['确认门店与团购', '先锁定本次创作对象'],
    ['告诉 AI 你的想法', '有想法就说，没想法也能开始'],
  ] as const
  return (
    <ol className="gbw-stepper" aria-label="团购引流创作进度">
      {steps.map(([title, description], index) => {
        const step = (index + 1) as 1 | 2
        const state = step < activeStep ? 'complete' : step === activeStep ? 'active' : 'pending'
        return (
          <li key={title} className={`gbw-step gbw-step--${state}`} aria-current={state === 'active' ? 'step' : undefined}>
            <span className="gbw-step__number" aria-hidden="true">{state === 'complete' ? '✓' : step}</span>
            <span className="gbw-step__copy">
              <b>{title}</b>
              <small>{description}</small>
            </span>
          </li>
        )
      })}
    </ol>
  )
}

export function GroupBuyWorkspacePage({
  me,
  onMeChange,
  onLaunch,
  storeSettingsUrl = '/store?returnTo=/group-buy',
}: GroupBuyWorkspacePageProps) {
  const navigate = useNavigate()
  const [restoredDraft] = useState<GroupBuyWorkspaceDraft | null>(() => readWorkspaceDraft(me))
  const [sessionMe, setSessionMe] = useState<MeResponse | null>(me || null)
  const [sessionLoading, setSessionLoading] = useState(!me)
  const [sessionError, setSessionError] = useState('')
  const [stores, setStores] = useState<StoreSummary[]>(() => me?.store ? [me.store] : [])
  const [activeStoreId, setActiveStoreId] = useState<number | null>(restoredDraft?.storeId || me?.store?.id || null)
  const [storesLoading, setStoresLoading] = useState(true)
  const [storesError, setStoresError] = useState('')
  const [storesReloadKey, setStoresReloadKey] = useState(0)
  const [switchingStoreId, setSwitchingStoreId] = useState<number | null>(null)
  const [offers, setOffers] = useState<StoreOffer[]>([])
  const [offersLoading, setOffersLoading] = useState(false)
  const [offersError, setOffersError] = useState('')
  const [resourcesReloadKey, setResourcesReloadKey] = useState(0)
  const [selectedOfferId, setSelectedOfferId] = useState<number | null>(restoredDraft?.offerId || null)
  const selectedOfferIdRef = useRef<number | null>(restoredDraft?.offerId || null)
  const [contextConfirmed, setContextConfirmed] = useState(restoredDraft?.contextConfirmed || false)
  const [organizerOpen, setOrganizerOpen] = useState(restoredDraft?.organizerOpen || false)
  const [storeInput, setStoreInput] = useState(restoredDraft?.storeInput || '')
  const [offerInput, setOfferInput] = useState(restoredDraft?.offerInput || '')
  const [recognition, setRecognition] = useState<GroupBuyRecognition | null>(null)
  const [organizing, setOrganizing] = useState(false)
  const [confirmingRecognition, setConfirmingRecognition] = useState(false)
  const [recognitionError, setRecognitionError] = useState('')
  const [duplicateAcknowledged, setDuplicateAcknowledged] = useState(false)
  const [brief, setBrief] = useState(restoredDraft?.brief || '')
  const [launching, setLaunching] = useState(false)
  const [launchError, setLaunchError] = useState('')
  const [latestDraft, setLatestDraft] = useState<UnfinishedCoCreateSession | null>(null)
  const [latestDraftLoading, setLatestDraftLoading] = useState(true)
  const [latestDraftError, setLatestDraftError] = useState('')
  const [latestDraftNotice, setLatestDraftNotice] = useState('')
  const [latestDraftReloadKey, setLatestDraftReloadKey] = useState(0)
  const cancelledDraftIdsRef = useRef(new Set<number>())
  const contextHeadingRef = useRef<HTMLHeadingElement>(null)
  const cocreateRequestRef = useRef<{ contextKey: string; requestId: string } | null>(null)

  useEffect(() => {
    if (me) {
      setSessionMe(me)
      setSessionLoading(false)
    }
  }, [me])

  useEffect(() => {
    let cancelled = false
    setLatestDraftLoading(true)
    setLatestDraftError('')
    void loadUnfinishedCoCreateSessions(1)
      .then((items) => {
        if (!cancelled) {
          setLatestDraft(items.find(item => !cancelledDraftIdsRef.current.has(item.id)) || null)
        }
      })
      .catch((reason) => {
        if (!cancelled) setLatestDraftError(errorMessage(reason, '上次创作暂时没有加载成功。'))
      })
      .finally(() => {
        if (!cancelled) setLatestDraftLoading(false)
      })
    return () => { cancelled = true }
  }, [latestDraftReloadKey, sessionMe?.user?.id])

  async function handleLatestDraftCancelled(draftId: number) {
    cancelledDraftIdsRef.current.add(draftId)
    setLatestDraft(current => current?.id === draftId ? null : current)
    setLatestDraftError('')
    setLatestDraftNotice('未完成创作已取消，已有成片不会受到影响。')
    setLatestDraftLoading(true)
    setLatestDraftReloadKey(key => key + 1)
    window.requestAnimationFrame(() => contextHeadingRef.current?.focus())
  }

  useEffect(() => {
    selectedOfferIdRef.current = selectedOfferId
  }, [selectedOfferId])

  useEffect(() => {
    const userId = sessionMe?.user?.id
    if (!userId || !activeStoreId || typeof window === 'undefined') return
    const draft: GroupBuyWorkspaceDraft = {
      version: 1,
      userId,
      storeId: activeStoreId,
      offerId: selectedOfferId,
      contextConfirmed,
      brief,
      organizerOpen,
      storeInput,
      offerInput,
    }
    try {
      window.sessionStorage.setItem(
        draftStorageKey(userId),
        JSON.stringify(draft),
      )
    } catch {
      // Session storage can be unavailable in browser privacy modes.
    }
  }, [
    activeStoreId,
    brief,
    contextConfirmed,
    offerInput,
    organizerOpen,
    selectedOfferId,
    sessionMe?.user?.id,
    storeInput,
  ])

  useEffect(() => {
    if (me) return
    let cancelled = false
    setSessionLoading(true)
    setSessionError('')
    void loadMe()
      .then((next) => {
        if (!cancelled) setSessionMe(next)
      })
      .catch((reason) => {
        if (!cancelled) setSessionError(errorMessage(reason, '登录信息暂时没有加载成功。'))
      })
      .finally(() => {
        if (!cancelled) setSessionLoading(false)
      })
    return () => { cancelled = true }
  }, [me])

  useEffect(() => {
    const controller = new AbortController()
    setStoresLoading(true)
    setStoresError('')
    void api<StoresResponse>('/api/stores', {
      signal: controller.signal,
      cache: 'no-store',
    })
      .then((response) => {
        if (controller.signal.aborted) return
        const nextStores = Array.isArray(response.items) ? response.items : []
        const fallbackStore = sessionMe?.store
        setStores(nextStores.length ? nextStores : fallbackStore ? [fallbackStore] : [])
        setActiveStoreId(response.active_store_id ?? fallbackStore?.id ?? nextStores[0]?.id ?? null)
      })
      .catch((reason) => {
        if (controller.signal.aborted) return
        setStoresError(errorMessage(reason, '门店列表暂时没有加载成功。'))
      })
      .finally(() => {
        if (!controller.signal.aborted) setStoresLoading(false)
      })
    return () => controller.abort()
  }, [storesReloadKey, sessionMe?.store])

  useEffect(() => {
    if (!activeStoreId) {
      setOffers([])
      setOffersLoading(false)
      return
    }
    const controller = new AbortController()
    setOffersLoading(true)
    setOffersError('')
    void api<StoreOffersResponse>('/api/store-offers?status=active', {
      signal: controller.signal,
      cache: 'no-store',
    })
      .then((response) => {
        if (controller.signal.aborted) return
        const nextOffers = Array.isArray(response.items) ? response.items : []
        setOffers(nextOffers)
        const pendingOfferId = selectedOfferIdRef.current
        if (pendingOfferId && !nextOffers.some(item => item.id === pendingOfferId)) {
          setContextConfirmed(false)
          setBrief('')
        }
        setSelectedOfferId((current) => {
          if (current && nextOffers.some(item => item.id === current)) return current
          const preferredId = sessionMe?.store?.id === activeStoreId
            ? sessionMe.store.default_offer_id
            : null
          return nextOffers.find(item => item.id === preferredId)?.id || nextOffers[0]?.id || null
        })
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setOffersError(errorMessage(reason, '当前门店的团购项目读取失败。'))
      })
      .finally(() => {
        if (!controller.signal.aborted) setOffersLoading(false)
      })
    return () => controller.abort()
  }, [activeStoreId, resourcesReloadKey, sessionMe?.store?.default_offer_id, sessionMe?.store?.id])

  const currentStore = useMemo(
    () => stores.find(item => item.id === activeStoreId) || (
      sessionMe?.store?.id === activeStoreId ? sessionMe.store : null
    ),
    [activeStoreId, sessionMe?.store, stores],
  )
  const selectedOffer = useMemo(
    () => offers.find(item => item.id === selectedOfferId) || null,
    [offers, selectedOfferId],
  )
  const activeStep: 1 | 2 = contextConfirmed ? 2 : 1

  async function switchStore(storeId: number) {
    if (storeId === activeStoreId || switchingStoreId !== null) return
    setSwitchingStoreId(storeId)
    setStoresError('')
    setLaunchError('')
    let switched = false
    try {
      const response = await api<{ store?: StoreSummary }>(`/api/stores/${storeId}/switch`, {
        method: 'POST',
        body: JSON.stringify({}),
      })
      switched = true
      const nextStoreId = response.store?.id || storeId
      setActiveStoreId(nextStoreId)
      setSelectedOfferId(null)
      setContextConfirmed(false)
      setBrief('')
      setOrganizerOpen(false)
      setRecognition(null)
      setRecognitionError('')
      setDuplicateAcknowledged(false)
      setOffers([])
      setResourcesReloadKey(current => current + 1)
      const nextMe = await loadMe()
      setSessionMe(nextMe)
      onMeChange?.(nextMe)
    } catch (reason) {
      setStoresError(
        switched
          ? '门店已经切换，但最新登录资料没有同步成功。团购和素材仍会按新门店重新读取。'
          : errorMessage(reason, '门店切换失败，请稍后重试。'),
      )
    } finally {
      setSwitchingStoreId(null)
    }
  }

  function changeOffer(offerId: number) {
    setSelectedOfferId(offerId || null)
    setContextConfirmed(false)
    setBrief('')
    setLaunchError('')
  }

  async function organizeContext() {
    if (organizing || !offerInput.trim()) return
    setOrganizing(true)
    setRecognitionError('')
    setRecognition(null)
    setDuplicateAcknowledged(false)
    try {
      const response = await api<GroupBuyOrganizeResponse>('/api/group-buy/organize', {
        method: 'POST',
        body: JSON.stringify({
          store_input: storeInput.trim() || (activeStoreId ? { id: activeStoreId } : ''),
          offer_input: offerInput.trim(),
        }),
      })
      setRecognition(response.recognition)
    } catch (reason) {
      setRecognitionError(errorMessage(reason, '资料暂时没有整理成功，请检查后重试。'))
    } finally {
      setOrganizing(false)
    }
  }

  async function confirmRecognizedContext() {
    if (!recognition || confirmingRecognition) return
    setConfirmingRecognition(true)
    setRecognitionError('')
    try {
      const response = await api<GroupBuyConfirmResponse>('/api/group-buy/confirm', {
        method: 'POST',
        body: JSON.stringify({
          recognition,
          acknowledge_possible_duplicates: duplicateAcknowledged,
        }),
      })
      setActiveStoreId(response.store.id)
      setStores(current => [response.store, ...current.filter(item => item.id !== response.store.id)])
      setOffers([response.offer])
      setSelectedOfferId(response.offer.id)
      setContextConfirmed(true)
      setOrganizerOpen(false)
      setRecognition(null)
      setStoreInput('')
      setOfferInput('')
      setStoresReloadKey(current => current + 1)
      setResourcesReloadKey(current => current + 1)
      try {
        const nextMe = await loadMe()
        setSessionMe(nextMe)
        onMeChange?.(nextMe)
      } catch {
        setStoresError('门店与团购已经保存，但页面顶部的门店名称暂未刷新。重新进入页面即可同步。')
      }
    } catch (reason) {
      setRecognitionError(errorMessage(reason, '门店与团购确认失败，请重试。'))
    } finally {
      setConfirmingRecognition(false)
    }
  }

  function launchPayload(): GroupBuyLaunchPayload | null {
    if (!activeStoreId || !selectedOffer) return null
    return {
      source: 'group-buy-workspace',
      storeId: activeStoreId,
      offerId: selectedOffer.id,
      offerVersion: selectedOffer.version || 1,
      mode: 'ai-cocreate',
      brief: brief.trim(),
    }
  }

  async function beginCreation(noIdea: boolean) {
    const payload = launchPayload()
    if (!payload || launching) return
    setLaunching(true)
    setLaunchError('')
    try {
      const contextKey = `${payload.storeId}:${payload.offerId}:${payload.offerVersion}:${noIdea ? 'blank' : payload.brief}`
      if (cocreateRequestRef.current?.contextKey !== contextKey) {
        const suffix = typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`
        cocreateRequestRef.current = {
          contextKey,
          requestId: `group-buy-cocreate-${suffix}`.slice(0, 96),
        }
      }
      const created = await createCoCreateSession({
        store_id: payload.storeId,
        offer_id: payload.offerId,
        expected_offer_version: payload.offerVersion,
        request_id: cocreateRequestRef.current.requestId,
        initial_message: noIdea ? undefined : payload.brief || undefined,
        start_from_blank: noIdea,
      })
      await onLaunch?.(payload)
      navigate(`/group-buy/ai/${created.session.id}`, { state: { from: '/group-buy' } })
    } catch (reason) {
      setLaunchError(errorMessage(reason, '暂时没能进入 AI 共创，请重试。'))
    } finally {
      setLaunching(false)
    }
  }

  const canLaunch = Boolean(contextConfirmed && activeStoreId && selectedOffer)

  if (sessionLoading && !sessionMe) {
    return <div className="gbw-page"><div className="gbw-loading-panel" role="status">正在准备团购引流工作台…</div></div>
  }

  return (
    <div className="gbw-page">
      <header className="gbw-hero">
        <div>
          <span className="gbw-hero__label">团购引流</span>
          <h1>确认门店和团购，然后告诉 AI 你想怎么做</h1>
          <p>有想法就说一句；暂时没想法，AI 也会先写一版。脚本始终可见、可聊、可改。</p>
        </div>
        {contextConfirmed && currentStore && selectedOffer && (
          <div className="gbw-bound-context" aria-label="本次创作对象">
            <span>本次创作</span>
            <b>{currentStore.name}</b>
            <small>{selectedOffer.name}</small>
            <button type="button" onClick={() => setContextConfirmed(false)}>更换</button>
          </div>
        )}
      </header>

      {(latestDraftLoading || latestDraft || latestDraftError) && (
        <section className="gbw-resume" aria-labelledby="gbw-resume-title" aria-busy={latestDraftLoading}>
          {latestDraftLoading && !latestDraft ? (
            <div className="gbw-resume__loading" role="status">正在找回上次创作…</div>
          ) : latestDraft ? (
            <>
              <div className={`gbw-resume__state gbw-resume__state--${latestDraft.display_status}`} aria-hidden="true">
                <span>继续</span>
              </div>
              <div className="gbw-resume__copy">
                <span>继续上次创作 · {latestDraft.status_label}</span>
                <h2 id="gbw-resume-title">{latestDraft.title}</h2>
                <p>
                  {[latestDraft.store_name, latestDraft.offer_name].filter(Boolean).join(' · ')}
                  {(latestDraft.store_name || latestDraft.offer_name) && latestDraft.status_message ? '　' : ''}
                  {latestDraft.status_message}
                </p>
              </div>
              <ResumeDraftActions
                draft={latestDraft}
                onCancelled={handleLatestDraftCancelled}
              />
            </>
          ) : (
            <div className="gbw-resume__error" role="status">
              <span>{latestDraftError}</span>
              <button type="button" onClick={() => setLatestDraftReloadKey(key => key + 1)}>重新加载</button>
            </div>
          )}
        </section>
      )}

      {latestDraftNotice && (
        <div className="gbw-resume-notice" role="status">
          <span>{latestDraftNotice}</span>
          <button type="button" onClick={() => setLatestDraftNotice('')} aria-label="关闭提示">关闭</button>
        </div>
      )}

      <Stepper activeStep={activeStep} />

      {sessionError && <StatusMessage tone="danger">{sessionError}</StatusMessage>}

      <section className={`gbw-context-panel${contextConfirmed ? ' is-confirmed' : ''}`} aria-labelledby="gbw-context-title">
        <div className="gbw-section-heading">
          <div>
            <span>第 1 步</span>
            <h2 ref={contextHeadingRef} id="gbw-context-title" tabIndex={-1}>确认本次门店与团购</h2>
            <p>切换门店后，团购和图片素材会自动使用该门店的数据。</p>
          </div>
          {contextConfirmed && <span className="gbw-complete-badge">已确认</span>}
        </div>

        {!contextConfirmed && (
          <div className="gbw-context-controls">
            <label>
              <span>门店</span>
              <select
                value={activeStoreId || ''}
                disabled={storesLoading || switchingStoreId !== null || !stores.length}
                onChange={event => void switchStore(Number(event.target.value))}
              >
                {!stores.length && <option value="">暂无门店</option>}
                {stores.map(store => <option key={store.id} value={store.id}>{store.name}{store.city ? ` · ${store.city}` : ''}</option>)}
              </select>
              <small>{switchingStoreId ? '正在切换门店并同步资料…' : '只会读取当前门店名下的团购和素材'}</small>
            </label>
            <label>
              <span>主推团购</span>
              <select
                value={selectedOfferId || ''}
                disabled={!activeStoreId || offersLoading || Boolean(offersError) || !offers.length}
                onChange={event => changeOffer(Number(event.target.value))}
              >
                {!offers.length && <option value="">暂无可用团购</option>}
                {offers.map(offer => <option key={offer.id} value={offer.id}>{offer.name}</option>)}
              </select>
              <small>{offersLoading ? '正在读取当前门店的团购…' : '创作时只会使用这一条团购的已确认事实'}</small>
            </label>
          </div>
        )}

        {!contextConfirmed && selectedOffer && (
          <div className="gbw-offer-preview">
            <div>
              <span>即将使用</span>
              <h3>{selectedOffer.name}</h3>
              <p>{offerDescription(selectedOffer)}</p>
            </div>
            {offerPrice(selectedOffer) && <b>{offerPrice(selectedOffer)}</b>}
          </div>
        )}

        {!contextConfirmed && (
          <div className="gbw-context-actions">
            <button className="gbw-link-button" type="button" onClick={() => { setOrganizerOpen(open => !open); setRecognitionError('') }}>
              {organizerOpen ? '收起资料整理' : '没有合适资料？直接告诉 AI'}
            </button>
            <button
              className="gbw-primary-button"
              type="button"
              disabled={!activeStoreId || !selectedOffer || storesLoading || offersLoading || switchingStoreId !== null}
              onClick={() => setContextConfirmed(true)}
            >
              确认本次门店与团购
            </button>
          </div>
        )}

        {!contextConfirmed && organizerOpen && (
          <section className="gbw-organizer" aria-labelledby="gbw-organizer-title">
            <header>
              <span aria-hidden="true">AI</span>
              <div>
                <h3 id="gbw-organizer-title">把你知道的直接告诉我</h3>
                <p>我先整理成门店卡和团购卡；你确认前不会新增任何资料。</p>
              </div>
            </header>
            <div className="gbw-organizer__inputs">
              <label>
                <span>门店信息</span>
                <textarea
                  value={storeInput}
                  maxLength={1000}
                  onChange={event => { setStoreInput(event.target.value); setRecognition(null); setRecognitionError('') }}
                  placeholder={currentStore ? `留空则使用当前门店“${currentStore.name}”；也可以输入一家新门店，例如：杭州舒心推拿馆，在西湖区。` : '例如：杭州舒心推拿馆，在西湖区，主营肩颈推拿。'}
                />
              </label>
              <label>
                <span>团购信息</span>
                <textarea
                  value={offerInput}
                  maxLength={2000}
                  onChange={event => { setOfferInput(event.target.value); setRecognition(null); setRecognitionError('') }}
                  placeholder="例如：60 分钟肩颈推拿，团购价 99 元，需要提前一天预约。"
                />
              </label>
            </div>
            <div className="gbw-organizer__actions">
              <button className="gbw-text-button" type="button" onClick={() => navigate(storeSettingsUrl)}>去完整门店设置</button>
              <button className="gbw-secondary-button" type="button" disabled={organizing || !offerInput.trim() || (!storeInput.trim() && !activeStoreId)} onClick={() => void organizeContext()}>
                {organizing ? '正在整理…' : recognition ? '重新整理' : '让 AI 整理成资料卡'}
              </button>
            </div>
            {recognitionError && <StatusMessage tone="danger">{recognitionError}</StatusMessage>}
            {recognition && (
              <div className="gbw-organizer__review">
                <div className="gbw-organizer__cards">
                  <article>
                    <small>{recognition.store.resolution === 'existing' ? '已有门店' : '确认后将新建'}</small>
                    <b>{recognitionLabel(recognition.store, 'name') || '门店名称待补充'}</b>
                    <RecognitionFacts
                      selection={recognition.store}
                      fields={[
                        ['city', '城市'],
                        ['industry', '行业'],
                        ['main_project', '主营项目'],
                        ['address', '地址'],
                        ['description', '原始门店信息'],
                      ]}
                    />
                  </article>
                  <article>
                    <small>{recognition.offer.resolution === 'existing' ? '已有团购' : '确认后将新建'}</small>
                    <b>{recognitionLabel(recognition.offer, 'name') || '团购名称待补充'}</b>
                    <RecognitionFacts
                      selection={recognition.offer}
                      fields={[
                        ['original_price', '原价'],
                        ['deal_price', '团购价'],
                        ['service_duration', '服务时长'],
                        ['service_items', '服务项目'],
                        ['benefits', '包含权益'],
                        ['target_customers', '适合人群'],
                        ['selling_points', '卖点'],
                        ['usage_limits', '使用限制'],
                        ['validity_text', '有效期'],
                        ['default_cta', '行动引导'],
                        ['source_text', '团购原文'],
                      ]}
                    />
                  </article>
                </div>
                {Boolean(recognition.warnings?.length) && (
                  <div className="gbw-organizer__warning">
                    <b>请先检查疑似重复资料</b>
                    <ul>
                      {recognition.warnings?.map((warning, index) => (
                        <li key={`${warning.code || 'warning'}-${index}`}>{warning.message || '发现名称相近的已有资料'}</li>
                      ))}
                    </ul>
                    <label className="gbw-organizer__duplicate">
                      <input type="checkbox" checked={duplicateAcknowledged} onChange={event => setDuplicateAcknowledged(event.target.checked)} />
                      <span>我已检查，仍要按上面的结果确认。</span>
                    </label>
                  </div>
                )}
                {recognition.organization_warning && (
                  <StatusMessage tone="warning">{recognition.organization_warning}</StatusMessage>
                )}
                <p className="gbw-organizer__source">
                  {recognition.organization_source === 'injected_organizer'
                    ? '已由 AI 按原文整理；无法从原文核对的字段不会写入资料卡。'
                    : '已按原文安全识别；未知信息保持空白，不会自动猜测。'}
                </p>
                <button
                  className="gbw-primary-button"
                  type="button"
                  disabled={confirmingRecognition || Boolean(recognition.warnings?.length && !duplicateAcknowledged)}
                  onClick={() => void confirmRecognizedContext()}
                >
                  {confirmingRecognition
                    ? '正在确认并保存…'
                    : recognition.store.resolution === 'proposal' || recognition.offer.resolution === 'proposal'
                      ? '确认并保存门店与团购'
                      : '确认使用这家门店与团购'}
                </button>
              </div>
            )}
          </section>
        )}

        {storesError && (
          <StatusMessage tone="danger">
            <span>{storesError}</span>
            <button type="button" onClick={() => setStoresReloadKey(current => current + 1)}>重新读取门店</button>
          </StatusMessage>
        )}
        {offersError && (
          <StatusMessage tone="danger">
            <span>{offersError}</span>
            <button type="button" onClick={() => setResourcesReloadKey(current => current + 1)}>重新读取团购</button>
          </StatusMessage>
        )}
        {!offersLoading && activeStoreId && !offersError && !offers.length && !contextConfirmed && (
          <StatusMessage tone="warning">当前门店还没有可用团购。请先整理并确认一条团购项目。</StatusMessage>
        )}
      </section>

      {contextConfirmed && currentStore && selectedOffer && (
        <div className="gbw-workspace-grid">
          <section className="gbw-workspace-main">
            <section className="gbw-ai-panel" aria-labelledby="gbw-ai-title">
              <div className="gbw-section-heading">
                <div>
                  <span>第 2 步</span>
                  <h2 id="gbw-ai-title">这条团购视频，你想怎么做？</h2>
                  <p>只需要说重点。进入后，左边一直能看到脚本，右边可以继续和 AI 聊。</p>
                </div>
              </div>
              <label className="gbw-brief-field">
                <span>你的要求（选填）</span>
                <textarea
                  value={brief}
                  maxLength={500}
                  onChange={event => { setBrief(event.target.value); setLaunchError('') }}
                  placeholder="例如：面向附近上班族，做一条 30 秒肩颈放松团购视频。开头直接一点，语气真诚，不夸大效果。"
                />
                <small>{brief.length}/500 字 · 后面还能继续聊、继续改</small>
              </label>
              <div className="gbw-prompt-examples" aria-label="需求示例">
                {requestExamples.map(example => (
                  <button key={example} type="button" onClick={() => setBrief(example)}>{example}</button>
                ))}
              </div>
            </section>
          </section>

          <aside className="gbw-review" aria-labelledby="gbw-review-title">
            <span className="gbw-review__label">已经绑定</span>
            <h2 id="gbw-review-title">AI 会带着这些资料开始</h2>
            <dl>
              <div><dt>门店</dt><dd>{currentStore.name}</dd></div>
              <div><dt>团购</dt><dd>{selectedOffer.name}</dd></div>
              <div><dt>下一步</dt><dd>画面与口播共创</dd></div>
            </dl>
            <div className="gbw-review__requirement">
              <b>{brief.trim() ? '按你的要求先写一版' : '没想法也没关系'}</b>
              <p>{brief.trim() || 'AI 会根据门店和团购先写一版，你可以直接使用，也可以继续聊着改。'}</p>
            </div>
            {launchError && <StatusMessage tone="danger">{launchError}</StatusMessage>}
            <div className="gbw-review__actions">
              <button
                className="gbw-secondary-button"
                type="button"
                disabled={!canLaunch || launching}
                onClick={() => void beginCreation(true)}
              >
                {launching ? '正在准备…' : '我没想法，AI 先做一版'}
              </button>
              <button
                className="gbw-primary-button gbw-launch-button"
                type="button"
                disabled={!canLaunch || launching || !brief.trim()}
                onClick={() => void beginCreation(false)}
              >
                {launching ? '正在进入共创…' : '开始做脚本'}
              </button>
            </div>
            <p className="gbw-review__footnote">
              现在只会生成一份脚本，不会生成视频，也不会产生视频费用。
            </p>
          </aside>
        </div>
      )}
    </div>
  )
}
