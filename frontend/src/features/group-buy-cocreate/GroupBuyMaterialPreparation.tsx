import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { VoiceAssetPicker, type VoiceAsset } from '../group-buy'
import type { Asset, AssetsResponse } from '../resources/types'
import { arrangeCoCreateMaterials, quoteCoCreateProduction } from './api'
import type {
  CoCreateExecutionPlan,
  CoCreateMaterialAssetKind,
  CoCreateMaterialArrangement,
  CoCreateMaterialArrangementSegment,
  CoCreateMaterialRequirement,
  CoCreateMaterialSelection,
  CoCreateSegmentSceneSelection,
  CoCreateProductionPreparation,
  CoCreateProductionQuote,
  CoCreateSessionId,
} from './types'
import { MaterialArrangementTimeline } from './MaterialArrangementTimeline'

interface MaterialSlot {
  key: string
  index: number
  requirement: CoCreateMaterialRequirement
}

type SceneSelectionValue = number | 'none' | null

const kindLabels: Record<CoCreateMaterialAssetKind, string> = {
  person: '参考人物',
  scene: '门店场景',
  product: '产品 / 仪器',
}

function requestId(prefix: string) {
  const suffix = typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `group-buy-${prefix}-${suffix}`.slice(0, 96)
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function slotsFor(requirements: CoCreateMaterialRequirement[]) {
  return requirements.flatMap(requirement => (
    Array.from({ length: Math.max(1, requirement.count) }, (_, index) => ({
      key: `${requirement.requirement_id}:${index}`,
      index,
      requirement,
    }))
  ))
}

function initialSelections(
  slots: MaterialSlot[],
  selection?: CoCreateMaterialSelection | null,
) {
  const idsByRequirement = new Map<string, number[]>()
  selection?.bindings.forEach(binding => {
    const ids = idsByRequirement.get(binding.requirement_id) || []
    ids.push(binding.asset_id)
    idsByRequirement.set(binding.requirement_id, ids)
  })
  let personFallbackUsed = false
  return Object.fromEntries(slots.map(slot => {
    const ids = idsByRequirement.get(slot.requirement.requirement_id) || []
    let assetId = ids[slot.index] || null
    if (
      !assetId
      && !personFallbackUsed
      && selection?.person_asset_id
      && slot.requirement.allowed_asset_kinds.includes('person')
    ) {
      assetId = selection.person_asset_id
      personFallbackUsed = true
    }
    return [slot.key, assetId]
  })) as Record<string, number | null>
}

function assetReady(asset: Asset) {
  if (asset.status && asset.status !== 'normal') return false
  if (asset.delivery?.ready === false) return false
  if (asset.kind === 'person') return asset.presenter_usable === true
  return true
}

function unavailableReason(asset: Asset) {
  if (asset.kind === 'person') {
    return asset.presenter_unavailable_reason || '人物还未完成授权认证'
  }
  return asset.delivery?.message || '这张素材暂时不可用于生成'
}

function sceneAssetName(asset: Asset, sceneAssets: Asset[]) {
  const name = asset.name?.trim()
  const stableOrder = [...sceneAssets].sort((left, right) => left.id - right.id)
  const position = stableOrder.findIndex(item => item.id === asset.id)
  const fallback = `场景图 ${position >= 0 ? position + 1 : asset.id}`
  if (!name || /^(?:未命名(?:场景|图片|素材)?|场景图)$/.test(name)) return fallback
  const duplicateName = sceneAssets.some(item => (
    item.id !== asset.id && item.name?.trim() === name
  ))
  return duplicateName ? `${name} · ${fallback}` : name
}

function kindsText(kinds: CoCreateMaterialAssetKind[]) {
  return kinds.map(kind => kindLabels[kind]).join('或')
}

function formatCost(value: number) {
  return Math.max(0, value).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

function selectionFrom(
  slots: MaterialSlot[],
  selections: Record<string, number | null>,
  personAssetId: number | null,
  voiceAssetId: number | null,
  sceneSelections: Record<number, SceneSelectionValue>,
  requiredSceneSegmentIndexes: number[],
): CoCreateMaterialSelection {
  const bindings = slots.flatMap(slot => {
    const assetId = selections[slot.key]
    return assetId
      ? [{ requirement_id: slot.requirement.requirement_id, asset_id: assetId }]
      : []
  })
  return {
    person_asset_id: personAssetId,
    voice_asset_id: voiceAssetId,
    bindings,
    ...(requiredSceneSegmentIndexes.length
      ? {
          segment_scene_assignments: requiredSceneSegmentIndexes.flatMap<CoCreateSegmentSceneSelection>(segmentIndex => {
            const selection = sceneSelections[segmentIndex]
            if (selection === 'none') {
              return [{
                segment_index: segmentIndex,
                use_scene_reference: false,
                scene_asset_id: null,
              }]
            }
            return typeof selection === 'number' && selection > 0
              ? [{
                  segment_index: segmentIndex,
                  use_scene_reference: true,
                  scene_asset_id: selection,
                }]
              : []
          }).sort((left, right) => left.segment_index - right.segment_index),
        }
      : {}),
  }
}

function quoteSelectionKey(selection: CoCreateMaterialSelection) {
  const segmentSceneAssetIds = new Set(
    (selection.segment_scene_assignments || []).flatMap(item => (
      item.use_scene_reference && item.scene_asset_id ? [item.scene_asset_id] : []
    )),
  )
  return JSON.stringify({
    person: selection.person_asset_id,
    voice: selection.voice_asset_id,
    segmentScenes: [...(selection.segment_scene_assignments || [])]
      .sort((left, right) => (
        left.segment_index - right.segment_index
        || Number(left.use_scene_reference) - Number(right.use_scene_reference)
        || (left.scene_asset_id || 0) - (right.scene_asset_id || 0)
      ))
      .map(item => ({
        segment_index: item.segment_index,
        use_scene_reference: item.use_scene_reference,
        scene_asset_id: item.scene_asset_id,
      })),
    bindings: [...selection.bindings]
      // The server adds the selected person to its requirement bindings. The
      // client keeps that same choice in person_asset_id so it can render the
      // person picker separately; both forms describe the same selection.
      .filter(binding => (
        (!selection.person_asset_id || binding.asset_id !== selection.person_asset_id)
        && !segmentSceneAssetIds.has(binding.asset_id)
      ))
      .sort((left, right) => (
        left.requirement_id.localeCompare(right.requirement_id)
        || left.asset_id - right.asset_id
      )),
  })
}

function materialDraftStorageKey(
  sessionId: CoCreateSessionId,
  preparation: CoCreateProductionPreparation,
) {
  return [
    'group-buy-material-draft',
    sessionId,
    preparation.plan_id,
    preparation.version,
    preparation.plan_hash,
  ].join(':')
}

function readMaterialDraft(key: string): CoCreateMaterialSelection | null {
  if (typeof window === 'undefined') return null
  try {
    const value = JSON.parse(window.sessionStorage.getItem(key) || 'null')
    if (!value || typeof value !== 'object' || !Array.isArray(value.bindings)) return null
    return {
      person_asset_id: Number(value.person_asset_id) > 0 ? Number(value.person_asset_id) : null,
      voice_asset_id: Number(value.voice_asset_id) > 0 ? Number(value.voice_asset_id) : null,
      segment_scene_assignments: Array.isArray(value.segment_scene_assignments)
        ? value.segment_scene_assignments.flatMap((assignment: unknown) => {
            if (!assignment || typeof assignment !== 'object') return []
            const source = assignment as Record<string, unknown>
            const segmentIndex = Number(source.segment_index)
            const sceneAssetId = Number(source.scene_asset_id)
            const useSceneReference = source.use_scene_reference !== false
            if (!Number.isInteger(segmentIndex) || segmentIndex <= 0) return []
            if (!useSceneReference) {
              return [{
                segment_index: segmentIndex,
                use_scene_reference: false,
                scene_asset_id: null,
              }]
            }
            return Number.isInteger(sceneAssetId) && sceneAssetId > 0
              ? [{
                  segment_index: segmentIndex,
                  use_scene_reference: true,
                  scene_asset_id: sceneAssetId,
                }]
              : []
          })
        : [],
      bindings: value.bindings.flatMap((binding: unknown) => {
        if (!binding || typeof binding !== 'object') return []
        const source = binding as Record<string, unknown>
        const requirementId = String(source.requirement_id || '').trim()
        const assetId = Number(source.asset_id)
        return requirementId && Number.isInteger(assetId) && assetId > 0
          ? [{ requirement_id: requirementId, asset_id: assetId }]
          : []
      }),
    }
  } catch {
    return null
  }
}

function initialSceneSelections(
  arrangement: CoCreateMaterialArrangement | null | undefined,
  selection?: CoCreateMaterialSelection | null,
) {
  const saved = new Map<number, SceneSelectionValue>(
    (selection?.segment_scene_assignments || []).map(item => (
      [
        item.segment_index,
        item.use_scene_reference === false ? 'none' : item.scene_asset_id,
      ]
    )),
  )
  return Object.fromEntries((arrangement?.segments || []).map(segment => [
    segment.segment_index,
    saved.has(segment.segment_index)
      ? saved.get(segment.segment_index) ?? null
      : segment.scene_assignment.selected_asset_id
        || segment.scene_assignment.recommended_asset_id
        || null,
  ])) as Record<number, SceneSelectionValue>
}

function advisorySceneMismatch(
  segment: CoCreateMaterialArrangementSegment,
  asset: Asset | null,
) {
  if (!asset) return ''
  const allowedRoles = segment.scene_assignment.allowed_scene_roles
  if (!allowedRoles.length || !asset.scene_role || allowedRoles.includes(asset.scene_role)) return ''
  return '这张图的场景标签与本段画面不完全一致，你仍然可以使用；请确认画面内容符合脚本。'
}

function candidateHardDisabled(
  preparation: CoCreateProductionPreparation,
  assetId: number,
) {
  return preparation.material_requirements
    .flatMap(requirement => requirement.candidates || [])
    .filter(candidate => candidate.asset_id === assetId)
    .some(candidate => candidate.disabled && candidate.error_code !== 'scene_role_mismatch')
}

function writeMaterialDraft(key: string, selection: CoCreateMaterialSelection) {
  if (typeof window === 'undefined') return
  try {
    window.sessionStorage.setItem(key, JSON.stringify(selection))
  } catch {
    // Storage can be unavailable in private browsing. The page remains fully
    // usable; only cross-navigation restoration is skipped in that case.
  }
}

function persistedArrangeRequestId(key: string, renew = false) {
  const storageKey = `${key}:arrange-request`
  if (typeof window === 'undefined') return requestId('arrange')
  try {
    const existing = renew ? '' : window.sessionStorage.getItem(storageKey) || ''
    if (existing) return existing
    const created = requestId('arrange')
    window.sessionStorage.setItem(storageKey, created)
    return created
  } catch {
    return requestId('arrange')
  }
}

export function GroupBuyMaterialPreparation({
  sessionId,
  storeId,
  preparation,
  executionPlan,
  billingName = '光影点',
  confirming,
  reopening,
  onConfirm,
  onReopen,
}: {
  sessionId: CoCreateSessionId
  storeId: number
  preparation: CoCreateProductionPreparation
  executionPlan: CoCreateExecutionPlan
  billingName?: string
  confirming: boolean
  reopening: boolean
  onConfirm: (quote: CoCreateProductionQuote) => Promise<boolean>
  onReopen: () => Promise<void>
}) {
  const [arrangement, setArrangement] = useState(
    preparation.material_arrangement || null,
  )
  const [arranging, setArranging] = useState(false)
  const [arrangeError, setArrangeError] = useState('')
  const autoArrangeStarted = useRef(false)
  const autoOpenedScenePicker = useRef(false)
  const userChangedMaterials = useRef(false)
  const bindingRequirements = useMemo(
    () => preparation.material_requirements.filter(requirement => (
      !requirement.allowed_asset_kinds.includes('person')
      && (!arrangement || !requirement.allowed_asset_kinds.includes('scene'))
    )),
    [arrangement, preparation.material_requirements],
  )
  const slots = useMemo(
    () => slotsFor(bindingRequirements),
    [bindingRequirements],
  )
  const personRequirement = preparation.material_requirements.find(requirement => (
    requirement.allowed_asset_kinds.includes('person')
  ))
  const serverSelection = preparation.quote?.material_selection
    || preparation.material_selection
    || null
  const draftStorageKey = materialDraftStorageKey(sessionId, preparation)
  const restoredSelection = serverSelection || readMaterialDraft(draftStorageKey)
  const [assets, setAssets] = useState<Asset[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [selections, setSelections] = useState<Record<string, number | null>>(
    () => initialSelections(slots, restoredSelection),
  )
  const [selectedVoiceId, setSelectedVoiceId] = useState<number | null>(
    restoredSelection?.voice_asset_id
      || arrangement?.voice.selected_asset_id
      || arrangement?.voice.recommended_asset_id
      || null,
  )
  const [selectedPersonId, setSelectedPersonId] = useState<number | null>(
    personRequirement
      ? restoredSelection?.person_asset_id
        || arrangement?.person.selected_asset_id
        || arrangement?.person.recommended_asset_id
        || null
      : null,
  )
  const [sceneSelections, setSceneSelections] = useState<Record<number, SceneSelectionValue>>(
    () => initialSceneSelections(arrangement, restoredSelection),
  )
  const [acceptedSceneWarnings, setAcceptedSceneWarnings] = useState<number[]>(() => (
    preparation.quote
      ? (arrangement?.segments || []).filter(segment => (
          segment.scene_assignment.required
          && (segment.warnings?.length || 0) + (segment.scene_assignment.warnings?.length || 0) > 0
        )).map(segment => segment.segment_index)
      : []
  ))
  const [openScenePicker, setOpenScenePicker] = useState<number | null>(null)
  const [failedImageUrls, setFailedImageUrls] = useState<string[]>([])
  const [quote, setQuote] = useState<CoCreateProductionQuote | null>(
    preparation.quote || null,
  )
  const [quoting, setQuoting] = useState(false)
  const [quoteError, setQuoteError] = useState('')

  async function loadAssets() {
    setLoading(true)
    setLoadError('')
    try {
      const response = await api<AssetsResponse>(
        `/api/assets?store_id=${encodeURIComponent(storeId)}`,
        { cache: 'no-store' },
      )
      setAssets(Array.isArray(response.items) ? response.items : [])
    } catch (reason) {
      setLoadError(errorMessage(reason, '当前门店的素材暂时没有读取成功。'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadAssets()
    // The component is keyed by plan CAS in the parent. A store switch creates
    // a new session, so this request only needs to follow the bound store.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storeId])

  useEffect(() => {
    if (
      autoArrangeStarted.current
      || !arrangement
      || arrangement.planner_source === 'ai'
      || preparation.quote
    ) return
    autoArrangeStarted.current = true
    void requestIntelligentArrangement(false)
    // The component is keyed by plan CAS. This deliberately starts one
    // idempotent arrange request for that exact plan and never polls on GET.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [arrangement?.planner_source, preparation.quote])

  const requiredSlots = slots.filter(slot => slot.requirement.required)
  const personRequired = arrangement?.person.required ?? personRequirement?.required === true
  const voiceRequired = arrangement?.voice.required ?? preparation.voice_required === true
  const selectedPerson = assets.find(asset => asset.id === selectedPersonId) || null
  const selectedPersonCandidate = personRequirement?.candidates?.find(item => (
    item.asset_id === selectedPersonId
  ))
  const personReady = Boolean(
    personRequirement
    && selectedPerson
    && selectedPerson.kind === 'person'
    && assetReady(selectedPerson)
    && selectedPersonCandidate?.disabled !== true
  )
  const personCompatible = !selectedPersonId || personReady
  const selectedVoiceCandidate = preparation.voice_candidates?.find(item => (
    item.asset_id === selectedVoiceId
  ))
  const voiceCompatible = !selectedVoiceId || selectedVoiceCandidate?.disabled !== true
  const voiceReady = Boolean(selectedVoiceId && voiceCompatible)
  const selectedVoiceName = selectedVoiceCandidate?.name
    || (selectedVoiceId ? `声音素材 #${selectedVoiceId}` : '')
  const selectedPersonName = selectedPerson?.name || ''
  const selectedSlotsReady = slots.every(slot => {
    const assetId = selections[slot.key]
    if (!assetId) return true
    const asset = assets.find(item => item.id === assetId)
    const candidate = slot.requirement.candidates?.find(item => item.asset_id === assetId)
    return Boolean(
      asset
      && assetReady(asset)
      && candidate?.disabled !== true
      && slot.requirement.allowed_asset_kinds.includes(asset.kind),
    )
  })
  const selectedRequiredCount = requiredSlots.filter(slot => {
    const assetId = selections[slot.key]
    const asset = assets.find(item => item.id === assetId)
    const candidate = slot.requirement.candidates?.find(item => item.asset_id === assetId)
    return Boolean(
      asset
      && assetReady(asset)
      && candidate?.disabled !== true
      && slot.requirement.allowed_asset_kinds.includes(asset.kind),
    )
  }).length
  const selectedIds = Object.values(selections).filter(
    (assetId): assetId is number => Boolean(assetId),
  )
  const duplicateSelection = new Set(selectedIds).size !== selectedIds.length
  const arrangementSegments = arrangement?.segments || []
  const requiredSceneSegments = arrangementSegments.filter(segment => (
    segment.scene_assignment.required
  ))
  const selectedSceneCount = requiredSceneSegments.filter(segment => {
    const selection = sceneSelections[segment.segment_index]
    if (selection === 'none') return true
    const assetId = selection
    const asset = assets.find(item => item.id === assetId) || null
    return Boolean(
      assetId
      && asset
      && asset.kind === 'scene'
      && assetReady(asset)
      && !candidateHardDisabled(preparation, assetId),
    )
  }).length
  const sceneSelectionsReady = arrangement
    ? selectedSceneCount === requiredSceneSegments.length
    : true
  const sceneWarningsReady = arrangementSegments.every(segment => (
    !segment.scene_assignment.required
    || !(segment.warnings?.length || segment.scene_assignment.warnings?.length)
    || acceptedSceneWarnings.includes(segment.segment_index)
  ))
  const preparationBlocked = preparation.disabled === true || preparation.status === 'blocked'
  const ready = !preparationBlocked
    && !loading
    && !loadError
    && !duplicateSelection
    && personCompatible
    && voiceCompatible
    && selectedSlotsReady
    && sceneSelectionsReady
    && sceneWarningsReady
    && (!personRequired || personReady)
    && (!voiceRequired || voiceReady)
    && selectedRequiredCount === requiredSlots.length
  const materialSelection = selectionFrom(
    slots,
    selections,
    personRequirement && personReady ? selectedPersonId : null,
    voiceCompatible ? selectedVoiceId : null,
    arrangement ? sceneSelections : {},
    requiredSceneSegments.map(segment => segment.segment_index),
  )

  useEffect(() => {
    writeMaterialDraft(draftStorageKey, materialSelection)
  }, [draftStorageKey, materialSelection])

  useEffect(() => {
    if (autoOpenedScenePicker.current || loading || !arrangement) return
    autoOpenedScenePicker.current = true
    const firstMissingScene = arrangement.segments.find(segment => {
      if (!segment.scene_assignment.required) return false
      const assetId = sceneSelections[segment.segment_index]
      if (assetId === 'none') return false
      const asset = assets.find(item => item.id === assetId)
      return !asset
        || asset.kind !== 'scene'
        || !assetReady(asset)
        || candidateHardDisabled(preparation, asset.id)
    })
    if (firstMissingScene) setOpenScenePicker(firstMissingScene.segment_index)
  }, [arrangement, assets, loading, preparation, sceneSelections])

  const quoteStillMatches = Boolean(
    quote
    && (!quote.arrangement_hash || quote.arrangement_hash === arrangement?.arrangement_hash)
    && quoteSelectionKey(quote.material_selection) === quoteSelectionKey(materialSelection),
  )

  function invalidateQuote() {
    setQuote(null)
    setQuoteError('')
  }

  function choose(slot: MaterialSlot, assetId: number) {
    userChangedMaterials.current = true
    setSelections(current => ({
      ...current,
      [slot.key]: current[slot.key] === assetId ? null : assetId,
    }))
    invalidateQuote()
  }

  function chooseVoice(asset: VoiceAsset | null) {
    userChangedMaterials.current = true
    setSelectedVoiceId(asset?.id || null)
    invalidateQuote()
  }

  function choosePerson(assetId: number) {
    userChangedMaterials.current = true
    setSelectedPersonId(current => current === assetId ? null : assetId)
    invalidateQuote()
  }

  function chooseScene(segmentIndex: number, selection: SceneSelectionValue) {
    userChangedMaterials.current = true
    setSceneSelections(current => ({ ...current, [segmentIndex]: selection }))
    setAcceptedSceneWarnings(current => current.filter(item => item !== segmentIndex))
    invalidateQuote()
  }

  function markImageFailed(url: string) {
    if (!url) return
    setFailedImageUrls(current => current.includes(url) ? current : [...current, url])
  }

  function chooseSceneFromPicker(segmentIndex: number, selection: Exclude<SceneSelectionValue, null>) {
    chooseScene(segmentIndex, selection)
    setOpenScenePicker(null)
    if (typeof window !== 'undefined') {
      window.requestAnimationFrame(() => {
        document.getElementById(`gcc-segment-scene-picker-toggle-${segmentIndex}`)?.focus()
      })
    }
  }

  async function requestIntelligentArrangement(renewRequestId: boolean) {
    if (arranging) return
    setArranging(true)
    setArrangeError('')
    try {
      const nextPreparation = await arrangeCoCreateMaterials(sessionId, {
        request_id: persistedArrangeRequestId(draftStorageKey, renewRequestId),
        plan_id: preparation.plan_id,
        expected_version: preparation.version,
        expected_plan_hash: preparation.plan_hash,
      })
      const nextArrangement = nextPreparation.material_arrangement
      if (!nextArrangement) {
        throw new Error('智能场景推荐没有返回完整结果，已保留系统推荐。')
      }
      setArrangement(nextArrangement)
      setAcceptedSceneWarnings([])
      setQuote(null)
      setQuoteError('')
      if (!userChangedMaterials.current) {
        setSelectedPersonId(
          personRequirement
            ? restoredSelection?.person_asset_id
              || nextArrangement.person.selected_asset_id
              || nextArrangement.person.recommended_asset_id
              || null
            : null,
        )
        setSelectedVoiceId(
          restoredSelection?.voice_asset_id
            || nextArrangement.voice.selected_asset_id
            || nextArrangement.voice.recommended_asset_id
            || null,
        )
        setSceneSelections(initialSceneSelections(nextArrangement, restoredSelection))
      }
      if (nextArrangement.planner_source !== 'ai') {
        setArrangeError(
          nextArrangement.planner_warning
            || '智能场景推荐暂未完成，当前继续使用系统按分镜和素材标签给出的推荐。',
        )
      }
    } catch (reason) {
      setArrangeError(errorMessage(
        reason,
        '智能场景推荐暂未完成，当前继续使用系统按分镜和素材标签给出的推荐。',
      ))
    } finally {
      setArranging(false)
    }
  }

  function openSegment(segmentIndex: number) {
    const element = document.getElementById(`gcc-material-segment-${segmentIndex}`)
    if (!element) return
    const reducedMotion = typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    element.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'center' })
    element.focus({ preventScroll: true })
  }

  async function requestQuote() {
    if (!ready || arranging || quoting || confirming || reopening) return
    setQuoting(true)
    setQuoteError('')
    try {
      const nextQuote = await quoteCoCreateProduction(sessionId, {
        request_id: requestId('quote'),
        plan_id: preparation.plan_id,
        expected_version: preparation.version,
        expected_plan_hash: preparation.plan_hash,
        expected_arrangement_hash: arrangement?.arrangement_hash || undefined,
        material_selection: materialSelection,
      })
      setQuote(nextQuote)
      const canonical = nextQuote.material_selection
      setSelections(initialSelections(slots, canonical))
      setSelectedPersonId(canonical.person_asset_id)
      setSelectedVoiceId(canonical.voice_asset_id)
      if (arrangement) setSceneSelections(initialSceneSelections(arrangement, canonical))
    } catch (reason) {
      setQuoteError(errorMessage(reason, '素材检查没有完成，请按提示调整后重试。'))
    } finally {
      setQuoting(false)
    }
  }

  async function confirmQuote() {
    if (!quote || !quoteStillMatches || busy) return
    const confirmed = await onConfirm(quote)
    if (confirmed) {
      try {
        window.sessionStorage.removeItem(draftStorageKey)
      } catch {
        // See writeMaterialDraft: storage is an optional convenience only.
      }
    } else {
      setQuote(null)
      setQuoteError('这次报价需要重新确认。素材选择已保留，请再次检查费用。')
    }
  }

  const busy = quoting || confirming || reopening

  return (
    <section className="gcc-materials" aria-labelledby="gcc-materials-title">
      <header className="gcc-materials__head">
        <div>
          <small>最后一步 · 选参考素材</small>
          <h2 id="gcc-materials-title">检查 AI 为这条视频选的素材</h2>
          <p>AI 已先替你选好。没有特别要求就保持推荐；想换人物、声音或某段场景，直接在下面选择。</p>
        </div>
        <button
          type="button"
          className="gcc-button gcc-button--secondary"
          disabled={busy}
          onClick={() => void onReopen()}
        >
          {reopening ? '正在返回…' : '返回修改脚本'}
        </button>
      </header>

      <ol className="gcc-materials__steps" aria-label="选择参考素材的三个步骤">
        <li><b>1</b><span>全片人物和声音各选一次</span></li>
        <li><b>2</b><span>每个视频片段选一张场景图，或选择不使用</span></li>
        <li><b>3</b><span>查看费用后开始生成</span></li>
      </ol>

      <div className="gcc-materials__plan" aria-label="制作安排">
        <div><small>视频时长</small><b>{executionPlan.total_duration_seconds} 秒</b></div>
        <div><small>共分</small><b>{executionPlan.segment_count} 段</b></div>
        <div><small>最后</small><b>{executionPlan.segment_count > 1 ? '自动合成一条视频' : '直接生成一条视频'}</b></div>
      </div>

      <p className="gcc-materials__reopen-note">
        如果画面或口播还要改，可以返回脚本继续和 AI 聊；回来后需要重新查看费用。
      </p>

      {arrangement && arrangementSegments.length > 0 && (
        <section className="gcc-arrangement" aria-labelledby="gcc-arrangement-title">
          <header className="gcc-arrangement__head">
            <div>
              <small>
                {arrangement.planner_source === 'ai'
                  ? 'AI 已预选'
                  : '系统已预选'}
              </small>
              <h3 id="gcc-arrangement-title">素材会用在这些位置</h3>
              <p>
                左右滑动查看完整安排；点时间轴里的场景，可跳到下面更换。AI 根据脚本内容和素材标签推荐，没有判断图片里的具体细节。
              </p>
            </div>
            <span>共 {arrangementSegments.length} 段，最后自动合成</span>
          </header>
          {arranging && (
            <div className="gcc-arrangement__status is-loading" role="status">
              <i aria-hidden="true" />
              <div>
                <b>AI 正在逐段选择场景</b>
                <p>这一步只更新推荐，不会生成视频或扣费。</p>
              </div>
            </div>
          )}
          {!arranging && arrangeError && (
            <div className="gcc-arrangement__status is-warning" role="status">
              <span aria-hidden="true">!</span>
              <div>
                <b>AI 推荐没有更新</b>
                <p>已保留原来的选择。你可以手动更换，或再试一次。</p>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => void requestIntelligentArrangement(true)}
              >
                重试场景推荐
              </button>
            </div>
          )}
          {!arranging && !arrangeError && arrangement.planner_source === 'ai' && (
            <div className="gcc-arrangement__status is-success" role="status">
              <span aria-hidden="true">✓</span>
              <div>
                <b>{userChangedMaterials.current ? 'AI 推荐已更新' : 'AI 已预选逐段场景'}</b>
                <p>
                  {userChangedMaterials.current
                    ? '你的手动选择已保留；需要时仍可查看新的 AI 推荐。'
                    : '没有特别要求，保持现在的选择即可。'}
                </p>
              </div>
            </div>
          )}
          <MaterialArrangementTimeline
            totalDuration={executionPlan.total_duration_seconds}
            segments={arrangementSegments}
            executionSegments={executionPlan.segments}
            assets={assets}
            sceneSelections={sceneSelections}
            personName={selectedPersonName || (!personRequired ? '不绑定参考人物' : '')}
            voiceName={selectedVoiceName || (!voiceRequired ? '使用 AI 声音' : '')}
            onOpenSegment={openSegment}
          />
          <p className="gcc-arrangement__hint">时间轴只用来查看素材会出现在哪里；真正的更换操作都在下面。</p>
        </section>
      )}

      {preparationBlocked && (
        <div className="gcc-alert gcc-alert--error gcc-materials__error" role="alert">
          <span>{preparation.error || '这版制作安排暂时无法继续，请返回修改脚本后重新整理。'}</span>
        </div>
      )}

      <header className="gcc-materials__step-head">
        <small>第 1 步</small>
        <h3>确认全片人物和声音</h3>
        <p>人物和声音都只选一次，整条视频统一使用。</p>
      </header>

      <section className="gcc-materials__person" aria-labelledby="gcc-materials-person-title">
        <header>
          <div>
            <small>{personRequirement ? personRequired ? '需要选择' : '可以不选' : '这版不需要'}</small>
            <h3 id="gcc-materials-person-title">全片人物</h3>
            <p>
              {personRequirement
                ? '只需选择一次。需要人物出镜的片段都会使用同一个形象；平台测试人物和已完成授权的店长人物都可以切换。'
                : '这版画面没有安排人物出镜，所以人物不会影响成片。需要人物时，返回脚本告诉 AI 增加人物出镜画面。'}
            </p>
            {arrangement?.person.reason && (
              <p className="gcc-materials__recommendation">
                {arrangement.person.source === 'ai' ? 'AI 建议：' : '安排依据：'}
                {arrangement.person.reason}
              </p>
            )}
          </div>
          {personRequirement && (
            <Link to={`/assets?kind=person&returnTo=${encodeURIComponent(`/group-buy/ai/${sessionId}`)}`}>
              管理人物素材
            </Link>
          )}
        </header>
        {!personRequirement ? (
          <div className="gcc-materials__person-note">
            <b>无需选择人物</b>
            <span>场景和参考声音仍可按下面的要求自由选择。</span>
          </div>
        ) : loading ? (
          <div className="gcc-materials__person-loading" role="status">正在读取参考人物…</div>
        ) : assets.some(asset => asset.kind === 'person') ? (
          <div className="gcc-materials__options" role="radiogroup" aria-label="参考人物">
            {assets.filter(asset => asset.kind === 'person').map(asset => {
              const selected = selectedPersonId === asset.id
              const candidate = personRequirement?.candidates?.find(item => item.asset_id === asset.id)
              const usable = assetReady(asset) && candidate?.disabled !== true
              return (
                <button
                  key={asset.id}
                  type="button"
                  className={`gcc-materials__option${selected ? ' is-selected' : ''}`}
                  role="radio"
                  aria-checked={selected}
                  disabled={busy || (!selected && !usable)}
                  onClick={() => choosePerson(asset.id)}
                >
                  <span className="gcc-materials__image"><img src={asset.url} alt="" loading="lazy" /></span>
                  <span className="gcc-materials__asset-copy">
                    <b>{asset.name}</b>
                    <small>
                      {selected
                        ? '已选择，可点击取消'
                        : usable
                          ? asset.is_platform_asset ? '平台人物，可使用' : '已授权，可使用'
                          : candidate?.error || unavailableReason(asset)}
                    </small>
                  </span>
                  <i aria-hidden="true">{selected ? '✓' : ''}</i>
                </button>
              )
            })}
          </div>
        ) : (
          <div className="gcc-materials__empty">
            <p>当前还没有可用的参考人物。</p>
            <Link to={`/assets?kind=person&returnTo=${encodeURIComponent(`/group-buy/ai/${sessionId}`)}`}>
              去添加人物素材
            </Link>
          </div>
        )}
      </section>

      <section className="gcc-materials__voice">
        <VoiceAssetPicker
          storeId={storeId}
          value={selectedVoiceId}
          onChange={chooseVoice}
          disabled={busy}
          title={`全片声音（${voiceRequired ? '需要选择' : '可以不选'}）`}
          description="只选一次，所有口播都会参考这段声音的音色和说话感觉；不会改变已经确认的口播文字、视频时长或价格。"
          emptyText="当前门店还没有可复用的参考声音；可以上传一段，或直接使用 AI 声音。"
          assetAvailability={(asset) => {
            const candidate = preparation.voice_candidates?.find(item => item.asset_id === asset.id)
            return {
              disabled: candidate?.disabled === true,
              reason: candidate?.error,
            }
          }}
        />
        {selectedVoiceId && (
          <button
            type="button"
            className="gcc-materials__clear"
            disabled={busy}
            onClick={() => chooseVoice(null)}
          >
            不使用参考声音
          </button>
        )}
      </section>

      {loadError && (
        <div className="gcc-alert gcc-alert--error gcc-materials__error" role="alert">
          <span>{loadError}</span>
          <button type="button" onClick={() => void loadAssets()}>重新读取</button>
        </div>
      )}

      {arrangement && !loading && !loadError && (
        <section className="gcc-segment-materials" aria-labelledby="gcc-segment-materials-title">
          <header className="gcc-segment-materials__head">
            <div>
              <small>第 2 步</small>
              <h3 id="gcc-segment-materials-title">
                {requiredSceneSegments.length
                  ? '确认每段场景'
                  : '这版没有必须选择的场景'}
              </h3>
              <p>
                {requiredSceneSegments.length
                  ? '每段可选一张场景参考图；没有合适图片时，也可以明确选择不使用。同一张图可以重复使用。'
                  : '下面仍会列出每个视频片段，方便你核对画面和口播安排。'}
              </p>
            </div>
            {requiredSceneSegments.length > 0 && (
              <Link to={`/assets?kind=scene&returnTo=${encodeURIComponent(`/group-buy/ai/${sessionId}`)}`}>
                管理场景素材
              </Link>
            )}
          </header>

          <ol className="gcc-segment-materials__list">
            {arrangementSegments.map((segment, segmentPosition) => {
              const executionSegment = executionPlan.segments.find(item => (
                item.index === segment.segment_index
              )) || executionPlan.segments[segmentPosition]
              const sceneSelection = sceneSelections[segment.segment_index] ?? null
              const selectedNoReference = sceneSelection === 'none'
              const selectedId = typeof sceneSelection === 'number' ? sceneSelection : null
              const selectedAsset = assets.find(asset => (
                asset.id === selectedId && asset.kind === 'scene'
              )) || null
              const recommendedId = segment.scene_assignment.recommended_asset_id
              const recommendedAsset = assets.find(asset => asset.id === recommendedId) || null
              const mismatch = advisorySceneMismatch(segment, selectedAsset)
              const segmentWarnings = Array.from(new Set([
                ...(segment.warnings || []),
                ...(segment.scene_assignment.warnings || []),
              ].filter(Boolean)))
              const warningAccepted = acceptedSceneWarnings.includes(segment.segment_index)
              const selectedHardDisabled = Boolean(
                selectedAsset
                && (!assetReady(selectedAsset) || candidateHardDisabled(preparation, selectedAsset.id)),
              )
              const selectedIsRecommended = Boolean(
                selectedId && recommendedId && selectedId === recommendedId,
              )
              const sceneOptions = assets
                .filter(asset => asset.kind === 'scene')
                .sort((left, right) => left.id - right.id)
              const selectableSceneOptions = sceneOptions.filter(asset => (
                assetReady(asset) && !candidateHardDisabled(preparation, asset.id)
              ))
              const selectableSceneValues: Array<Exclude<SceneSelectionValue, null>> = [
                'none',
                ...selectableSceneOptions.map(asset => asset.id),
              ]
              const scenePickerId = `gcc-segment-scene-picker-${segment.segment_index}`
              const scenePickerToggleId = `gcc-segment-scene-picker-toggle-${segment.segment_index}`
              const scenePickerLabelId = `gcc-segment-scene-picker-label-${segment.segment_index}`
              const pickerOpen = openScenePicker === segment.segment_index
              const selectedAssetName = selectedAsset
                ? sceneAssetName(selectedAsset, sceneOptions)
                : ''
              const selectedImageFailed = Boolean(
                selectedAsset && (!selectedAsset.url || failedImageUrls.includes(selectedAsset.url)),
              )
              const radioTabStopValue: Exclude<SceneSelectionValue, null> = selectedNoReference
                ? 'none'
                : sceneOptions.some(asset => asset.id === selectedId)
                  ? selectedId as number
                  : 'none'
              const sceneChoiceId = (value: Exclude<SceneSelectionValue, null>) => (
                `gcc-segment-scene-option-${segment.segment_index}-${value}`
              )
              const handleSceneChoiceKeyDown = (
                currentValue: Exclude<SceneSelectionValue, null>,
                event: KeyboardEvent<HTMLButtonElement>,
              ) => {
                if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
                event.preventDefault()
                const currentIndex = selectableSceneValues.indexOf(currentValue)
                const nextIndex = event.key === 'Home'
                  ? 0
                  : event.key === 'End'
                    ? selectableSceneValues.length - 1
                    : event.key === 'ArrowRight' || event.key === 'ArrowDown'
                      ? (Math.max(currentIndex, -1) + 1) % selectableSceneValues.length
                      : (currentIndex <= 0 ? selectableSceneValues.length : currentIndex) - 1
                const nextValue = selectableSceneValues[nextIndex]
                chooseScene(segment.segment_index, nextValue)
                if (typeof window !== 'undefined') {
                  window.requestAnimationFrame(() => {
                    document.getElementById(sceneChoiceId(nextValue))?.focus()
                  })
                }
              }
              return (
                <li
                  key={segment.segment_index}
                  id={`gcc-material-segment-${segment.segment_index}`}
                  className="gcc-segment-material"
                  tabIndex={-1}
                >
                  <header className="gcc-segment-material__head">
                    <div>
                      <small>第 {segment.segment_index} 段</small>
                      <h4>{segment.start_seconds}–{segment.end_seconds} 秒</h4>
                    </div>
                    <span className={segment.scene_assignment.required && (!selectedNoReference && (!selectedAsset || selectedHardDisabled)) ? 'is-missing' : 'is-ready'}>
                      {segment.scene_assignment.required
                        ? selectedNoReference
                          ? '无需上传'
                          : selectedAsset && !selectedHardDisabled ? '场景已选' : '等待选择'
                        : '无需主场景'}
                    </span>
                  </header>

                  <div className="gcc-segment-material__script">
                    <div>
                      <small>会拍什么</small>
                      <p>{segment.visual_summary || executionSegment?.visual_intent || '按已确认分镜生成。'}</p>
                    </div>
                    <div>
                      <small>会说什么</small>
                      <p>{executionSegment?.dialogue || '本段没有口播。'}</p>
                    </div>
                  </div>

                  {!segment.scene_assignment.required ? (
                    <div className="gcc-segment-material__no-scene">
                      <b>本段不需要场景参考图</b>
                      <span>系统会按已确认分镜直接生成，不会为这一段额外绑定门店场景图。</span>
                    </div>
                  ) : (
                    <>
                      <div className="gcc-segment-material__scene">
                        {selectedNoReference ? (
                          <div
                            className="gcc-segment-material__preview gcc-segment-material__preview--no-reference"
                            role="img"
                            aria-label="本段不使用场景参考图，AI 按分镜生成通用画面"
                          >
                            <span>无需上传图片</span>
                            <b>AI 按分镜生成</b>
                          </div>
                        ) : selectedAsset ? (
                          <figure className="gcc-segment-material__preview">
                            {selectedImageFailed ? (
                              <span
                                className="gcc-segment-material__preview-placeholder"
                                role="img"
                                aria-label={`${selectedAssetName}的预览暂时无法显示`}
                              >
                                图片预览暂时无法显示
                              </span>
                            ) : (
                              <img
                                src={selectedAsset.url}
                                alt={`当前场景参考图：${selectedAssetName}`}
                                loading="lazy"
                                onError={() => markImageFailed(selectedAsset.url)}
                              />
                            )}
                            <figcaption>
                              <span>当前参考图</span>
                              <b>{selectedAssetName}</b>
                            </figcaption>
                          </figure>
                        ) : (
                          <div className="gcc-segment-material__preview gcc-segment-material__preview--empty">
                            <span>还没选图</span>
                          </div>
                        )}
                        <div className="gcc-segment-material__control">
                          <span id={scenePickerLabelId} className="gcc-segment-material__control-label">
                            本段参考哪张图
                          </span>
                          <b>
                            {selectedNoReference
                              ? '不使用场景参考图'
                              : selectedAssetName || '请选择一张场景图，或选择不使用'}
                          </b>
                          <small>
                            {selectedNoReference
                              ? '不需要上传图片。AI 会按已确认分镜生成通用画面，不保证与真实门店一致。'
                              : selectedAsset
                                ? 'AI 会参考这张图生成本段画面；同一张图可以重复使用。'
                                : sceneOptions.length
                                  ? '可以选一张图片，也可以明确选择不使用场景参考图。'
                                  : '当前没有场景素材；你仍可选择不使用参考图，或先去添加图片。'}
                          </small>
                          <button
                            id={scenePickerToggleId}
                            type="button"
                            className="gcc-segment-material__picker-toggle"
                            aria-expanded={pickerOpen}
                            aria-controls={scenePickerId}
                            disabled={busy}
                            onClick={() => setOpenScenePicker(current => (
                              current === segment.segment_index ? null : segment.segment_index
                            ))}
                          >
                            {pickerOpen
                              ? `收起选择（${sceneOptions.length} 张图）`
                              : selectedAsset || selectedNoReference
                                ? `更换选择（${sceneOptions.length} 张图）`
                                : `选择使用方式（${sceneOptions.length} 张图）`}
                          </button>
                        </div>
                      </div>

                      {pickerOpen && (
                        <div
                          id={scenePickerId}
                          className="gcc-segment-material__picker"
                          role="radiogroup"
                          aria-labelledby={scenePickerLabelId}
                        >
                          <div className="gcc-segment-material__picker-head">
                            <b>选择一张图，或选择不使用</b>
                            <span>AI 推荐只是默认选择；没有合适图片时，不需要为了继续而上传。</span>
                          </div>
                          <div className="gcc-segment-material__gallery">
                            <button
                              id={sceneChoiceId('none')}
                              type="button"
                              className={`gcc-segment-material__choice gcc-segment-material__choice--no-reference${selectedNoReference ? ' is-selected' : ''}`}
                              role="radio"
                              aria-checked={selectedNoReference}
                              aria-label={`不使用场景参考图，无需上传图片，AI 按分镜生成通用画面，与真实门店可能不同${selectedNoReference ? '，已选择' : ''}`}
                              disabled={busy}
                              tabIndex={radioTabStopValue === 'none' ? 0 : -1}
                              onClick={() => chooseSceneFromPicker(segment.segment_index, 'none')}
                              onKeyDown={event => handleSceneChoiceKeyDown('none', event)}
                            >
                              <span className="gcc-segment-material__choice-image gcc-segment-material__choice-image--no-reference">
                                <span>无需上传图片</span>
                                <span className="gcc-segment-material__choice-badges" aria-hidden="true">
                                  {selectedNoReference && <i className="is-selected">已选择</i>}
                                </span>
                              </span>
                              <span className="gcc-segment-material__choice-copy">
                                <b>不使用场景参考图</b>
                                <small>
                                  {selectedNoReference
                                    ? '当前按分镜生成通用画面；与真实门店可能不同'
                                    : 'AI 按分镜生成；与真实门店一致性可能较弱'}
                                </small>
                              </span>
                            </button>
                            {sceneOptions.map(asset => {
                              const selected = asset.id === selectedId
                              const recommended = asset.id === recommendedId
                              const hardDisabled = !assetReady(asset)
                                || candidateHardDisabled(preparation, asset.id)
                              const displayName = sceneAssetName(asset, sceneOptions)
                              const disabledReason = !assetReady(asset)
                                ? unavailableReason(asset)
                                : candidateHardDisabled(preparation, asset.id)
                                  ? '这张图不符合当前生成要求'
                                  : ''
                              const imageFailed = !asset.url || failedImageUrls.includes(asset.url)
                              return (
                                <button
                                  key={asset.id}
                                  id={sceneChoiceId(asset.id)}
                                  type="button"
                                  className={`gcc-segment-material__choice${selected ? ' is-selected' : ''}${hardDisabled ? ' is-unavailable' : ''}`}
                                  role="radio"
                                  aria-checked={selected}
                                  aria-disabled={hardDisabled}
                                  aria-label={`${displayName}${recommended ? '，AI 推荐' : ''}${selected ? '，已选择' : ''}${hardDisabled ? `，不可用：${disabledReason}` : ''}`}
                                  disabled={busy}
                                  tabIndex={asset.id === radioTabStopValue ? 0 : -1}
                                  onClick={() => {
                                    if (hardDisabled) return
                                    chooseSceneFromPicker(segment.segment_index, asset.id)
                                  }}
                                  onKeyDown={event => handleSceneChoiceKeyDown(asset.id, event)}
                                >
                                  <span className="gcc-segment-material__choice-image">
                                    {imageFailed ? (
                                      <span className="gcc-segment-material__choice-image-placeholder" aria-hidden="true">
                                        预览暂时无法显示
                                      </span>
                                    ) : (
                                      <img src={asset.url}
                                        alt=""
                                        loading="lazy"
                                        onError={() => markImageFailed(asset.url)}
                                      />
                                    )}
                                    <span className="gcc-segment-material__choice-badges" aria-hidden="true">
                                      {recommended && <i className="is-recommended">AI 推荐</i>}
                                      {selected && <i className="is-selected">已选择</i>}
                                      {hardDisabled && <i className="is-unavailable">不可用</i>}
                                    </span>
                                  </span>
                                  <span className="gcc-segment-material__choice-copy">
                                    <b>{displayName}</b>
                                    <small>
                                      {hardDisabled
                                        ? disabledReason
                                        : selected
                                          ? '当前正在使用这张图'
                                          : recommended
                                            ? '根据本段脚本和场景标签推荐'
                                            : '可用于本段画面'}
                                    </small>
                                  </span>
                                </button>
                              )
                            })}
                          </div>
                        </div>
                      )}

                  <div className="gcc-segment-material__reason">
                    <span>
                      为什么推荐
                    </span>
                    <p>
                      {segment.scene_assignment.reason || '根据本段分镜内容和场景类型标签安排。'}
                      {recommendedAsset ? ` 默认推荐“${sceneAssetName(recommendedAsset, sceneOptions)}”。` : ''}
                    </p>
                  </div>

                  {segmentWarnings.length > 0 && !warningAccepted && (
                    <div className="gcc-segment-material__conflict" role="alert">
                      <div>
                        <b>
                          {selectedNoReference
                            ? '这一段提到了多个地方，请确认按分镜文字生成'
                            : '这一段提到了两个地方，但生成时只能参考一张图'}
                        </b>
                        {segmentWarnings.map(message => <p key={message}>{message}</p>)}
                        <small>
                          {selectedNoReference
                            ? '你已选择不使用场景参考图。AI 会按分镜生成通用环境和动作，不会参考真实门店；如果多个地方都很重要，可以回去拆成两段。'
                            : '如果两个地方都很重要，可以回去拆成两段；否则就确定以上面这张图为主。'}
                        </small>
                      </div>
                      <div>
                        <button
                          type="button"
                          className="gcc-button gcc-button--secondary"
                          disabled={busy}
                          onClick={() => void onReopen()}
                        >
                          回去拆成两段
                        </button>
                        <button
                          type="button"
                          className="gcc-button gcc-button--secondary"
                          disabled={busy || (!selectedNoReference && (!selectedAsset || selectedHardDisabled))}
                          onClick={() => setAcceptedSceneWarnings(current => (
                            current.includes(segment.segment_index)
                              ? current
                              : [...current, segment.segment_index]
                          ))}
                        >
                          {selectedNoReference ? '确认按文字生成' : '就用这张图继续'}
                        </button>
                      </div>
                    </div>
                  )}
                  {segmentWarnings.length > 0 && warningAccepted && (
                    <p className="gcc-segment-material__notice" role="status">
                      {selectedNoReference
                        ? '已确认：本段不使用场景参考图，AI 按分镜文字生成通用画面，画面可能与真实门店不同。'
                        : `已确认：本段按“${selectedAssetName || '所选场景'}”这一张主场景继续。`}
                    </p>
                  )}

                  {selectedNoReference && !(segmentWarnings.length > 0 && warningAccepted) && (
                    <p className="gcc-segment-material__notice gcc-segment-material__notice--no-reference" role="status">
                      本段不会绑定场景图片。AI 会按脚本补全通用环境与动作细节，画面可能与真实门店不同。
                    </p>
                  )}

                  {selectedAsset && !selectedIsRecommended && !selectedHardDisabled && (
                    <p className="gcc-segment-material__notice" role="status">
                      你已改用“{selectedAssetName}”，生成会按你的选择执行。
                    </p>
                  )}
                  {mismatch && (
                    <p className="gcc-segment-material__warning" role="status">{mismatch}</p>
                  )}
                  {selectedHardDisabled && (
                    <p className="gcc-segment-material__error" role="alert">
                      这张素材当前不可用，请为本段重新选择。
                    </p>
                  )}
                  {!sceneOptions.length && (
                    <div className="gcc-segment-material__add-row">
                      <span>
                        {selectedNoReference
                          ? '当前选择可以直接继续；如果想让画面参考真实门店，再添加场景图片。'
                          : '没有图片也可以选择“不使用场景参考图”；只有想参考真实门店时才需要添加。'}
                      </span>
                      <Link className="gcc-segment-material__add" to={`/assets?kind=scene&returnTo=${encodeURIComponent(`/group-buy/ai/${sessionId}`)}`}>
                        添加真实场景素材
                      </Link>
                    </div>
                  )}
                    </>
                  )}
                </li>
              )
            })}
          </ol>
        </section>
      )}

      {loading ? (
        <div className="gcc-materials__loading" role="status" aria-label="正在读取素材候选">
          <span />
          <span />
          <span />
        </div>
      ) : !loadError && slots.length ? (
        <ol className="gcc-materials__requirements">
          {bindingRequirements.map(requirement => {
            const requirementSlots = slots.filter(slot => (
              slot.requirement.requirement_id === requirement.requirement_id
            ))
            const matchingAssets = assets.filter(asset => (
              requirement.allowed_asset_kinds.includes(asset.kind)
            ))
            const manageKind = requirement.allowed_asset_kinds[0]
            return (
              <li key={requirement.requirement_id}>
                <div className="gcc-materials__requirement-copy">
                  <span>{requirement.required ? '需要' : '选填'}{requirement.count > 1 ? ` · ${requirement.count} 张` : ''}</span>
                  <h3>{requirement.label}</h3>
                  <p>{requirement.purpose || `为这段内容选择合适的${kindsText(requirement.allowed_asset_kinds)}。`}</p>
                </div>

                <div className="gcc-materials__slots">
                  {requirementSlots.map(slot => (
                    <fieldset key={slot.key} className="gcc-materials__slot">
                      <legend>{requirement.count > 1 ? `第 ${slot.index + 1} 张` : kindsText(requirement.allowed_asset_kinds)}</legend>
                      {matchingAssets.length ? (
                        <div className="gcc-materials__options" role="radiogroup" aria-label={`${requirement.label}${slot.index + 1}`}>
                          {matchingAssets.map(asset => {
                            const selected = selections[slot.key] === asset.id
                            const candidate = requirement.candidates?.find(item => item.asset_id === asset.id)
                            const usedElsewhere = Object.entries(selections).some(
                              ([key, assetId]) => key !== slot.key && assetId === asset.id,
                            )
                            const usable = assetReady(asset) && candidate?.disabled !== true
                            const disabled = busy || (!selected && (!usable || usedElsewhere))
                            return (
                              <button
                                key={asset.id}
                                type="button"
                                className={`gcc-materials__option${selected ? ' is-selected' : ''}`}
                                role="radio"
                                aria-checked={selected}
                                disabled={disabled}
                                onClick={() => choose(slot, asset.id)}
                              >
                                <span className="gcc-materials__image"><img src={asset.url} alt="" loading="lazy" /></span>
                                <span className="gcc-materials__asset-copy">
                                  <b>{asset.name}</b>
                                  <small>
                                    {selected
                                      ? '已选择，可点击取消'
                                      : usedElsewhere
                                        ? '已用于其他位置'
                                        : usable
                                          ? asset.is_platform_asset ? '平台人物，可使用' : kindLabels[asset.kind]
                                          : candidate?.error || unavailableReason(asset)}
                                  </small>
                                </span>
                                <i aria-hidden="true">{selected ? '✓' : ''}</i>
                              </button>
                            )
                          })}
                        </div>
                      ) : (
                        <div className="gcc-materials__empty">
                          <p>当前门店还没有{requirement.label}的候选素材。</p>
                          <Link to={`/assets?kind=${encodeURIComponent(manageKind)}&returnTo=${encodeURIComponent(`/group-buy/ai/${sessionId}`)}`}>
                            去添加素材
                          </Link>
                        </div>
                      )}
                    </fieldset>
                  ))}
                </div>
              </li>
            )
          })}
        </ol>
      ) : !loadError && !arrangement ? (
        <div className="gcc-materials__no-requirements">
          <b>这版脚本不强制使用图片素材</b>
          <p>可以直接检查费用；系统会按确认的画面与口播生成。</p>
        </div>
      ) : null}

      {quoteError && (
        <div className="gcc-alert gcc-alert--error gcc-materials__error" role="alert">
          <span>{quoteError}</span>
          <button type="button" aria-label="关闭素材检查错误" onClick={() => setQuoteError('')}>×</button>
        </div>
      )}

      <footer className="gcc-materials__footer">
        <div aria-live="polite">
          {quoteStillMatches && quote ? (
            <>
              <small>第 3 步 · 确认费用</small>
              <b>本次预计 {formatCost(quote.estimated_coin_cost)} {billingName}</b>
              <span>点击“确认并开始生成”后，才会创建视频任务并扣费。</span>
            </>
          ) : (
            <>
              <small>第 3 步 · 查看费用</small>
              <b>
                {duplicateSelection
                  ? '同一张素材不能同时占用两个位置'
                  : preparationBlocked
                    ? '当前制作安排暂时无法继续'
                    : selectedPersonId && !personReady
                      ? '参考人物已失效，请更换或取消'
                      : selectedVoiceId && !voiceCompatible
                        ? '参考声音已失效，请更换或取消'
                        : !selectedSlotsReady
                          ? '有参考图片已失效，请重新选择'
                          : !sceneSelectionsReady
                            ? '还有片段没有可用的主场景'
                            : !sceneWarningsReady
                              ? '请先确认场景冲突，或返回修改脚本'
                  : ready
                    ? '素材已选齐，可以查看费用'
                    : `还要选择 ${Math.max(
                        0,
                        requiredSlots.length
                          - selectedRequiredCount
                          + (requiredSceneSegments.length - selectedSceneCount)
                          + (personRequired && !personReady ? 1 : 0)
                          + (voiceRequired && !voiceReady ? 1 : 0),
                      )} 项素材`}
              </b>
              <span>这一步只查看费用，不会生成视频，也不会扣费。</span>
              <span>离开页面后，已选素材会在当前浏览器中暂存，下次进入可以继续。</span>
            </>
          )}
        </div>
        {quoteStillMatches && quote ? (
          <button
            type="button"
            className="gcc-button gcc-button--primary"
            disabled={busy}
            onClick={() => void confirmQuote()}
          >
            {confirming
              ? '正在创建视频任务…'
              : '确认并开始生成'}
          </button>
        ) : (
          <button
            type="button"
            className="gcc-button gcc-button--primary"
            disabled={!ready || arranging || busy}
            onClick={() => void requestQuote()}
          >
            {arranging ? '正在推荐场景…' : quoting ? '正在查看费用…' : '下一步：查看费用'}
          </button>
        )}
      </footer>
    </section>
  )
}
