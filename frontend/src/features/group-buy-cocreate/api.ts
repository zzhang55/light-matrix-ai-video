import { api } from '../../api/client'
import type {
  ApplyCoCreateRevisionInput,
  ArrangeCoCreateMaterialsInput,
  CoCreateDirectorPlan,
  CoCreateDirectorPlanUpdate,
  CoCreateChatOperation,
  CoCreateDialogueSegment,
  CoCreateExecutionPlan,
  CoCreateExecutionSegment,
  CoCreateHandoff,
  CoCreateMessage,
  CoCreateMaterialAssetKind,
  CoCreateMaterialArrangement,
  CoCreateMaterialArrangementActor,
  CoCreateMaterialArrangementSegment,
  CoCreateMaterialSceneAssignment,
  CoCreateMaterialRequirement,
  CoCreateMaterialSelection,
  CoCreateMessageSubmission,
  CoCreateMessagesPage,
  CoCreateProductionPreparation,
  CoCreateProductionProgress,
  CoCreateProductionQuote,
  CoCreateRevision,
  CoCreateSession,
  CoCreateSessionId,
  CoCreateSessionSnapshot,
  ConfirmCoCreateDirectorPlanInput,
  ConfirmCoCreateScriptInput,
  CreateCoCreateSessionInput,
  DiscardPendingCoCreateDraftInput,
  QuoteCoCreateProductionInput,
  ReplanCoCreateDirectorPlanInput,
  SaveCoCreateDraftInput,
  SavePendingCoCreateDraftInput,
  SendCoCreateMessageInput,
} from './types'

const endpoint = '/api/group-buy/co-creation-sessions'
const timelineUpgradeIssueCodes = new Set([
  'timeline_upgrade_required',
  'timeline_seconds_invalid',
  'target_duration_invalid',
  'target_duration_conflict',
  'dialogue_timeline_incomplete',
  'dialogue_timeline_out_of_range',
  'dialogue_timeline_overlap',
  'dialogue_too_dense',
  'visual_timeline_incomplete',
  'visual_timeline_out_of_range',
  'visual_timeline_overlap',
  'visual_timeline_gap',
  'visual_beats_invalid',
  'dialogue_generation_partition_invalid',
])

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}

function optionalRecord(value: unknown) {
  const result = record(value)
  return Object.keys(result).length ? result : undefined
}

function text(value: unknown) {
  return typeof value === 'string' ? value : ''
}

function numberValue(value: unknown, fallback = 0) {
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : fallback
}

function optionalNumber(value: unknown) {
  if (value == null || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

function clampDuration(value: number) {
  return Math.max(15, Math.min(40, Math.round(value || 15)))
}

const activeChatOperationStatuses = new Set([
  'queued',
  'running',
  'repairing',
  'retrying',
  'cancel_requested',
])

export interface CoCreateMessageSubmissionContext {
  request_id: string
  client_message_id: string
}

function hasOwn(source: Record<string, unknown>, key: string) {
  return Object.prototype.hasOwnProperty.call(source, key)
}

function chatOperationStatus(value: unknown): CoCreateChatOperation['status'] {
  const status = text(value).trim().toLowerCase()
  if (
    status === 'queued'
    || status === 'running'
    || status === 'repairing'
    || status === 'retrying'
    || status === 'succeeded'
    || status === 'failed'
    || status === 'cancel_requested'
    || status === 'cancelled'
  ) return status
  return 'failed'
}

export function normalizeChatOperation(value: unknown): CoCreateChatOperation | null {
  const source = record(value)
  const failure = record(source.failure || source.last_failure)
  const requestId = text(source.request_id || source.operation_id || source.id).trim()
  if (!requestId) return null
  const status = chatOperationStatus(source.status || source.operation_status)
  const attempt = Math.max(0, Math.round(numberValue(source.attempt ?? source.attempt_count)))
  const maxAttempts = Math.max(
    attempt,
    Math.round(numberValue(source.max_attempts ?? source.maximum_attempts, 3)),
  )
  const rawErrorDetails = optionalRecord(
    source.error_details
      || source.failure_details
      || source.details
      || failure.details,
  )
  const errorDetails = rawErrorDetails
    ? {
        ...rawErrorDetails,
        ...Object.fromEntries([
          'estimated_seconds',
          'target_seconds',
          'overflow_seconds',
          'actual_units',
          'recommended_max_units',
          'segment_index',
        ].flatMap((key) => {
          const numeric = optionalNumber(rawErrorDetails[key])
          return numeric == null ? [] : [[key, numeric]]
        })),
        ...Object.fromEntries(([
          ['estimated_seconds', ['estimated_speech_seconds']],
          ['target_seconds', ['playable_window_seconds', 'target_duration']],
          ['actual_units', ['speech_units']],
          ['recommended_max_units', ['max_speech_units']],
        ] as Array<[string, string[]]>).flatMap(([canonicalKey, legacyKeys]) => {
          if (optionalNumber(rawErrorDetails[canonicalKey]) != null) return []
          const numeric = (legacyKeys as string[]).reduce<number | null>(
            (found, legacyKey) => found ?? optionalNumber(rawErrorDetails[legacyKey]),
            null,
          )
          return numeric == null ? [] : [[canonicalKey, numeric]]
        })),
      }
    : undefined
  const failureCode = text(
    source.failure_code
      || source.error_code
      || failure.code
      || failure.error_code,
  ).trim()
  return {
    request_id: requestId,
    status,
    attempt,
    max_attempts: maxAttempts || 3,
    error_category: text(
      source.error_category || source.failure_category || failure.error_category,
    ) || undefined,
    failure_code: failureCode || undefined,
    error_code: text(source.error_code || failure.error_code || failureCode) || undefined,
    error_details: errorDetails,
    error_message: text(
      source.error_message || source.error || failure.message || failure.error,
    ) || undefined,
    status_message: text(source.status_message || source.message) || undefined,
    retryable: source.retryable === true || failure.retryable === true,
    retry_mode: text(source.retry_mode || failure.retry_mode) || undefined,
    repair_kind: text(source.repair_kind || failure.repair_kind) || undefined,
    repair_round: optionalNumber(source.repair_round ?? failure.repair_round) ?? undefined,
    next_action: text(source.next_action || failure.next_action) || undefined,
    user_message_id: source.user_message_id as string | number | undefined,
    assistant_message_id: source.assistant_message_id as string | number | undefined,
    client_message_id: text(source.client_message_id) || undefined,
    retry_of_request_id: text(source.retry_of_request_id || source.retry_of) || undefined,
    response_type: text(source.response_type) || undefined,
    proposal_revision_id: source.proposal_revision_id as string | number | undefined,
    stale: source.stale === true,
    created_at: text(source.created_at) || undefined,
    updated_at: text(source.updated_at) || undefined,
    started_at: text(source.started_at) || undefined,
    completed_at: text(source.completed_at) || undefined,
  }
}

/**
 * Compatibility for a server that still completes chat turns synchronously.
 *
 * This deliberately requires completion evidence that an empty or partial
 * response cannot satisfy. The durable asynchronous operation, when present,
 * always takes precedence in `normalizeMessageSubmission`.
 */
export function normalizeLegacySynchronousChatOperation(
  value: unknown,
  snapshot: CoCreateSessionSnapshot,
  context?: CoCreateMessageSubmissionContext,
): CoCreateChatOperation | null {
  const source = record(value)
  const session = record(source.session)
  const assistantMessage = record(source.assistant_message)
  const responseType = text(source.response_type).trim().toLowerCase()
  const hasCompleteSnapshot = Object.keys(session).length > 0
    && hasOwn(source, 'current_revision')
    && hasOwn(source, 'pending_revision')
    && snapshot.current_revision != null
  const hasSynchronousCompletionEnvelope = hasOwn(source, 'assistant_message')
    && hasOwn(source, 'response_type')
    && hasOwn(source, 'proposal')
  const assistantContent = text(
    assistantMessage.content || assistantMessage.message,
  ).trim()
  const requestId = text(context?.request_id).trim()
  const clientMessageId = text(context?.client_message_id).trim()

  if (
    !hasCompleteSnapshot
    || !hasSynchronousCompletionEnvelope
    || !assistantContent
    || !requestId
    || !clientMessageId
    || !['discussion', 'clarification', 'proposal'].includes(responseType)
  ) return null

  const proposal = record(source.proposal)
  const proposalRevisionId = proposal.id ?? proposal.revision_id
  if (
    responseType === 'proposal'
    && (
      !Object.keys(proposal).length
      || proposalRevisionId == null
      || String(proposalRevisionId).trim() === ''
    )
  ) return null

  const completedAt = text(
    assistantMessage.created_at || source.updated_at || session.updated_at,
  ) || undefined
  return {
    request_id: requestId,
    client_message_id: clientMessageId,
    status: 'succeeded',
    attempt: 1,
    max_attempts: 1,
    retryable: false,
    status_message: responseType === 'proposal'
      ? 'AI 修改建议已完成。'
      : 'AI 已完成这次回复。',
    assistant_message_id: assistantMessage.id as string | number | undefined,
    response_type: responseType,
    proposal_revision_id: proposalRevisionId as string | number | undefined,
    stale: source.stale === true,
    created_at: completedAt,
    updated_at: completedAt,
    started_at: completedAt,
    completed_at: completedAt,
  }
}

export function countSpeechUnits(value: string) {
  return Array.from(value).filter(character => (
    /[\p{L}\p{N}]/u.test(character)
    || (character >= '\u3400' && character <= '\u9fff')
  )).length
}

function positiveIntegerAllocation(total: number, weights: number[]) {
  if (!weights.length) return []
  const safeTotal = Math.max(weights.length, Math.round(total))
  const normalized = weights.map(value => Math.max(1, Math.trunc(value || 0)))
  const weightTotal = normalized.reduce((sum, value) => sum + value, 0)
  const ideals = normalized.map(value => safeTotal * value / weightTotal)
  const allocated = ideals.map(value => Math.max(1, Math.floor(value)))
  const sum = () => allocated.reduce((totalValue, value) => totalValue + value, 0)

  while (sum() < safeTotal) {
    let selected = 0
    for (let index = 1; index < allocated.length; index += 1) {
      const remainder = ideals[index] - allocated[index]
      const selectedRemainder = ideals[selected] - allocated[selected]
      if (remainder > selectedRemainder) selected = index
    }
    allocated[selected] += 1
  }

  while (sum() > safeTotal) {
    const candidates = allocated
      .map((value, index) => ({ value, index }))
      .filter(item => item.value > 1)
    if (!candidates.length) break
    let selected = candidates[0].index
    candidates.slice(1).forEach(({ index }) => {
      const excess = allocated[index] - ideals[index]
      const selectedExcess = allocated[selected] - ideals[selected]
      if (excess > selectedExcess || (excess === selectedExcess && index > selected)) {
        selected = index
      }
    })
    allocated[selected] -= 1
  }
  return allocated
}

function completeIntegerTiming(start: number | null, end: number | null, total: number) {
  return Number.isInteger(start)
    && Number.isInteger(end)
    && Number(start) >= 0
    && Number(end) > Number(start)
    && Number(end) <= total
}

function normalizeDirectorPlan(value: unknown): CoCreateDirectorPlan | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  const id = source.id ?? source.plan_id
  if (id == null || id === '') return null
  return {
    id: id as string | number,
    status: text(source.status) || 'draft',
    version: numberValue(source.version, 1),
    planner_source: text(source.planner_source) || undefined,
    planner_warning: text(source.planner_warning) || undefined,
    last_instruction: text(source.last_instruction) || undefined,
    created_at: text(source.created_at) || undefined,
    updated_at: text(source.updated_at) || undefined,
    confirmed_at: source.confirmed_at == null
      ? null
      : text(source.confirmed_at) || null,
  }
}

function normalizeExecutionSegment(value: unknown, index: number): CoCreateExecutionSegment {
  const source = record(value)
  return {
    index: Math.max(1, numberValue(source.index, index + 1)),
    duration_seconds: Math.max(0, numberValue(source.duration_seconds)),
    dialogue: text(source.dialogue),
    visual_intent: text(source.visual_intent),
    transition: text(source.transition),
    reference_strategy: text(source.reference_strategy),
  }
}

function normalizeExecutionPlan(value: unknown): CoCreateExecutionPlan | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  const segments = Array.isArray(source.segments)
    ? source.segments.map(normalizeExecutionSegment)
    : []
  const segmentCount = Math.max(0, numberValue(source.segment_count, segments.length))
  return {
    rationale: text(source.rationale),
    total_duration_seconds: Math.max(0, numberValue(source.total_duration_seconds)),
    segment_count: segmentCount || segments.length,
    segments,
    required_asset_roles: Array.isArray(source.required_asset_roles)
      ? source.required_asset_roles.map(item => text(item)).filter(Boolean)
      : [],
    effective_required_asset_roles: Array.isArray(source.effective_required_asset_roles)
      ? source.effective_required_asset_roles.map(item => text(item)).filter(Boolean)
      : undefined,
    adapter_warnings: Array.isArray(source.adapter_warnings)
      ? source.adapter_warnings.map(item => text(item)).filter(Boolean)
      : undefined,
    estimated_coin_cost: Math.max(0, numberValue(source.estimated_coin_cost)),
    plan_hash: text(source.plan_hash),
  }
}

function normalizeAssetKinds(value: unknown): CoCreateMaterialAssetKind[] {
  if (!Array.isArray(value)) return []
  return Array.from(new Set(value.map(item => text(item).trim().toLowerCase()).filter(
    (item): item is CoCreateMaterialAssetKind => (
      item === 'person' || item === 'scene' || item === 'product'
    ),
  )))
}

function normalizeMaterialCandidates(value: unknown) {
  return Array.isArray(value)
    ? value.flatMap(item => {
        const candidate = record(item)
        const asset = record(candidate.asset)
        const assetId = optionalNumber(candidate.asset_id ?? asset.id)
        return assetId
          ? [{
              asset_id: assetId,
              disabled: candidate.disabled === true,
              error_code: text(candidate.error_code) || undefined,
              error: text(candidate.error) || undefined,
              name: text(candidate.name || asset.name) || undefined,
              scene_role: text(candidate.scene_role || asset.scene_role) || undefined,
            }]
          : []
      })
    : undefined
}

function normalizeArrangementActor(
  value: unknown,
  fallbackSource: string,
): CoCreateMaterialArrangementActor {
  const source = record(value)
  return {
    required: source.required === true,
    usage_scope: text(
      source.usage_scope || source.usageScope || source.selection_scope,
    ) || 'full_video',
    recommended_asset_id: optionalNumber(
      source.recommended_asset_id ?? source.recommendedAssetId ?? source.asset_id,
    ),
    selected_asset_id: optionalNumber(
      source.selected_asset_id ?? source.selectedAssetId,
    ),
    reason: text(source.reason || source.recommendation_reason),
    source: text(source.source) || fallbackSource,
  }
}

function normalizeArrangementWarnings(...values: unknown[]): string[] {
  return Array.from(new Set(values.flatMap(value => {
    if (Array.isArray(value)) {
      return value.flatMap(item => normalizeArrangementWarnings(item))
    }
    if (typeof value === 'string') return value.trim() ? [value.trim()] : []
    const source = record(value)
    const message = text(source.message || source.warning || source.detail).trim()
    return message ? [message] : []
  })))
}

function normalizeSceneAssignment(
  value: unknown,
  fallbackSource: string,
): CoCreateMaterialSceneAssignment {
  const source = record(value)
  const rawCandidates = Array.isArray(source.candidate_asset_ids)
    ? source.candidate_asset_ids
    : Array.isArray(source.candidateAssetIds)
      ? source.candidateAssetIds
      : []
  const rawRoles = Array.isArray(source.allowed_scene_roles)
    ? source.allowed_scene_roles
    : Array.isArray(source.allowedSceneRoles)
      ? source.allowedSceneRoles
      : []
  return {
    required: source.required !== false,
    recommended_asset_id: optionalNumber(
      source.recommended_asset_id ?? source.recommendedAssetId,
    ),
    selected_asset_id: optionalNumber(
      source.selected_asset_id ?? source.selectedAssetId ?? source.scene_asset_id,
    ),
    allowed_scene_roles: rawRoles.map(item => text(item)).filter(Boolean),
    reason: text(source.reason || source.recommendation_reason),
    source: text(source.source) || fallbackSource,
    candidate_asset_ids: rawCandidates
      .map(item => optionalNumber(item))
      .filter((item): item is number => Boolean(item && item > 0)),
    compatibility: text(source.compatibility) || undefined,
    warnings: normalizeArrangementWarnings(
      source.warning,
      source.warnings,
      source.conflict,
      source.conflicts,
    ),
  }
}

function normalizeArrangementSegment(
  value: unknown,
  index: number,
  cursor: number,
  fallbackSource: string,
): CoCreateMaterialArrangementSegment {
  const source = record(value)
  const duration = Math.max(0, numberValue(source.duration_seconds ?? source.duration))
  const start = Math.max(0, numberValue(source.start_seconds ?? source.start, cursor))
  const end = Math.max(
    start,
    numberValue(source.end_seconds ?? source.end, start + duration),
  )
  return {
    segment_index: Math.max(1, Math.round(numberValue(
      source.segment_index ?? source.segmentIndex ?? source.index,
      index + 1,
    ))),
    start_seconds: start,
    end_seconds: end,
    duration_seconds: duration || Math.max(0, end - start),
    dialogue_segment_ids: Array.isArray(source.dialogue_segment_ids)
      ? source.dialogue_segment_ids.map(item => text(item)).filter(Boolean)
      : [],
    visual_beat_ids: Array.isArray(source.visual_beat_ids)
      ? source.visual_beat_ids.map(item => text(item)).filter(Boolean)
      : [],
    visual_summary: text(source.visual_summary || source.visual_intent),
    person_usage: text(source.person_usage) || 'not_used',
    scene_assignment: normalizeSceneAssignment(
      source.scene_assignment || source.sceneAssignment || source.scene,
      fallbackSource,
    ),
    warnings: normalizeArrangementWarnings(
      source.warning,
      source.warnings,
      source.conflict,
      source.conflicts,
    ),
  }
}

function normalizeMaterialArrangement(value: unknown): CoCreateMaterialArrangement | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  const plannerSource = text(source.planner_source || source.plannerSource) || 'deterministic'
  const rawSegments = Array.isArray(source.segments)
    ? source.segments
    : Array.isArray(source.segment_assignments)
      ? source.segment_assignments
      : []
  let cursor = 0
  const segments = rawSegments.map((item, index) => {
    const segment = normalizeArrangementSegment(item, index, cursor, plannerSource)
    cursor = segment.end_seconds
    return segment
  })
  return {
    schema_version: Math.max(1, Math.round(numberValue(source.schema_version, 1))),
    planner_source: plannerSource,
    disclosure: text(source.disclosure),
    arrangement_hash: text(source.arrangement_hash || source.hash),
    base_arrangement_hash: text(source.base_arrangement_hash) || undefined,
    planner_warning: text(source.planner_warning) || undefined,
    person: normalizeArrangementActor(source.person, plannerSource),
    voice: normalizeArrangementActor(source.voice, plannerSource),
    segments,
  }
}

function normalizeMaterialRequirement(value: unknown, index: number): CoCreateMaterialRequirement | null {
  const source = record(value)
  const requirementId = text(
    source.requirement_id || source.requirementId || source.id || source.role,
  ) || `material-${index + 1}`
  const allowedKinds = normalizeAssetKinds(
    source.allowed_asset_kinds || source.allowedAssetKinds || source.kinds,
  )
  if (!allowedKinds.length) return null
  const candidates = normalizeMaterialCandidates(source.candidates)
  return {
    requirement_id: requirementId,
    label: text(source.label || source.name) || `参考素材 ${index + 1}`,
    purpose: text(source.purpose || source.description),
    allowed_asset_kinds: allowedKinds,
    count: Math.max(1, Math.round(numberValue(source.count, 1))),
    required: source.required !== false,
    candidates,
  }
}

function normalizeMaterialSelection(value: unknown): CoCreateMaterialSelection {
  const source = record(value)
  const rawBindings = Array.isArray(source.bindings)
    ? source.bindings
    : Array.isArray(source.asset_bindings)
      ? source.asset_bindings
      : []
  const rawSegmentAssignments = Array.isArray(source.segment_scene_assignments)
    ? source.segment_scene_assignments
    : Array.isArray(source.scene_assignments)
      ? source.scene_assignments
      : []
  return {
    person_asset_id: optionalNumber(source.person_asset_id ?? source.personAssetId),
    voice_asset_id: optionalNumber(source.voice_asset_id ?? source.voiceAssetId),
    selection_hash: text(source.selection_hash) || undefined,
    segment_assignments_hash: text(source.segment_assignments_hash) || undefined,
    segment_scene_assignments: rawSegmentAssignments.flatMap((item) => {
      const assignment = record(item)
      const segmentIndex = optionalNumber(
        assignment.segment_index ?? assignment.segmentIndex ?? assignment.index,
      )
      const explicitlySkipsReference = (
        assignment.use_scene_reference === false
        || assignment.useSceneReference === false
      )
      const sceneAssetId = optionalNumber(
        assignment.scene_asset_id ?? assignment.sceneAssetId ?? assignment.asset_id,
      )
      return segmentIndex && (explicitlySkipsReference || sceneAssetId)
        ? [{
            segment_index: Math.round(segmentIndex),
            use_scene_reference: !explicitlySkipsReference,
            scene_asset_id: explicitlySkipsReference ? null : sceneAssetId,
          }]
        : []
    }),
    bindings: rawBindings.flatMap((item) => {
      const binding = record(item)
      const requirementId = text(binding.requirement_id || binding.requirementId)
      const assetId = optionalNumber(binding.asset_id ?? binding.assetId)
      return requirementId && assetId
        ? [{ requirement_id: requirementId, asset_id: assetId }]
        : []
    }),
  }
}

function normalizeProductionQuote(
  value: unknown,
  selectionValue?: unknown,
): CoCreateProductionQuote | null {
  const source = record(value)
  const quoteHash = text(source.quote_hash || source.hash)
  if (!quoteHash) return null
  return {
    quote_hash: quoteHash,
    estimated_coin_cost: Math.max(0, numberValue(
      source.estimated_coin_cost ?? source.coin_cost ?? source.cost,
    )),
    material_selection: normalizeMaterialSelection(
      selectionValue || source.material_selection || source.selection,
    ),
    selection_hash: text(source.selection_hash) || undefined,
    script_hash: text(source.script_hash) || undefined,
    plan_hash: text(source.plan_hash) || undefined,
    arrangement_hash: text(source.arrangement_hash) || undefined,
    segment_assignments_hash: text(source.segment_assignments_hash) || undefined,
    quoted_at: text(source.quoted_at) || undefined,
    expires_at: text(source.expires_at) || undefined,
  }
}

export function normalizeProductionPreparation(value: unknown): CoCreateProductionPreparation | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  const plan = record(source.plan || source.execution_plan)
  const planId = source.plan_id ?? source.id ?? plan.plan_id ?? plan.id
  const planHash = text(source.plan_hash || source.hash || plan.plan_hash)
  if (planId == null || planId === '' || !planHash) return null
  const requirementEnvelope = record(source.material_requirements)
  const rawRequirements = Array.isArray(source.material_requirements)
    ? source.material_requirements
    : requirementEnvelope.requirements
      || source.requirements
      || source.asset_requirements
  const voiceRequirement = record(requirementEnvelope.voice || source.voice)
  const requirements = Array.isArray(rawRequirements)
    ? rawRequirements
      .map(normalizeMaterialRequirement)
      .filter((item): item is CoCreateMaterialRequirement => Boolean(item))
    : []
  return {
    status: text(source.status) || undefined,
    plan_id: planId as string | number,
    version: Math.max(1, Math.round(numberValue(
      source.version ?? source.plan_version ?? plan.version,
      1,
    ))),
    plan_hash: planHash,
    script_revision_id: source.script_revision_id as string | number | null | undefined,
    script_hash: text(source.script_hash) || undefined,
    material_requirements: requirements,
    material_arrangement: normalizeMaterialArrangement(
      source.material_arrangement || source.materialArrangement || source.arrangement,
    ),
    voice_required: voiceRequirement.required === true,
    voice_candidates: normalizeMaterialCandidates(voiceRequirement.candidates),
    material_selection: source.material_selection || source.selection
      ? normalizeMaterialSelection(source.material_selection || source.selection)
      : null,
    quote: normalizeProductionQuote(
      source.quote || source.production_quote,
      source.selection || source.material_selection,
    ),
    disabled: source.disabled === true,
    error_code: text(source.error_code) || undefined,
    error: text(source.error) || undefined,
  }
}

export function normalizeProductionProgress(value: unknown): CoCreateProductionProgress | null {
  const root = record(value)
  const data = record(root.data)
  const run = record(
    root.creation_run
      || root.run
      || root.active_run
      || data.creation_run
      || data.run
      || data.active_run
      || root.data,
  )
  const nested = record(root.production_progress || run.production_progress)
  const source = Object.keys(nested).length
    ? nested
    : ('phase' in root || 'total_segments' in root || 'compose_status' in root)
      ? root
      : {}
  if (!Object.keys(source).length) return null
  const segments = Array.isArray(source.segments)
    ? source.segments.map((value, index) => {
        const segment = record(value)
        return {
          index: Math.max(1, Math.round(numberValue(segment.index, index + 1))),
          duration_seconds: Math.max(0, numberValue(segment.duration_seconds)),
          status: text(segment.status) || 'pending',
        }
      })
    : []
  const totalSegments = Math.max(
    0,
    Math.round(numberValue(source.total_segments, segments.length)),
  )
  const rawCurrentSegment = Math.round(numberValue(source.current_segment, 0))
  const completedSegments = Math.max(
    0,
    Math.min(
      totalSegments || Number.MAX_SAFE_INTEGER,
      Math.round(numberValue(source.completed_segments)),
    ),
  )
  return {
    phase: text(source.phase),
    current_segment: rawCurrentSegment > 0 ? rawCurrentSegment : null,
    total_segments: totalSegments,
    completed_segments: completedSegments,
    segments,
    compose_status: text(source.compose_status),
  }
}

function normalizeSegments(value: unknown, targetDuration: number): CoCreateDialogueSegment[] {
  if (!Array.isArray(value)) return []
  const entries = value.map((entry, index) => {
    const source = record(entry)
    return {
      segment_id: text(source.segment_id || source.segmentId || source.id) || `segment-${index + 1}`,
      label: text(source.label) || undefined,
      speaker_role: text(source.speaker_role || source.role) || undefined,
      exact_text: text(source.exact_text || source.exactText || source.text || source.content),
      rawStart: optionalNumber(source.start ?? source.start_seconds),
      rawEnd: optionalNumber(source.end ?? source.end_seconds),
    }
  })
  const orderedEntries = [...entries].sort((left, right) => (
    Number(left.rawStart || 0) - Number(right.rawStart || 0)
  ))
  const hasCompleteTiming = orderedEntries.every(entry => (
    completeIntegerTiming(entry.rawStart, entry.rawEnd, targetDuration)
  )) && orderedEntries.every((entry, index) => (
    index === 0 || Number(entry.rawStart) >= Number(orderedEntries[index - 1].rawEnd)
  ))
  if (hasCompleteTiming) {
    return orderedEntries.map(({ rawStart, rawEnd, ...entry }) => ({
      ...entry,
      start: Number(rawStart),
      end: Number(rawEnd),
    }))
  }

  const weights = entries.map(entry => countSpeechUnits(entry.exact_text))
  const speechWindow = Math.min(
    targetDuration,
    Math.max(entries.length, Math.ceil(weights.reduce((sum, value) => sum + value, 0) / 4)),
  )
  const spokenDurations = positiveIntegerAllocation(speechWindow, weights)
  const slots = positiveIntegerAllocation(targetDuration, weights)
  let cursor = 0
  return entries.map(({ rawStart: _rawStart, rawEnd: _rawEnd, ...entry }, index) => {
    const start = cursor
    const end = start + spokenDurations[index]
    cursor += slots[index]
    return { ...entry, start, end }
  })
}

function normalizeVisualBeats(value: unknown, targetDuration: number, visualBrief: string) {
  const rawEntries = Array.isArray(value) ? value : []
  const entries = rawEntries.map((entry, index) => {
    const source = record(entry)
    const rawReferenceRoles = source.reference_roles || source.asset_requirement_ids
    return {
      id: text(source.id || source.beat_id) || `visual-${index + 1}`,
      title: text(source.title || source.purpose || source.label || source.role) || `画面 ${index + 1}`,
      visual: text(source.visual || source.content || source.visual_intent || source.purpose || source.description),
      action: text(source.action || source.primary_action),
      camera: text(source.camera || source.camera_plan || source.camera_movement || source.shot),
      reference_roles: Array.isArray(rawReferenceRoles)
        ? rawReferenceRoles.map(item => text(item)).filter(Boolean)
        : [],
      rawStart: optionalNumber(source.start ?? source.start_seconds),
      rawEnd: optionalNumber(source.end ?? source.end_seconds),
    }
  })

  if (!entries.length) {
    const count = targetDuration >= 18 ? 4 : 3
    const durations = positiveIntegerAllocation(targetDuration, [2, 4, 4, 3].slice(0, count))
    const titles = ['环境建立', '服务展开', '细节推进', '自然收尾']
    const visuals = [
      '真实门店空间与服务环境建立',
      '围绕已确认项目呈现自然服务过程',
      '用真实空间与服务细节承接内容重点',
      '回到整洁门店氛围完成自然邀请',
    ]
    let cursor = 0
    return durations.map((duration, index) => {
      const start = cursor
      cursor += duration
      return {
        id: `visual-${index + 1}`,
        title: titles[index],
        start,
        end: cursor,
        visual: visuals[index] || visualBrief || '根据已确认的门店与团购信息安排真实可拍画面',
        action: '完成一个自然、连续、可见的画面动作',
        camera: '稳定单一运镜',
        reference_roles: ['store_scene'],
      }
    })
  }

  const orderedEntries = [...entries].sort((left, right) => (
    Number(left.rawStart || 0) - Number(right.rawStart || 0)
  ))
  const hasCompleteTiming = orderedEntries.every(entry => (
    completeIntegerTiming(entry.rawStart, entry.rawEnd, targetDuration)
  )) && orderedEntries.every((entry, index) => (
    Number(entry.rawStart) === (index === 0 ? 0 : Number(orderedEntries[index - 1].rawEnd))
  )) && Number(orderedEntries[orderedEntries.length - 1]?.rawEnd) === targetDuration

  if (hasCompleteTiming) {
    return orderedEntries.map(({ rawStart, rawEnd, ...entry }) => ({
      ...entry,
      start: Number(rawStart),
      end: Number(rawEnd),
    }))
  }

  const durations = positiveIntegerAllocation(targetDuration, entries.map(() => 1))
  let cursor = 0
  return entries.map(({ rawStart: _rawStart, rawEnd: _rawEnd, ...entry }, index) => {
    const start = cursor
    cursor += durations[index]
    return { ...entry, start, end: cursor }
  })
}

function normalizeRevision(value: unknown): CoCreateRevision | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  const script = record(source.script || source.draft)
  const rawSegments = source.dialogue_segments || source.segments || script.dialogue_segments || script.segments
  const rawIssues = source.validation_issues || source.issues || script.validation_issues || script.issues
  const rawVisualBeats = source.visual_beats || script.visual_beats
  const rawAssetRequirements = source.asset_requirements || script.asset_requirements
  const rawVisualBrief = text(source.visual_brief || script.visual_brief)
  const dialogueUnits = Array.isArray(rawSegments)
    ? rawSegments.reduce((sum, entry) => {
        const segment = record(entry)
        return sum + countSpeechUnits(
          text(segment.exact_text || segment.exactText || segment.text || segment.content),
        )
      }, 0)
    : 0
  const rawTargetDuration = optionalNumber(
    source.target_duration
      ?? script.target_duration
      ?? source.total_duration
      ?? script.total_duration
      ?? source.estimated_duration_seconds,
  )
  const targetDuration = clampDuration(rawTargetDuration || Math.ceil(dialogueUnits / 4))
  const issues = Array.isArray(rawIssues)
    ? rawIssues.map((entry) => {
        const issue = record(entry)
        return {
          code: text(issue.code || issue.error_code) || undefined,
          message: text(issue.message || issue.text) || '这处内容需要检查。',
          severity: text(issue.severity) || undefined,
        }
      })
    : []
  const rawUpgradeValue = source.timeline_upgrade_error || script.timeline_upgrade_error
  const rawUpgradeError = record(rawUpgradeValue)
  const upgradeIssue = issues.find(issue => (
    Boolean(issue.code && timelineUpgradeIssueCodes.has(issue.code))
  ))
  const upgradeMessage = text(rawUpgradeError.message || rawUpgradeError.error || rawUpgradeValue)
    || upgradeIssue?.message
  const timelineUpgradeError = Object.keys(rawUpgradeError).length || text(rawUpgradeValue) || upgradeIssue
    ? {
        code: text(rawUpgradeError.error_code || rawUpgradeError.code) || upgradeIssue?.code,
        message: upgradeMessage || '这份旧稿的时间线需要重新保存后才能确认。',
        details: optionalRecord(rawUpgradeError.details),
      }
    : null
  return {
    id: source.id as string | number | undefined,
    revision: numberValue(source.revision || source.revision_number || source.id),
    parent_revision: source.parent_revision == null ? null : numberValue(source.parent_revision),
    status: text(source.status) || 'applied',
    title: text(source.title || script.title) || undefined,
    dialogue_segments: normalizeSegments(rawSegments, targetDuration),
    visual_brief: rawVisualBrief || undefined,
    visual_beats: normalizeVisualBeats(rawVisualBeats, targetDuration, rawVisualBrief),
    target_duration: targetDuration,
    total_duration: targetDuration,
    asset_requirements: Array.isArray(rawAssetRequirements)
      ? rawAssetRequirements.map(item => record(item))
      : Object.keys(record(rawAssetRequirements)).length
        ? record(rawAssetRequirements)
        : undefined,
    draft_hash: text(source.draft_hash) || undefined,
    facts_digest: text(source.facts_digest) || undefined,
    source: text(source.source) || undefined,
    change_summary: Array.isArray(source.change_summary)
      ? source.change_summary.map(item => text(item)).filter(Boolean)
      : text(source.change_summary || source.summary) || undefined,
    verified_facts: Array.isArray(source.verified_facts)
      ? source.verified_facts.map(item => text(item)).filter(Boolean)
      : undefined,
    validation_issues: issues.length ? issues : undefined,
    timeline_upgrade_error: timelineUpgradeError,
    estimated_duration_seconds: source.estimated_duration_seconds == null
      ? undefined
      : numberValue(source.estimated_duration_seconds),
    created_at: text(source.created_at) || undefined,
  }
}

function normalizeSession(value: unknown): CoCreateSession {
  const source = record(value)
  const id = source.id as string | number | undefined
  if (id == null || id === '') throw new Error('共创会话缺少编号，请重新进入。')
  return {
    id,
    state: text(source.state) || 'active',
    session_version: numberValue(source.session_version || source.version, 1),
    store_id: numberValue(source.store_id),
    offer_id: numberValue(source.offer_id),
    offer_version: numberValue(source.offer_version || source.expected_offer_version, 1),
    store_snapshot: optionalRecord(
      source.store_snapshot || source.store || record(source.locked_context).store,
    ) as CoCreateSession['store_snapshot'],
    offer_snapshot: optionalRecord(
      source.offer_snapshot || source.offer || record(source.locked_context).offer,
    ) as CoCreateSession['offer_snapshot'],
    context_digest: text(source.context_digest || source.facts_digest) || undefined,
    facts_digest: text(source.facts_digest || source.context_digest) || undefined,
    current_revision_id: source.current_revision_id as string | number | null | undefined,
    pending_revision_id: source.pending_revision_id as string | number | null | undefined,
    confirmed_revision_id: source.confirmed_revision_id as string | number | null | undefined,
    creation_run_id: source.creation_run_id as string | number | null | undefined,
    created_at: text(source.created_at) || undefined,
    updated_at: text(source.updated_at) || undefined,
    cancelled_at: text(source.cancelled_at) || null,
  }
}

function normalizeHandoff(value: unknown): CoCreateHandoff | null {
  const source = record(value)
  if (!Object.keys(source).length) return null
  return {
    stage: text(source.stage) || undefined,
    status: text(source.status) || undefined,
    message: text(source.message) || undefined,
    progress: source.progress == null ? undefined : numberValue(source.progress),
    missing_assets: Array.isArray(source.missing_assets)
      ? source.missing_assets.map(item => text(item)).filter(Boolean)
      : undefined,
    creation_run_id: source.creation_run_id as string | number | null | undefined,
    video_url: text(source.video_url) || undefined,
    error: text(source.error) || undefined,
  }
}

export function normalizeSessionSnapshot(value: unknown): CoCreateSessionSnapshot {
  const source = record(value)
  const sessionSource = source.session || source
  const sessionRecord = record(sessionSource)
  const responseOperation = normalizeChatOperation(
    source.operation || source.chat_operation || sessionRecord.chat_operation,
  )
  const activeChatOperation = normalizeChatOperation(
    source.active_chat_operation || sessionRecord.active_chat_operation,
  ) || (responseOperation && activeChatOperationStatuses.has(responseOperation.status)
    ? responseOperation
    : null)
  const latestChatOperation = normalizeChatOperation(
    source.latest_chat_operation || sessionRecord.latest_chat_operation,
  ) || responseOperation
  const revisionHistory = Array.isArray(source.revisions) ? source.revisions : []
  const currentRevisionRef = sessionRecord.current_revision_id ?? sessionRecord.current_revision
  const pendingRevisionRef = sessionRecord.pending_revision_id
  const rawDirectorPlan = source.director_plan || sessionRecord.director_plan
  const directorPlanRecord = record(rawDirectorPlan)
  const rawExecutionPlan = source.execution_plan
    || directorPlanRecord.execution_plan
    || sessionRecord.execution_plan
  const historyRevision = (reference: unknown) => revisionHistory.find((item) => {
    const entry = record(item)
    return String(entry.id ?? entry.revision ?? entry.revision_number) === String(reference ?? '')
  })
  return {
    session: normalizeSession(sessionSource),
    current_revision: normalizeRevision(
      source.current_revision
        || source.current_draft
        || historyRevision(currentRevisionRef)
        || sessionRecord.current_draft,
    ),
    pending_revision: normalizeRevision(
      source.pending_revision
        || source.pending_suggestion
        || historyRevision(pendingRevisionRef)
        || sessionRecord.pending_suggestion,
    ),
    confirmed_revision: normalizeRevision(
      source.confirmed_revision || sessionRecord.confirmed_revision,
    ),
    handoff: normalizeHandoff(
      source.handoff || source.creation_run || sessionRecord.handoff || sessionRecord.creation_run,
    ),
    director_plan: normalizeDirectorPlan(rawDirectorPlan),
    execution_plan: normalizeExecutionPlan(rawExecutionPlan),
    production_preparation: normalizeProductionPreparation(
      source.production_preparation
        || sessionRecord.production_preparation
        || source.preparation,
    ),
    production_progress: normalizeProductionProgress(source),
    active_chat_operation: activeChatOperation,
    latest_chat_operation: latestChatOperation,
  }
}

function normalizeDirectorPlanUpdate(value: unknown): CoCreateDirectorPlanUpdate {
  const source = record(value)
  const nestedSnapshot = record(source.snapshot)
  const session = record(source.session)
  const snapshot = Object.keys(nestedSnapshot).length
    ? normalizeSessionSnapshot(nestedSnapshot)
    : Object.keys(session).length
      ? normalizeSessionSnapshot(value)
      : null
  const rawDirectorPlan = source.director_plan || snapshot?.director_plan
  const directorPlanRecord = record(rawDirectorPlan)
  return {
    director_plan: normalizeDirectorPlan(rawDirectorPlan),
    execution_plan: normalizeExecutionPlan(
      snapshot?.execution_plan
        || source.execution_plan
        || directorPlanRecord.execution_plan
    ),
    production_preparation: normalizeProductionPreparation(
      snapshot?.production_preparation
        || source.production_preparation
        || source.preparation,
    ),
    snapshot,
  }
}

function normalizeMessage(value: unknown, index: number): CoCreateMessage {
  const source = record(value)
  const rawRole = text(source.role)
  const role: CoCreateMessage['role'] = rawRole === 'user' || rawRole === 'system' ? rawRole : 'assistant'
  return {
    id: source.id as string | number | undefined,
    client_message_id: text(source.client_message_id) || undefined,
    role,
    kind: text(source.kind) || 'message',
    content: text(source.content || source.message) || (index === 0 ? '我们从这条团购视频开始。' : ''),
    operation_status: text(source.operation_status || source.status) || undefined,
    operation_request_id: text(source.operation_request_id || source.request_id) || undefined,
    error_category: text(source.error_category) || undefined,
    error_code: text(source.error_code) || undefined,
    created_at: text(source.created_at) || undefined,
  }
}

export function normalizeMessagesPage(value: unknown): CoCreateMessagesPage {
  if (Array.isArray(value)) {
    return { items: value.map(normalizeMessage), next_cursor: null }
  }
  const source = record(value)
  const rawItems = Array.isArray(source.items)
    ? source.items
    : Array.isArray(source.messages)
      ? source.messages
      : []
  return {
    items: rawItems.map(normalizeMessage),
    next_cursor: source.next_cursor != null
      ? String(source.next_cursor)
      : source.cursor != null
        ? String(source.cursor)
        : null,
    has_more: source.has_more === true,
  }
}

export function normalizeMessageSubmission(
  value: unknown,
  context?: CoCreateMessageSubmissionContext,
): CoCreateMessageSubmission {
  const source = record(value)
  const snapshot = normalizeSessionSnapshot(value)
  const operation = normalizeChatOperation(
    source.operation
      || source.chat_operation
      || snapshot.active_chat_operation
      || snapshot.latest_chat_operation,
  ) || normalizeLegacySynchronousChatOperation(value, snapshot, context)
  if (!operation) throw new Error('AI 修改任务缺少编号，请重新发送。')
  const rawUserMessage = source.user_message
  return {
    ...snapshot,
    operation,
    user_message: rawUserMessage ? normalizeMessage(rawUserMessage, 0) : null,
    idempotent_replay: source.idempotent_replay === true,
  }
}

export async function createCoCreateSession(input: CreateCoCreateSessionInput) {
  return normalizeSessionSnapshot(await api<unknown>(endpoint, {
    method: 'POST',
    body: JSON.stringify(input),
  }))
}

export async function getCoCreateSession(sessionId: CoCreateSessionId) {
  return normalizeSessionSnapshot(await api<unknown>(`${endpoint}/${encodeURIComponent(sessionId)}`, {
    cache: 'no-store',
  }))
}

export async function getCoCreateMessages(sessionId: CoCreateSessionId, cursor?: string | null) {
  const search = new URLSearchParams({ limit: '100' })
  if (cursor) search.set('cursor', cursor)
  return normalizeMessagesPage(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/messages?${search.toString()}`,
    { cache: 'no-store' },
  ))
}

export async function sendCoCreateMessage(sessionId: CoCreateSessionId, input: SendCoCreateMessageInput) {
  return normalizeMessageSubmission(
    await api<unknown>(`${endpoint}/${encodeURIComponent(sessionId)}/messages`, {
      method: 'POST',
      body: JSON.stringify(input),
    }),
    {
      request_id: input.request_id,
      client_message_id: input.client_message_id,
    },
  )
}

export async function cancelCoCreateChatOperation(
  sessionId: CoCreateSessionId,
  operationRequestId: string,
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/chat-operations/${encodeURIComponent(operationRequestId)}/cancel`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    },
  ))
}

export async function retryCoCreateChatOperation(
  sessionId: CoCreateSessionId,
  operationRequestId: string,
  requestId: string,
) {
  return normalizeMessageSubmission(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/chat-operations/${encodeURIComponent(operationRequestId)}/retry`,
    {
      method: 'POST',
      body: JSON.stringify({ request_id: requestId }),
    },
  ))
}

export async function saveCoCreateDraft(sessionId: CoCreateSessionId, input: SaveCoCreateDraftInput) {
  return normalizeSessionSnapshot(await api<unknown>(`${endpoint}/${encodeURIComponent(sessionId)}/draft`, {
    method: 'PUT',
    body: JSON.stringify(input),
  }))
}

export async function savePendingCoCreateDraft(
  sessionId: CoCreateSessionId,
  revision: string | number,
  input: SavePendingCoCreateDraftInput,
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/revisions/${encodeURIComponent(revision)}/draft`,
    { method: 'PUT', body: JSON.stringify(input) },
  ))
}

export async function discardPendingCoCreateDraft(
  sessionId: CoCreateSessionId,
  revision: string | number,
  input: DiscardPendingCoCreateDraftInput,
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/revisions/${encodeURIComponent(revision)}/discard`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function applyCoCreateRevision(
  sessionId: CoCreateSessionId,
  revision: string | number,
  input: ApplyCoCreateRevisionInput,
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/revisions/${encodeURIComponent(revision)}/apply`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function confirmCoCreateScript(
  sessionId: CoCreateSessionId,
  input: ConfirmCoCreateScriptInput,
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/confirm-script`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function quoteCoCreateProduction(
  sessionId: CoCreateSessionId,
  input: QuoteCoCreateProductionInput,
) {
  const response = await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/production/quote`,
    { method: 'POST', body: JSON.stringify(input) },
  )
  const source = record(response)
  const quote = normalizeProductionQuote(
    source.quote || source.production_quote || response,
    source.selection || source.material_selection,
  )
  if (!quote) throw new Error('服务端没有返回可确认的费用，请重新检查素材。')
  return quote
}

export async function arrangeCoCreateMaterials(
  sessionId: CoCreateSessionId,
  input: ArrangeCoCreateMaterialsInput,
) {
  const response = await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/production/arrange`,
    { method: 'POST', body: JSON.stringify(input) },
  )
  const source = record(response)
  const preparation = normalizeProductionPreparation(
    source.production_preparation || source.preparation || response,
  )
  if (!preparation) throw new Error('智能场景推荐没有返回完整结果，已保留系统推荐。')
  return preparation
}

export async function reopenCoCreateProduction(
  sessionId: CoCreateSessionId,
  input: { request_id: string; session_version: number },
) {
  return normalizeSessionSnapshot(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/production/reopen`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function replanCoCreateDirectorPlan(
  sessionId: CoCreateSessionId,
  input: ReplanCoCreateDirectorPlanInput,
) {
  return normalizeDirectorPlanUpdate(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/director-plan/replan`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function confirmCoCreateDirectorPlan(
  sessionId: CoCreateSessionId,
  input: ConfirmCoCreateDirectorPlanInput,
) {
  return normalizeDirectorPlanUpdate(await api<unknown>(
    `${endpoint}/${encodeURIComponent(sessionId)}/director-plan/confirm`,
    { method: 'POST', body: JSON.stringify(input) },
  ))
}

export async function cancelCoCreateSession(sessionId: CoCreateSessionId, requestId: string) {
  return normalizeSessionSnapshot(await api<unknown>(`${endpoint}/${encodeURIComponent(sessionId)}/cancel`, {
    method: 'POST',
    body: JSON.stringify({ request_id: requestId }),
  }))
}
