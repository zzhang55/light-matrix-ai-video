import type {
  CreationAssetBinding,
  CreationAssetKind,
  CreationAssetPlanSnapshot,
  CreationContentMode,
  CreationDialogueSegment,
  CreationMode,
  CreationOfferSummary,
  CreationPlatform,
  CreationReadiness,
  CreationReadinessCheck,
  CreationRequiredAction,
  CreationRoleReferenceSnapshot,
  CreationRoleReferenceSpec,
  CreationRun,
  CreationScriptCandidate,
  CreationScriptAssetNeed,
  CreationScriptEditState,
  CreationScriptShot,
  CreationScriptSlot,
  CreationScriptSlotStatus,
  CreationStepDetail,
  CreationVisualBeat,
} from './types'

type UnknownRecord = Record<string, unknown>

const stageLabels = [
  '理解需求',
  '生成 3 个脚本',
  '选择一条脚本',
  '匹配真实门店素材',
  '生成视频画面',
  '生成 15 秒成片',
  '检查并交付',
]

const record = (value: unknown): UnknownRecord => (
  value && typeof value === 'object' && !Array.isArray(value)
    ? value as UnknownRecord
    : {}
)

const firstDefined = (...values: unknown[]) => values.find(value => value !== undefined && value !== null)

const text = (...values: unknown[]) => {
  const value = firstDefined(...values)
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

const finiteNumber = (...values: unknown[]) => {
  const value = firstDefined(...values)
  if (value === '' || value === undefined || value === null) return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

const flag = (value: unknown, fallback = false) => {
  if (typeof value === 'boolean') return value
  if (value === 1 || value === '1' || value === 'true') return true
  if (value === 0 || value === '0' || value === 'false') return false
  return fallback
}

const list = (value: unknown): unknown[] => Array.isArray(value) ? value : []

const textList = (value: unknown): string[] => {
  if (Array.isArray(value)) {
    return value
      .map(item => text(
        record(item).text,
        record(item).caption,
        record(item).label,
        item,
      ).trim())
      .filter(Boolean)
  }
  if (typeof value !== 'string') return []
  return value
    .split(/\n+|[；;]\s*|\s*[｜|]\s*/)
    .map(item => item.replace(/^\s*\d+[.、)]\s*/, '').trim())
    .filter(Boolean)
}

function platform(value: unknown): CreationPlatform {
  return value === 'meituan' ? 'meituan' : 'douyin'
}

function mode(value: unknown): CreationMode {
  return value === 'scripts_first' ? 'scripts_first' : 'direct_video'
}

function contentMode(value: unknown): CreationContentMode {
  if (value === 'boss_talk' || value === 'ai_micro_story') return value
  return 'auto'
}

export function normalizeRequiredAction(value: unknown, fallback: UnknownRecord = {}): CreationRequiredAction | null {
  if (!value && !Object.keys(fallback).length) return null
  const source: UnknownRecord = typeof value === 'string'
    ? value.startsWith('/') ? { path: value } : { code: value }
    : { ...fallback, ...record(value) }
  const code = text(source.code, source.type, source.action, source.key, fallback.code)
  const path = text(source.path, source.href, source.action_path, source.route, fallback.path)
    || ''
  const message = text(source.message, source.detail, source.reason, fallback.message)
  const label = text(source.label, source.action_label, source.button_label, fallback.label)
  if (!code && !path && !message && !label) return null
  return {
    code,
    path,
    message,
    label: label || actionLabel(code, path),
    stage: text(source.stage, source.confirmation_stage, fallback.stage),
    coinCost: finiteNumber(source.coin_cost, source.cost, fallback.coin_cost),
  }
}

function actionLabel(code: string, path: string) {
  const source = `${code} ${path}`.toLowerCase()
  if (/asset|scene|material|素材|场景/.test(source)) return '去补充门店素材'
  if (/offer|deal|团购|项目/.test(source)) return '去设置团购'
  if (/store|profile|门店/.test(source)) return '去完善门店资料'
  if (/bill|balance|coin|充值|余额/.test(source)) return '查看光影点'
  if (/edit.*material|script.*material|修改素材|确认信息/.test(source)) return '返回确认信息'
  if (/script|脚本/.test(source)) return '去选择脚本'
  if (/retry|重试/.test(source)) return '重新尝试'
  return '立即处理'
}

function normalizeOffer(value: unknown): CreationOfferSummary | null {
  const source = record(value)
  const id = finiteNumber(source.id, source.offer_id)
  const name = text(source.name, source.title, source.offer_name)
  if (id === null && !name) return null
  const rawPlatforms = list(firstDefined(source.platforms, source.platform))
  return {
    id,
    name: name || '默认团购',
    dealPrice: text(source.deal_price, source.price, source.sale_price),
    duration: text(source.service_duration, source.duration),
    platforms: rawPlatforms.length
      ? rawPlatforms.map(platform)
      : [platform(source.platform)],
  }
}

function normalizeAssetKind(value: unknown): CreationAssetKind | null {
  const key = text(value).trim().toLowerCase()
  if (['person', 'character', 'human', '人物'].includes(key)) return 'person'
  if (['scene', 'environment', 'space', '场景'].includes(key)) return 'scene'
  if (['product', 'equipment', 'item', '产品', '仪器'].includes(key)) return 'product'
  return null
}

function normalizeAssetPlan(value: unknown): CreationAssetPlanSnapshot | null {
  const source = record(value)
  const nestedRequirements = record(source.asset_requirements)
  const rawRequirements = list(firstDefined(
    source.requirements,
    nestedRequirements.requirements,
  ))
  const requirements = rawRequirements
    .map((value, index) => {
      const item = record(value)
      const rawKinds = Array.isArray(item.allowed_asset_kinds)
        ? item.allowed_asset_kinds
        : [firstDefined(item.allowed_asset_kind, item.asset_kind, item.kind)]
      const allowedAssetKinds = Array.from(new Set(
        rawKinds
          .map(normalizeAssetKind)
          .filter((kind): kind is CreationAssetKind => Boolean(kind)),
      ))
      const requirementId = text(item.requirement_id, item.id, item.key).trim()
        || `material-${index + 1}`
      if (!allowedAssetKinds.length) return null
      return {
        requirementId,
        label: text(item.label, item.name, item.title).trim() || `参考素材 ${index + 1}`,
        purpose: text(item.purpose, item.description, item.reason).trim(),
        allowedAssetKinds,
        evidenceAssetIds: Array.from(new Set(
          list(item.evidence_asset_ids)
            .map(value => finiteNumber(value))
            .filter((assetId): assetId is number => Boolean(assetId && assetId > 0)),
        )),
        count: Math.max(1, Math.round(finiteNumber(item.count, item.quantity) ?? 1)),
        required: flag(item.required, true),
      }
    })
    .filter((item): item is CreationAssetPlanSnapshot['requirements'][number] => Boolean(item))
  if (!requirements.length) return null
  return {
    generationMode: text(source.generation_mode, source.generationMode),
    selectionGuidance: text(
      source.selection_guidance,
      nestedRequirements.selection_guidance,
    ),
    requirements,
  }
}

function normalizeAssetBindings(value: unknown): CreationAssetBinding[] {
  const source = record(value)
  const rows = Array.isArray(value)
    ? value
    : list(firstDefined(
        source.bindings,
        source.items,
        source.ordered_references,
        source.references,
      ))
  return rows.flatMap((value) => {
    const item = record(value)
    const requirementId = text(item.requirement_id, item.requirementId).trim()
    if (!requirementId) return []
    const rawIds = Array.isArray(item.asset_ids)
      ? item.asset_ids
      : [firstDefined(item.asset_id, item.assetId)]
    return rawIds
      .map(assetId => finiteNumber(assetId))
      .filter((assetId): assetId is number => assetId !== null && assetId > 0)
      .map(assetId => ({ requirementId, assetId }))
  })
}

function normalizeRoleReferenceSpecs(value: unknown): CreationRoleReferenceSpec[] {
  return list(value).slice(0, 2).flatMap((value) => {
    const source = record(value)
    const roleId = text(source.role_id, source.roleId).trim()
    if (!roleId) return []
    return [{
      roleId,
      roleLabel: text(source.role_label, source.roleLabel).trim() || roleId,
      speakerRoles: textList(firstDefined(source.speaker_roles, source.speakerRoles)),
      dialogueSegmentIds: textList(firstDefined(
        source.dialogue_segment_ids,
        source.dialogueSegmentIds,
      )),
      visibleOnScreen: flag(firstDefined(
        source.visible_on_screen,
        source.visibleOnScreen,
      )),
    }]
  })
}

function normalizeRoleReferences(value: unknown): CreationRoleReferenceSnapshot[] {
  const source = record(value)
  return list(firstDefined(source.roles, value)).slice(0, 2).flatMap((value) => {
    const item = record(value)
    const roleId = text(item.role_id, item.roleId).trim()
    if (!roleId) return []
    const voice = record(firstDefined(item.voice_reference, item.voiceReference))
    const voiceId = finiteNumber(voice.id)
    const voiceName = text(voice.name).trim()
    const voiceReference = voiceId !== null || voiceName ? {
      id: voiceId ?? undefined,
      name: voiceName || '参考声音',
      mimeType: text(voice.mime_type, voice.mimeType),
      sizeBytes: finiteNumber(voice.size_bytes, voice.sizeBytes) ?? 0,
      playbackUrl: text(voice.playback_url, voice.playbackUrl),
      consentConfirmed: flag(firstDefined(
        voice.consent_confirmed,
        voice.consentConfirmed,
      )),
      modelDelivery: text(voice.model_delivery, voice.modelDelivery),
      deliveryNote: text(voice.delivery_note, voice.deliveryNote),
    } : null
    return [{
      roleId,
      roleLabel: text(item.role_label, item.roleLabel).trim() || roleId,
      speakerRoles: textList(firstDefined(item.speaker_roles, item.speakerRoles)),
      dialogueSegmentIds: textList(firstDefined(
        item.dialogue_segment_ids,
        item.dialogueSegmentIds,
      )),
      visibleOnScreen: flag(firstDefined(
        item.visible_on_screen,
        item.visibleOnScreen,
      )),
      personAssetId: finiteNumber(item.person_asset_id, item.personAssetId),
      personMode: text(item.person_mode, item.personMode) === 'reference'
        ? 'reference'
        : 'generated',
      voiceMode: voiceReference ? 'reference' : 'generated',
      voiceReference,
    } satisfies CreationRoleReferenceSnapshot]
  })
}

function unwrapReadiness(raw: unknown): UnknownRecord {
  const root = record(raw)
  const data = record(root.data)
  return record(firstDefined(root.readiness, data.readiness, root.data, raw))
}

function normalizeCheck(value: unknown, index: number): CreationReadinessCheck {
  if (typeof value === 'string') {
    return {
      key: `missing-${index}`,
      label: value,
      ready: false,
      blocking: true,
      message: value,
      action: normalizeRequiredAction('', { message: value }),
    }
  }
  const source = record(value)
  const explicitReady = firstDefined(source.ready, source.is_ready, source.passed, source.ok)
  const status = text(source.status).toLowerCase()
  const key = text(source.key, source.code, source.type) || `check-${index}`
  const ready = explicitReady !== undefined
    ? flag(explicitReady)
    : ['ready', 'passed', 'ok', 'complete', 'completed'].includes(status)
  const label = text(source.label, source.name, source.title)
    || ({
      store: '门店资料',
      offer: '主推团购',
      scenes: '真实门店场景',
      presenter: '老板人设与授权',
      video_provider: '视频生成服务',
      balance: '光影点余额',
    } as Record<string, string>)[key]
    || key
  const message = text(source.message, source.detail, source.reason, source.description)
  return {
    key,
    label,
    ready,
    blocking: flag(source.blocking, true),
    message,
    action: normalizeRequiredAction(
      firstDefined(source.required_action, source.action),
      {
        code: firstDefined(source.action_code, source.key),
        path: firstDefined(source.action_path, source.path),
        label: source.action_label,
        message,
      },
    ),
  }
}

export function normalizeReadiness(raw: unknown): CreationReadiness {
  const source = unwrapReadiness(raw)
  const rawChecks = list(firstDefined(source.checks, source.items, source.requirements))
  const rawMissing = list(firstDefined(source.missing, source.missing_items, source.blockers))
  const checks = rawChecks.length
    ? rawChecks.map(normalizeCheck)
    : rawMissing.map(normalizeCheck)
  const explicitReady = firstDefined(source.ready, source.is_ready, source.can_create, source.can_generate)
  const requiredAction = normalizeRequiredAction(
    firstDefined(source.required_action, source.next_action),
    {
      code: source.action_code,
      path: source.action_path,
      label: source.action_label,
      message: source.message,
    },
  )
  return {
    ready: explicitReady !== undefined
      ? flag(explicitReady)
      : checks.length > 0 && checks.every(check => check.ready),
    estimatedCoinCost: finiteNumber(
      source.estimated_coin_cost,
      source.video_coin_cost,
      source.coin_cost,
      source.estimated_cost,
    ),
    maxVideoCoinCost: finiteNumber(
      source.max_video_coin_cost,
      source.max_coin_cost,
      source.video_coin_cost,
      source.estimated_coin_cost,
    ),
    defaultPlatform: platform(firstDefined(source.default_platform, source.platform)),
    defaultOfferId: finiteNumber(
      source.default_offer_id,
      record(source.default_offer).id,
      record(source.offer).id,
    ),
    defaultOffer: normalizeOffer(firstDefined(source.default_offer, source.offer)),
    recommendedContentMode: contentMode(
      firstDefined(
        source.recommended_content_mode,
        source.default_content_mode,
        source.recommended_template,
        source.content_mode,
      ),
    ),
    checks,
    requiredAction,
  }
}

function unwrapRun(raw: unknown): UnknownRecord {
  if (Array.isArray(raw)) return record(raw[0])
  const root = record(raw)
  const rootItems = list(firstDefined(root.items, root.runs, root.creation_runs))
  if (rootItems.length) return record(rootItems[0])
  const data = root.data
  if (Array.isArray(data)) return record(data[0])
  const dataRecord = record(data)
  const dataItems = list(firstDefined(dataRecord.items, dataRecord.runs, dataRecord.creation_runs))
  if (dataItems.length) return record(dataItems[0])
  return record(firstDefined(
    root.creation_run,
    root.run,
    root.active_run,
    dataRecord.creation_run,
    dataRecord.run,
    dataRecord.active_run,
    root.data,
    raw,
  ))
}

function normalizeShot(value: unknown, index: number): CreationScriptShot {
  const source = record(value)
  return {
    order: finiteNumber(source.order, source.shot_order, source.index) ?? index + 1,
    duration: finiteNumber(source.duration, source.duration_seconds, source.seconds),
    dialogue: text(source.dialogue, source.voiceover, source.line, source.caption),
    visual: text(source.visual, source.image_prompt, source.scene, source.action, source.description),
    subtitle: text(source.subtitle, source.caption, source.on_screen_text),
    action: text(source.character_action, source.task_action, source.action),
    camera: text(source.camera_plan, source.camera, source.camera_movement),
    performance: text(source.performance_note, source.performance, source.direction_note),
  }
}

function normalizeDialogueSegments(value: unknown): CreationDialogueSegment[] {
  return list(value).flatMap((value, index) => {
    const source = record(value)
    const exactText = text(
      source.exact_text,
      source.exactText,
      source.text,
      source.dialogue,
      source.line,
    )
    const segmentId = text(
      source.segment_id,
      source.segmentId,
      source.id,
    ).trim() || `dialogue-${index + 1}`
    if (!exactText && !segmentId) return []
    return [{
      segmentId,
      speakerRole: text(
        source.speaker_role,
        source.speakerRole,
        source.speaker,
        source.role,
      ),
      visibility: text(source.visibility, source.voice_mode, source.voiceMode),
      delivery: text(
        source.delivery,
        source.emotion,
        source.performance,
        source.tone,
      ),
      exactText,
    }]
  })
}

function normalizeVisualBeats(value: unknown): CreationVisualBeat[] {
  return list(value).flatMap((value, index) => {
    const source = record(value)
    const visual = text(source.visual, source.description, source.scene)
    const action = text(source.primary_action, source.action, source.character_action)
    if (!visual && !action) return []
    return [{
      id: text(source.beat_id, source.id).trim() || `beat-${index + 1}`,
      start: finiteNumber(source.start_seconds, source.start, source.start_at),
      end: finiteNumber(source.end_seconds, source.end, source.end_at),
      role: text(source.narrative_role, source.role, source.purpose),
      visual,
      action,
      camera: text(source.camera, source.camera_plan, source.movement),
    }]
  })
}

function normalizeScriptAssetNeeds(value: unknown): CreationScriptAssetNeed[] {
  return list(value).flatMap((value, index) => {
    const source = record(value)
    const kinds = textList(firstDefined(
      source.allowed_asset_kinds,
      source.asset_kinds,
      source.kinds,
    )).filter((kind): kind is CreationAssetKind => (
      kind === 'person' || kind === 'scene' || kind === 'product'
    ))
    const label = text(source.label, source.name)
    if (!label && !kinds.length) return []
    return [{
      id: text(source.requirement_id, source.id).trim() || `asset-${index + 1}`,
      label: label || '参考图片',
      purpose: text(source.purpose, source.description),
      kinds,
      count: Math.max(1, Math.round(finiteNumber(source.count) ?? 1)),
      required: flag(source.required, false),
    }]
  })
}

function mergeDialogueSegments(
  value: unknown,
  originalSegments: CreationDialogueSegment[],
) {
  const normalized = normalizeDialogueSegments(value)
  if (!normalized.length) return null
  return normalized.map((segment) => {
    const original = originalSegments.find(
      item => item.segmentId === segment.segmentId,
    )
    return {
      ...original,
      ...segment,
      speakerRole: segment.speakerRole || original?.speakerRole || '',
      visibility: segment.visibility || original?.visibility || '',
      delivery: segment.delivery || original?.delivery || '',
    }
  })
}

function normalizeScript(
  value: unknown,
  index: number,
  selectedId: string,
  selectedIndex: number | null,
  recommendedIndex: number | null,
  forcedIndex: number | null = null,
) {
  const candidate = record(value)
  const result = record(firstDefined(candidate.result, candidate.idea, candidate.script))
  const source = Object.keys(result).length ? { ...candidate, ...result } : candidate
  const scriptJson = record(firstDefined(source.script_json, source.script, source.content))
  const delivery = record(firstDefined(scriptJson.delivery_v2, source.delivery_v2))
  const creative = record(firstDefined(scriptJson.creative, source.creative))
  const postprocess = record(firstDefined(scriptJson.postprocess, source.postprocess))
  const compliance = record(firstDefined(scriptJson.compliance, source.compliance))
  const production = record(firstDefined(scriptJson.production, source.production))
  const rawShots = list(firstDefined(delivery.shots, scriptJson.shots, source.shots, source.storyboard))
  const shots = rawShots.map(normalizeShot)
  const dialogueSegments = normalizeDialogueSegments(firstDefined(
    scriptJson.dialogue_segments,
    delivery.dialogue_segments,
    source.dialogue_segments,
  ))
  const visualBeats = normalizeVisualBeats(firstDefined(
    scriptJson.visual_beats,
    delivery.visual_beats,
    source.visual_beats,
  ))
  const rawAssetPlan = record(firstDefined(
    scriptJson.asset_requirements,
    delivery.asset_requirements,
    source.asset_requirements,
  ))
  const assetNeeds = normalizeScriptAssetNeeds(rawAssetPlan.requirements)
  const displayOrder = finiteNumber(source.display_order)
  const explicitIndex = finiteNumber(source.script_index, source.idea_index, source.index)
  const normalizedIndex = forcedIndex !== null
    ? forcedIndex
    : displayOrder !== null
      ? Math.max(0, displayOrder >= 1 && displayOrder <= 5 ? displayOrder - 1 : displayOrder)
      : explicitIndex === null ? index : Math.max(0, explicitIndex)
  const id = text(source.candidate_id, source.script_id, source.id, source.route_id) || `script-${normalizedIndex + 1}`
  const scriptText = text(
    delivery.full_dialogue,
    scriptJson.full_dialogue,
    scriptJson.script_text,
    source.script_text,
    source.voiceover,
    source.narration,
    postprocess.caption_text,
  ) || dialogueSegments.map(segment => segment.exactText).filter(Boolean).join('\n')
    || shots.map(shot => shot.dialogue).filter(Boolean).join(' ')
  const subtitleCues = [
    ...textList(firstDefined(
      postprocess.subtitle_cues,
      postprocess.caption_cues,
      delivery.subtitle_beats,
      delivery.subtitle_cues,
      scriptJson.subtitle_cues,
      source.subtitle_cues,
    )),
    ...shots.map(shot => shot.subtitle).filter(Boolean),
  ]
  if (!subtitleCues.length) {
    subtitleCues.push(...textList(postprocess.caption_text))
  }
  const riskNotes = Array.from(new Set([
    ...textList(delivery.risk_notes),
    ...textList(scriptJson.risk_notes),
    ...textList(source.risk_notes),
    ...textList(postprocess.risk_points),
    ...textList(compliance.risk_points),
    ...textList(compliance.notes),
  ]))
  const materialSuggestions = Array.from(new Set([
    ...textList(delivery.material_suggestions),
    ...textList(scriptJson.material_suggestions),
    ...textList(source.material_suggestions),
    ...textList(source.required_assets),
    ...textList(production.material_suggestions),
    ...textList(production.required_assets),
  ])).map(item => ({
    scene: '门头、包间或服务过程等真实门店照片',
    person: '已获授权的老板或店长照片',
    product: '项目用品或团购相关实物照片',
  }[item] || item))
  const factsUsed = textList(firstDefined(
    delivery.facts_used,
    scriptJson.selling_points,
    source.facts_used,
    source.selling_points,
  ))
  const missingFacts = textList(firstDefined(
    delivery.missing_facts,
    scriptJson.missing_facts,
    source.missing_facts,
  ))
  const factNotes = textList(firstDefined(
    delivery.fact_notes,
    scriptJson.fact_notes,
    source.fact_notes,
  ))
  const bgm = record(firstDefined(delivery.bgm, scriptJson.bgm))
  return {
    id,
    index: normalizedIndex,
    title: text(delivery.title, source.title, creative.title, source.name) || `脚本 ${normalizedIndex + 1}`,
    direction: text(
      delivery.direction_label,
      source.direction_type,
      source.direction,
      creative.device,
      creative.concept,
    ),
    hook: text(
      delivery.opening_hook,
      source.first_hook,
      source.hook,
      creative.visual_hook,
      creative.tagline,
    ),
    scriptText,
    targetAudience: text(
      delivery.target_audience,
      source.target_audience,
      source.audience,
      scriptJson.target_audience,
    ),
    coreSellingPoint: text(
      delivery.core_selling_point,
      source.core_selling_point,
      source.selling_point,
      scriptJson.single_minded_proposition,
      record(scriptJson.strategy).single_minded_proposition,
    ),
    whyItWorks: text(delivery.why_it_works, source.why_this_works, source.reason, creative.concept),
    subtitleCues: Array.from(new Set(subtitleCues)),
    musicMood: text(bgm.mood, delivery.bgm_mood, postprocess.music_mood, source.music_mood, source.bgm),
    musicInstruction: text(bgm.instruction, delivery.bgm_instruction, postprocess.music_instruction),
    cta: text(delivery.cta, postprocess.cta, source.cta, source.default_cta),
    materialSuggestions,
    factsUsed,
    missingFacts,
    factNotes,
    riskNotes,
    duration: finiteNumber(
      delivery.duration_seconds,
      scriptJson.duration,
      source.duration,
      source.video_duration,
    ),
    score: finiteNumber(source.score, source.rank_score, source.quality_score),
    selected: flag(source.selected, false)
      || Boolean(selectedId && selectedId === id)
      || selectedIndex === normalizedIndex,
    recommended: flag(source.recommended, false)
      || recommendedIndex === normalizedIndex,
    status: text(source.status, candidate.status) || 'ready',
    dialogueSegments,
    shots,
    visualBrief: text(
      scriptJson.source_visual_requirements,
      source.source_visual_requirements,
      source.visual_hook,
      creative.visual_hook,
    ),
    peoplePlan: textList(firstDefined(
      scriptJson.people_plan,
      source.people_plan,
    )),
    scenePlan: textList(firstDefined(
      scriptJson.scene_plan,
      source.scene_plan,
    )),
    visualBeats,
    assetNeeds,
    selectionGuidance: text(
      rawAssetPlan.selection_guidance,
      source.selection_guidance,
    ),
    noSubtitles: flag(
      record(scriptJson.production).no_subtitles,
      record(scriptJson.postprocess).subtitles === false,
    ),
  } satisfies CreationScriptCandidate
}

function normalizeScriptEdit(
  value: unknown,
  fallbackScript: CreationScriptCandidate | undefined,
  selectionConfirmed: boolean,
): CreationScriptEditState | null {
  const source = record(value)
  // A recommended script is not an editable selection. The backend only
  // provides script_edit after the merchant explicitly chooses a candidate;
  // synthesizing it from the recommendation creates an editor without the
  // required source hash and traps the page in an unrecoverable error state.
  if (!Object.keys(source).length) return null
  const candidateId = text(
    source.candidate_id,
    source.candidateId,
    source.script_id,
    fallbackScript?.id,
  ).trim()
  const sourceHash = text(
    source.source_hash,
    source.sourceHash,
    source.original_hash,
    source.base_snapshot_hash,
  ).trim()
  const scriptIndex = Math.max(0, Math.round(finiteNumber(
    source.script_index,
    source.scriptIndex,
    source.index,
    source.selected_script_index,
    fallbackScript?.index,
  ) ?? 0))
  const originalScript = record(firstDefined(
    source.original_script,
    source.source_script,
    source.original,
  ))
  let originalSegments = normalizeDialogueSegments(firstDefined(
    source.original_dialogue_segments,
    source.originalSegments,
    source.source_dialogue_segments,
    source.dialogue_segments,
    source.segments,
    originalScript.dialogue_segments,
    fallbackScript?.dialogueSegments,
  ))
  if (!originalSegments.length && fallbackScript?.dialogueSegments.length) {
    originalSegments = fallbackScript.dialogueSegments
  }
  const finalScript = record(firstDefined(
    source.final_script,
    source.selected_script,
    source.final,
  ))
  const finalSegments = mergeDialogueSegments(firstDefined(
    source.final_dialogue_segments,
    source.finalSegments,
    source.draft_dialogue_segments,
    source.edited_dialogue_segments,
    finalScript.dialogue_segments,
  ), originalSegments)
  const roughStoryboard = normalizeVisualBeats(firstDefined(
    source.rough_storyboard,
    source.roughStoryboard,
    source.visual_beats,
    originalScript.visual_beats,
    fallbackScript?.visualBeats,
  ))
  const originalVisualBrief = text(
    source.original_visual_brief,
    source.originalVisualBrief,
    source.visual_brief,
    source.visualBrief,
    fallbackScript?.shots.map(shot => shot.visual).filter(Boolean).join('；'),
  ).trim() || '以真实门店场景为主，画面随口播自然推进'
  const normalizedFinalVisualBrief = text(
    source.final_visual_brief,
    source.finalVisualBrief,
    record(firstDefined(source.final_script, source.selected_script)).source_visual_requirements,
  ).trim()
  const rawState = text(source.state, source.status).trim().toLowerCase()
  const state = (
    selectionConfirmed
    || ['confirmed', 'final', 'locked', 'complete', 'completed'].includes(rawState)
  ) ? 'confirmed' : 'draft'
  return {
    state,
    candidateId,
    scriptIndex,
    sourceHash,
    originalSegments,
    finalSegments,
    roughStoryboard,
    originalVisualBrief,
    finalVisualBrief: normalizedFinalVisualBrief || null,
  }
}

function scriptSlotStatus(value: unknown, hasScript: boolean): CreationScriptSlotStatus {
  const status = text(value).trim().toLowerCase()
  if (['ready', 'ready_ai', 'valid', 'complete', 'completed', 'success', 'succeeded'].includes(status)) {
    return hasScript ? 'ready' : 'generating'
  }
  if (['failed', 'failure', 'rejected', 'invalid', 'error', 'ready_fallback'].includes(status)) {
    return 'failed'
  }
  if (['ignored', 'skipped', 'stopped_after_selection'].includes(status)) {
    return 'skipped'
  }
  if (['generating', 'validating', 'retrying', 'running', 'in_progress', 'processing'].includes(status)) {
    return 'generating'
  }
  if (['queued', 'pending', 'created', 'waiting'].includes(status)) return 'queued'
  return hasScript ? 'ready' : 'queued'
}

function slotIndexFor(
  source: UnknownRecord,
  position: number,
  sourceIsZeroBased: boolean,
) {
  const explicit = finiteNumber(
    source.slot_index,
    source.display_order,
    source.order,
    source.script_index,
    source.index,
  )
  if (explicit === null) return Math.max(0, Math.min(4, position))
  const normalized = sourceIsZeroBased ? explicit : explicit - 1
  return Math.max(0, Math.min(4, Math.round(normalized)))
}

function emptyScriptSlot(
  index: number,
  status: CreationScriptSlotStatus,
  failureMessage = '',
): CreationScriptSlot {
  return {
    candidateId: '',
    index,
    direction: '',
    routeId: '',
    status,
    script: null,
    failureCategory: '',
    failureMessage,
    retryable: false,
    attemptCount: 0,
  }
}

function normalizeScriptSlots({
  value,
  fallbackScripts,
  minimumSlotCount,
  selectedId,
  selectedIndex,
  recommendedIndex,
  runStatus,
  runError,
}: {
  value: unknown
  fallbackScripts: CreationScriptCandidate[]
  minimumSlotCount: number
  selectedId: string
  selectedIndex: number | null
  recommendedIndex: number | null
  runStatus: string
  runError: string
}): CreationScriptSlot[] {
  const rows = list(value)
  const explicitIndices = rows
    .map((value) => {
      const source = record(value)
      return finiteNumber(
        source.slot_index,
        source.display_order,
        source.order,
        source.script_index,
        source.index,
      )
    })
    .filter((index): index is number => index !== null)
  const sourceIsZeroBased = explicitIndices.includes(0)
  const slotCount = Math.max(rows.length, fallbackScripts.length, minimumSlotCount)
  const slots = Array.from({ length: slotCount }, (_, index) => emptyScriptSlot(index, 'queued'))

  fallbackScripts.forEach((script) => {
    if (script.index < 0 || script.index >= slotCount) return
    slots[script.index] = {
      candidateId: script.id,
      index: script.index,
      direction: script.direction,
      routeId: '',
      status: scriptSlotStatus(script.status, Boolean(script.scriptText.trim())),
      script,
      failureCategory: '',
      failureMessage: '',
      retryable: false,
      attemptCount: 0,
    }
  })

  rows.forEach((value, position) => {
    const candidate = record(value)
    const index = slotIndexFor(candidate, position, sourceIsZeroBased)
    const result = firstDefined(
      candidate.result,
      candidate.script,
      candidate.idea,
      candidate.candidate,
    )
    const hasResult = Object.keys(record(result)).length > 0
    const script = hasResult
      ? normalizeScript(
          candidate,
          index,
          selectedId,
          selectedIndex,
          recommendedIndex,
          index,
        )
      : slots[index].script
    const status = scriptSlotStatus(
      firstDefined(candidate.status, record(result).status, script?.status),
      Boolean(script?.scriptText.trim()),
    )
    const failureCategory = text(
      candidate.failure_category,
      candidate.error_code,
      record(candidate.error).code,
    )
    const failureMessage = text(
      candidate.failure_message,
      candidate.error_message,
      record(candidate.error).message,
      candidate.reason,
      candidate.warning,
    ).trim()
    slots[index] = {
      candidateId: text(
        candidate.candidate_id,
        candidate.script_id,
        candidate.id,
        script?.id,
      ),
      index,
      direction: text(
        candidate.direction_type,
        candidate.direction,
        script?.direction,
      ),
      routeId: text(candidate.route_id, candidate.routeId),
      status,
      script,
      failureCategory,
      failureMessage: status === 'failed'
        ? failureMessage || '这条脚本没有通过内容检查。'
        : '',
      retryable: status === 'failed'
        ? flag(candidate.retryable, true)
        : false,
      attemptCount: Math.max(0, Math.round(finiteNumber(
        candidate.attempt_count,
        candidate.attempt,
        candidate.retry_count,
      ) ?? 0)),
    }
  })

  if (!rows.length) {
    const statusKey = runStatus.toLowerCase()
    const runFailed = isCreationRunFailedStatus(statusKey)
    const runReady = [
      'scripts_ready',
      'awaiting_script_selection',
      'ready_for_selection',
      'awaiting_selection',
    ].includes(statusKey)
    slots.forEach((slot, index) => {
      if (slot.script) return
      if (runFailed || runReady) {
        slots[index] = emptyScriptSlot(
          index,
          'failed',
          runError || '这条脚本没有完整生成，请重写这一条。',
        )
      }
    })
  }

  return slots
}

function stageIndexFor(stage: string, status: string, explicit: number | null) {
  if (explicit !== null) {
    if (explicit === 0) return 0
    if (explicit >= 1 && explicit <= 7) return explicit - 1
    if (explicit > 7) return 6
  }
  const value = `${stage} ${status}`.toLowerCase()
  if (/success|complete|done|deliver|交付/.test(value)) return 6
  if (/validat.*output|quality|check|review|检查/.test(value)) return 6
  if (/edit|compos|render|caption|music|剪辑|合成/.test(value)) return 5
  if (/generating[_-]?shot|generat.*media|image|visual|video[_-]?(generation|job)|画面/.test(value)) return 4
  if (/asset|material|scene|plan|charge|submitt|素材|匹配/.test(value)) return 3
  if (/scripts?[_-]?ready|awaiting.*selection|ready.*selection/.test(value)) return 2
  if (/select|rank|score|选优|选择脚本/.test(value)) return 2
  if (/script|idea|脚本/.test(value)) return 1
  return 0
}

function progressFor(source: UnknownRecord, stageIndex: number, status: string) {
  const stageProgress = record(source.stage_progress)
  const explicit = finiteNumber(
    source.progress,
    source.progress_percent,
    source.percentage,
    source.percent,
    stageProgress.percent,
    stageProgress.progress,
  )
  if (explicit !== null) {
    if (isCreationRunFailedStatus(status) && explicit >= 100) {
      return [8, 22, 36, 50, 68, 84, 96][stageIndex] ?? 8
    }
    return Math.round(Math.max(0, Math.min(100, explicit <= 1 ? explicit * 100 : explicit)))
  }
  if (isCreationRunSuccessStatus(status)) return 100
  return [8, 22, 36, 50, 68, 84, 96][stageIndex] ?? 8
}

function normalizeStepDetails(value: unknown, currentIndex: number): CreationStepDetail[] {
  const rows = list(value).map(record)
  const explicitIndices = rows
    .map(source => finiteNumber(source.index, source.step_index, source.step))
    .filter((index): index is number => index !== null)
  const sourceIsZeroBased = explicitIndices.includes(0)
  const byIndex = new Map<number, CreationStepDetail>()

  rows.forEach((source, position) => {
    const explicitIndex = finiteNumber(source.index, source.step_index, source.step)
    const normalizedIndex = explicitIndex === null
      ? position
      : sourceIsZeroBased
        ? explicitIndex
        : explicitIndex - 1
    const index = Math.max(0, Math.min(stageLabels.length - 1, Math.round(normalizedIndex)))
    const items = list(source.items)
      .map((item) => {
        const row = record(item)
        return {
          label: text(row.label, row.title, row.key).trim(),
          value: text(row.value, row.text, row.description).trim(),
        }
      })
      .filter(item => item.label || item.value)
    byIndex.set(index, {
      index,
      key: text(source.key, source.code) || `step-${index + 1}`,
      title: text(source.title, source.label) || stageLabels[index],
      summary: text(source.summary, source.description),
      items,
      available: flag(source.available, index <= currentIndex) && index <= currentIndex,
      isCurrent: index === currentIndex,
    })
  })

  return stageLabels.map((label, index) => byIndex.get(index) || {
    index,
    key: `step-${index + 1}`,
    title: label,
    summary: index < currentIndex
      ? '这一步已经完成，可以回看本次记录。'
      : index === currentIndex
        ? '当前正在处理这一步。'
        : '完成前面的步骤后可查看。',
    items: [],
    available: index <= currentIndex,
    isCurrent: index === currentIndex,
  })
}

export function normalizeCreationRun(raw: unknown): CreationRun | null {
  const source = unwrapRun(raw)
  const id = text(source.id, source.run_id, source.creation_run_id)
  const requestId = text(source.request_id, source.requestId)
  if (!id && !requestId) return null
  const result = record(source.result)
  const output = record(firstDefined(source.output, result.output))
  const job = record(firstDefined(source.job, result.job, output.job))
  const stageProgress = record(source.stage_progress)
  const status = text(source.status, source.run_status, source.state) || 'created'
  const sourceType = text(source.source_type, source.sourceType)
  const groupBuyMode = text(source.group_buy_mode, source.groupBuyMode)
  const rawGalleryTemplateRef = record(firstDefined(
    source.gallery_template_ref,
    source.galleryTemplateRef,
  ))
  const rawGalleryTemplateVersionRef = record(firstDefined(
    source.gallery_template_version_ref,
    source.galleryTemplateVersionRef,
  ))
  const galleryTemplateId = text(
    source.gallery_template_id,
    source.galleryTemplateId,
    rawGalleryTemplateRef.gallery_template_id,
    rawGalleryTemplateVersionRef.gallery_template_id,
  )
  const galleryTemplateVersionId = text(
    source.gallery_template_version_id,
    source.galleryTemplateVersionId,
    rawGalleryTemplateVersionRef.gallery_template_version_id,
  )
  const stageCode = text(
    source.stage,
    source.current_stage,
    source.stage_code,
    source.retryable_stage,
    source.step,
    status,
  )
  const explicitSelectedIndex = finiteNumber(
    source.selected_script_index,
    source.selected_index,
    source.selected_idea_index,
    source.idea_index,
  )
  const selectedScriptIndex = explicitSelectedIndex === null
    ? null
    : Math.max(0, explicitSelectedIndex)
  const selectedScriptId = text(
    source.selected_script_id,
    source.selected_candidate_id,
    record(source.selected_script).id,
  )
  const rawScriptEdit = firstDefined(
    source.script_edit,
    source.scriptEdit,
    result.script_edit,
    output.script_edit,
  )
  const scriptEditSource = record(rawScriptEdit)
  const hasScriptEditContract = Object.keys(scriptEditSource).length > 0
  const provisionalScriptId = text(
    scriptEditSource.candidate_id,
    scriptEditSource.candidateId,
    scriptEditSource.script_id,
    hasScriptEditContract ? selectedScriptId : undefined,
  ).trim()
  const provisionalScriptIndex = finiteNumber(
    scriptEditSource.script_index,
    scriptEditSource.scriptIndex,
    scriptEditSource.index,
    scriptEditSource.selected_script_index,
    hasScriptEditContract ? selectedScriptIndex : undefined,
  )
  const statusKey = status.toLowerCase()
  const awaitingSelectionStatus = [
    'awaiting_script_selection',
    'awaiting_script_edit',
    'editing_script',
    'scripts_ready',
    'ready_for_selection',
    'awaiting_selection',
  ].includes(statusKey)
  const awaitingScriptEditStatus = [
    'awaiting_script_edit',
    'editing_script',
  ].includes(statusKey)
  const hasExplicitSelectionConfirmation = source.selection_confirmed !== undefined
    && source.selection_confirmed !== null
  const selectionConfirmed = awaitingScriptEditStatus
    ? false
    : hasExplicitSelectionConfirmation
      ? flag(source.selection_confirmed, false)
      : Boolean(selectedScriptIndex !== null && !awaitingSelectionStatus)
  const rawRequiredAction = record(firstDefined(
    source.required_action,
    source.next_action,
    record(source.error).required_action,
  ))
  const recommendedScriptIndex = selectionConfirmed
    ? null
    : finiteNumber(
        rawRequiredAction.recommended_script_index,
        source.recommended_script_index,
        selectedScriptIndex,
      )
  const ideaRecord = record(source.idea_record)
  const ideasJson = record(ideaRecord.ideas_json)
  const rawScripts = list(firstDefined(
    source.scripts,
    source.script_candidates,
    source.candidates,
    source.generated_scripts,
    result.scripts,
    ideasJson.ideas,
  ))
  const fallbackScripts = rawScripts
    .map((candidate, index) => normalizeScript(
      candidate,
      index,
      selectionConfirmed ? selectedScriptId : provisionalScriptId,
      selectionConfirmed
        ? selectedScriptIndex
        : provisionalScriptIndex,
      recommendedScriptIndex,
    ))
    .sort((left, right) => left.index - right.index)
  const explicitStage = finiteNumber(
    source.stage_index,
    source.current_stage_index,
    source.step_index,
    stageProgress.current_step,
  )
  const stageIndex = stageIndexFor(stageCode, status, explicitStage)
  const errorRecord = record(source.error)
  const error = typeof source.error === 'string'
    ? source.error
    : text(
      source.error_message,
      source.failure_summary,
      errorRecord.message,
      result.error,
    )
  const scriptBatch = record(firstDefined(
    source.script_batch,
    result.script_batch,
    output.script_batch,
  ))
  const rawScriptSlots = firstDefined(
    source.script_slots,
    source.script_generation_slots,
    source.slots,
    scriptBatch.script_slots,
    scriptBatch.slots,
    scriptBatch.candidates,
  )
  const scriptSlots = normalizeScriptSlots({
    value: rawScriptSlots,
    fallbackScripts,
    minimumSlotCount: sourceType === 'template_gallery' ? 1 : 3,
    selectedId: selectionConfirmed ? selectedScriptId : provisionalScriptId,
    selectedIndex: selectionConfirmed
      ? selectedScriptIndex
      : provisionalScriptIndex,
    recommendedIndex: recommendedScriptIndex,
    runStatus: status,
    runError: error,
  })
  const scripts = scriptSlots
    .map(slot => slot.script)
    .filter((script): script is CreationScriptCandidate => Boolean(script))
    .sort((left, right) => left.index - right.index)
  const selectedFromCandidates = scripts.find(candidate => candidate.selected)
  const provisionalScript = scripts.find(
    candidate => (
      (provisionalScriptId && candidate.id === provisionalScriptId)
      || (
        provisionalScriptIndex !== null
        && candidate.index === provisionalScriptIndex
      )
    ),
  )
  const scriptEdit = normalizeScriptEdit(
    rawScriptEdit,
    provisionalScript || selectedFromCandidates,
    selectionConfirmed,
  )
  const scriptSlotCounts = {
    total: scriptSlots.length,
    ready: scriptSlots.filter(slot => slot.status === 'ready').length,
    generating: scriptSlots.filter(slot => slot.status === 'generating').length,
    queued: scriptSlots.filter(slot => slot.status === 'queued').length,
    failed: scriptSlots.filter(slot => slot.status === 'failed').length,
    skipped: scriptSlots.filter(slot => slot.status === 'skipped').length,
  }
  const requiredAction = normalizeRequiredAction(
    firstDefined(source.required_action, source.next_action, errorRecord.required_action),
    {
      code: firstDefined(source.action_code, errorRecord.code),
      path: source.action_path,
      label: source.action_label,
      message: firstDefined(source.action_message, error),
    },
  )
  const assetPlanSnapshot = normalizeAssetPlan(firstDefined(
    source.asset_plan_snapshot,
    source.assetPlanSnapshot,
    source.asset_plan,
    result.asset_plan,
    output.asset_plan,
  ))
  const assetBindingsSnapshot = normalizeAssetBindings(firstDefined(
    source.asset_bindings_snapshot,
    source.assetBindingsSnapshot,
    source.asset_bindings,
    result.asset_bindings,
    output.asset_bindings,
  ))
  const roleReferenceSpecs = normalizeRoleReferenceSpecs(firstDefined(
    source.role_reference_specs,
    source.roleReferenceSpecs,
  ))
  const roleReferencesSnapshot = normalizeRoleReferences(firstDefined(
    source.role_references_snapshot,
    source.roleReferencesSnapshot,
  ))
  return {
    id: id || requestId,
    requestId,
    scriptBatchId: text(source.script_batch_id, scriptBatch.id),
    scriptAttempt: finiteNumber(source.script_attempt) ?? 1,
    status,
    stageCode,
    stageIndex,
    stageLabel: text(source.stage_label, source.current_stage_label, stageProgress.label) || stageLabels[stageIndex],
    progress: progressFor(source, stageIndex, status),
    mode: mode(firstDefined(source.mode, source.creation_mode)),
    sourceType,
    groupBuyMode,
    galleryTemplateId,
    galleryTemplateVersionId,
    galleryTemplateRef: galleryTemplateId ? { galleryTemplateId } : null,
    galleryTemplateVersionRef: galleryTemplateVersionId ? {
      galleryTemplateId,
      galleryTemplateVersionId,
      versionNumber: finiteNumber(rawGalleryTemplateVersionRef.version_number),
      formatVersion: finiteNumber(rawGalleryTemplateVersionRef.format_version),
      specSha256: text(rawGalleryTemplateVersionRef.spec_sha256),
      rightsStatus: text(rawGalleryTemplateVersionRef.rights_status),
    } : null,
    templateSpecSha256: text(
      source.template_spec_sha256,
      rawGalleryTemplateVersionRef.spec_sha256,
    ),
    templateInputSha256: text(source.template_input_sha256),
    templateExecutionSha256: text(source.template_execution_sha256),
    platform: platform(source.platform),
    offerId: finiteNumber(source.offer_id, record(source.offer).id),
    contentMode: contentMode(firstDefined(source.content_mode, source.requested_template)),
    estimatedCoinCost: finiteNumber(
      source.estimated_coin_cost,
      source.video_coin_cost,
      source.coin_cost_snapshot,
    ),
    scriptCoinCost: finiteNumber(
      source.script_coin_cost_snapshot,
      source.script_coin_cost,
    ),
    chargedCoinCost: finiteNumber(source.charged_coin_cost, source.coin_cost),
    scripts,
    scriptSlots,
    scriptSlotCounts,
    scriptBatchStatus: text(
      source.script_batch_status,
      scriptBatch.status,
    ),
    stepDetails: normalizeStepDetails(source.step_details, stageIndex),
    scriptEdit,
    selectionConfirmed,
    selectedScriptId: selectionConfirmed
      ? selectedScriptId || selectedFromCandidates?.id || ''
      : '',
    selectedScriptIndex: selectionConfirmed
      ? selectedScriptIndex ?? selectedFromCandidates?.index ?? null
      : null,
    assetPlanSnapshot,
    assetBindingsSnapshot,
    roleReferenceSpecs,
    roleReferencesSnapshot,
    jobId: text(
      source.job_id,
      source.video_job_id,
      result.job_id,
      output.job_id,
      job.id,
    ),
    resultVideoUrl: text(
      source.result_video_url,
      source.video_url,
      result.video_url,
      output.video_url,
    ),
    requiredAction,
    error,
    retryable: flag(source.retryable, Boolean(text(source.retryable_stage))),
    createdAt: text(source.created_at),
    updatedAt: text(source.updated_at),
  }
}

export function isCreationRunSuccessStatus(status: string) {
  return ['success', 'succeeded', 'completed', 'complete', 'done'].includes(status.toLowerCase())
}

export function isCreationRunFailedStatus(status: string) {
  return ['failed', 'failure', 'cancelled', 'canceled', 'rejected', 'expired'].includes(status.toLowerCase())
}

export function isCreationRunAwaitingScriptEdit(run: CreationRun | null) {
  if (!run || run.mode !== 'scripts_first' || run.selectionConfirmed) return false
  return ['awaiting_script_edit', 'editing_script'].includes(
    run.status.toLowerCase(),
  ) || run.scriptEdit?.state === 'draft'
}

export function isCreationRunAwaitingScript(run: CreationRun | null) {
  if (!run || run.mode !== 'scripts_first') return false
  const status = run.status.toLowerCase()
  if (isCreationRunAwaitingScriptEdit(run)) return true
  return [
    'awaiting_script_selection',
    'scripts_ready',
    'ready_for_selection',
    'awaiting_selection',
  ].includes(status)
    || (/select.*script/.test(run.stageCode.toLowerCase()) && run.scripts.length > 0)
}

export function isCreationRunAwaitingAction(run: CreationRun | null) {
  if (!run) return false
  return [
    'awaiting_materials',
    'awaiting_confirmation',
    'action_required',
    'blocked',
  ].includes(run.status.toLowerCase())
}

export function isCreationRunActive(run: CreationRun | null) {
  if (!run) return false
  if (isCreationRunSuccessStatus(run.status) || isCreationRunFailedStatus(run.status)) return false
  return !isCreationRunAwaitingScript(run) && !isCreationRunAwaitingAction(run)
}

export function creationStageLabels() {
  return stageLabels
}
