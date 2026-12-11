import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type RefCallback,
} from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, readToken } from '../api/client'
import type { MeResponse } from '../api/types'
import type {
  ScriptImportAssetRequirements,
  ScriptImportBatch,
  ScriptImportExecutionPreview,
  ScriptImportOfferComponent,
  ScriptImportOfferDraft,
  ScriptImportReferenceAudioPurpose,
  ScriptImportReferenceImageKind,
  ScriptImportRequiredAction,
  ScriptImportScriptDraft,
  ScriptImportStartPayload,
  ScriptImportStep,
  ScriptImportStoreFact,
  ScriptImportStoreGroup,
  ScriptImportStoreDraft,
  ScriptImportUploadedReferenceAudio,
  ScriptImportUploadedReferenceImage,
  ScriptImportVisualReferencePlan,
  ScriptImportVideoItem,
} from '../features/script-import/types'
import type { Asset, AssetsResponse } from '../features/resources/types'
import '../features/creation/creation.css'
import '../features/script-import/script-import.css'

const MAX_SOURCE_LENGTH = 50_000
const MAX_REFERENCE_IMAGES = 4
const MAX_REFERENCE_IMAGE_BYTES = 4 * 1024 * 1024
const MAX_REFERENCE_AUDIO_BYTES = 15 * 1024 * 1024
const MAX_BATCH_DATA_URL_BYTES = 24 * 1024 * 1024
const SHARED_AUDIO_FIELD_KEY = 'shared-reference-audio'

const VISIBLE_PERSON_PATTERN = /上班族|顾客|客人|宝妈|妈妈|孕妇|女性|技师|产康师|店员|员工|工作人员|店长|老板|主理人|人物|真人|手法操作|揉肩|捶背|按肩颈|服务过程|放松状态|疲惫画面|身材焦虑/
const STORE_REFERENCE_PATTERN = /真实门店|门店|门头|店内|进店|前台|接待区|休息区|服务房|护理室|按摩房|产康室|环境全景|空间全景|温馨环境|门店环境|品牌标识|logo/i
const PERSON_CONTINUITY_PATTERN = /同一(?:位|个|名)?(?:人|人物|角色|宝妈|妈妈|孕妇|顾客|客人|上班族|女性|技师|产康师|店员|店长|老板|主理人)|固定人物|固定角色|全程同一(?:人|人物|角色|宝妈|妈妈|技师|产康师|店员|店长|老板|主理人)/
const CROSS_SHOT_PATTERN = /反复出镜|再次出现|再次入镜|前后呼应|从开场到结尾|贯穿全片|贯穿全程|多个镜头/
const PERSON_GROUP_PATTERN = /群像|人群|多人|多位|多名|几位|若干|不同|一组|一群|各位|大家|分别|轮流|(?:宝妈|妈妈|顾客|客人|技师|产康师|店员|员工)们/
const PERSON_ROLE_PATTERNS: Array<[string, RegExp]> = [
  ['宝妈', /宝妈|妈妈|孕妇/],
  ['产康师', /产康师/],
  ['技师', /技师/],
  ['店员', /店员|员工|工作人员/],
  ['店长', /店长/],
  ['老板', /老板|主理人/],
  ['顾客', /顾客|客人/],
  ['上班族', /上班族/],
  ['女性', /女性/],
]
const REPEATED_FIXED_PERSON_ROLE_PATTERNS: Array<[string, RegExp]> = [
  ['产康师', /产康师/],
  ['技师', /技师/],
  ['店员', /店员|员工|工作人员/],
  ['店长', /店长/],
  ['老板', /老板|主理人/],
]
const EXPLICIT_PERSON_IDENTITY_PATTERNS: Array<[string, RegExp, RegExp]> = [
  ['店长', /(?:同一(?:位|个|名)?|全程同一)店长/, /店长/],
  ['老板', /(?:同一(?:位|个|名)?|全程同一)(?:老板|主理人)/, /老板|主理人/],
  ['产康师', /(?:同一(?:位|个|名)?|全程同一)产康师/, /产康师/],
  ['技师', /(?:同一(?:位|个|名)?|全程同一)技师/, /技师/],
  ['店员', /(?:同一(?:位|个|名)?|全程同一)店员/, /店员/],
  ['宝妈', /(?:同一(?:位|个|名)?|全程同一)(?:宝妈|妈妈|孕妇)/, /宝妈|妈妈|孕妇/],
  ['顾客', /(?:同一(?:位|个|名)?|全程同一)(?:顾客|客人)/, /顾客|客人/],
  ['上班族', /(?:同一(?:位|个|名)?|全程同一)上班族/, /上班族/],
  ['女性', /(?:同一(?:位|个|名)?|全程同一)女性/, /女性/],
]

type UnknownRecord = Record<string, unknown>
type EditableFieldName = 'name' | 'city' | 'industry' | 'description' | 'selling_points'
type OfferFieldName = 'name' | 'price' | 'duration'
type ScriptFieldName = 'title' | 'style' | 'declared_duration_seconds' | 'voiceover' | 'ending_subtitle' | 'visual_notes'
type AssetFieldName = 'person' | 'scene' | 'product' | 'reference_images'

interface FieldIssue {
  key: string
  label: string
}

interface ScriptPreviewEntry {
  fingerprint: string
  preview: ScriptImportExecutionPreview
}

interface ScriptPreviewError {
  fingerprint: string
  message: string
}

interface ReferencePhotoChecklistItem {
  kind: ScriptImportReferenceImageKind
  title: string
  kindLabel: string
  required: boolean
  aiGeneratable: boolean
  subjects: string[]
  captureTip: string
}

const stages: Array<{ step: ScriptImportStep; label: string; detail: string }> = [
  { step: 1, label: '输入脚本', detail: '整包智能识别' },
  { step: 2, label: '确认信息', detail: '多选·修改·补充素材' },
  { step: 3, label: '自动成片', detail: '批量生成并剪辑' },
]

function photoRequirementParts(...values: string[]) {
  return Array.from(new Set(values.flatMap(value => (
    value
      .split(/(?:\r?\n|→|｜|\||；|;)+/)
      .map(item => item.trim().replace(/^[，,。\s]+|[，,。\s]+$/g, ''))
      .filter(Boolean)
  ))))
}

function referencePhotoKind(value: string): ScriptImportReferenceImageKind {
  if (/价目表|价格|套餐|项目|产品|用品|仪器|设备|热敷|草本|精油|logo|品牌标识/i.test(value)) {
    return 'product'
  }
  if (/人物|顾客|客户|宝妈|妈妈|女性|上班族|技师|产康师|店员|员工|操作|服务过程|背影|手部/.test(value)) {
    return 'person'
  }
  return 'scene'
}

function referencePhotoChecklist(script: ScriptImportScriptDraft): ReferencePhotoChecklistItem[] {
  const directRequirements: Record<ScriptImportReferenceImageKind, string[]> = {
    scene: photoRequirementParts(script.asset_requirements.scene),
    product: photoRequirementParts(script.asset_requirements.product),
    person: photoRequirementParts(script.asset_requirements.person),
  }
  photoRequirementParts(script.asset_requirements.reference_images).forEach(requirement => {
    const kind = referencePhotoKind(requirement)
    if (!directRequirements[kind].includes(requirement)) directRequirements[kind].push(requirement)
  })

  const checklist: ReferencePhotoChecklistItem[] = [{
    kind: 'scene',
    title: '真实门店场景',
    kindLabel: '门店',
    required: script.visual_reference_plan.needs_reference_store,
    aiGeneratable: false,
    subjects: directRequirements.scene.length
      ? directRequirements.scene
      : ['门头、前台或服务房间，任选一处能看出真实门店的画面'],
    captureTip: '竖屏拍摄，开灯并站稳；优先拍带门头、Logo 或门店特色的全景，避免路人遮挡和镜面反光。',
  }]

  if (Boolean(script.visual_reference_plan.needs_reference_product)) {
    checklist.push({
      kind: 'product',
      title: '项目用品或品牌物料',
      kindLabel: '项目',
      required: true,
      aiGeneratable: false,
      subjects: stringList(script.visual_reference_plan.product_subjects).length
        ? stringList(script.visual_reference_plan.product_subjects)
        : directRequirements.product,
      captureTip: '把用品、设备、价目表或品牌标识拍完整；用正面或 45°近景，确保名称和关键细节清楚。',
    })
  }

  return checklist
}

function concisePhotoSubjects(subjects: string[]) {
  const visible = subjects.slice(0, 3).join('；')
  return subjects.length > 3 ? `${visible}；另 ${subjects.length - 3} 项` : visible
}

function asRecord(value: unknown): UnknownRecord {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as UnknownRecord
    : {}
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : value == null ? [] : [value]
}

function firstDefined(source: UnknownRecord, keys: string[]) {
  for (const key of keys) {
    if (source[key] !== undefined && source[key] !== null) return source[key]
  }
  return undefined
}

function stringValue(...values: unknown[]) {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) return value.trim()
    if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  }
  return ''
}

function textValue(...values: unknown[]) {
  for (const value of values) {
    if (typeof value === 'string') return value.trim()
    if (typeof value === 'number' && Number.isFinite(value)) return String(value)
    if (Array.isArray(value)) {
      const text = value
        .map(item => {
          if (typeof item === 'string' || typeof item === 'number') return String(item).trim()
          const record = asRecord(item)
          return stringValue(
            record.text,
            record.name,
            record.source_text,
            record.description,
            record.value,
          )
        })
        .filter(Boolean)
        .join('\n')
      if (text) return text
    }
  }
  return ''
}

function stringList(value: unknown) {
  if (Array.isArray(value)) {
    return value
      .map(item => {
        if (typeof item === 'string' || typeof item === 'number') return String(item).trim()
        const record = asRecord(item)
        return stringValue(record.message, record.text, record.label, record.value)
      })
      .filter(Boolean)
  }
  if (typeof value === 'string' && value.trim()) return [value.trim()]
  return []
}

function numberValue(value: unknown) {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? Math.max(0, Math.min(100, parsed)) : null
}

function positiveNumberText(...values: unknown[]) {
  for (const value of values) {
    const matched = String(value ?? '').match(/\d+(?:\.\d+)?/)
    if (matched && Number(matched[0]) > 0) return matched[0]
  }
  return ''
}

function positiveInteger(value: unknown) {
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
}

function generatedFrameTitle(rows: string[]) {
  const corpus = rows.join(' ')
  if (/宝妈|妈妈|孕期|产后/.test(corpus)) return '宝妈状态与产康服务画面'
  if (/上班族|肩颈|办公/.test(corpus)) return '上班族状态与服务画面'
  if (/顾客|客人/.test(corpus)) return '顾客体验与服务画面'
  return '脚本人物与服务画面'
}

function roleAppearanceCount(rows: string[], pattern: RegExp) {
  return new Set(rows.map((row, index) => pattern.test(row) ? index : -1).filter(index => index >= 0)).size
}

function explicitContinuityRole(rows: string[]) {
  const corpus = rows.join('；')
  if (!PERSON_CONTINUITY_PATTERN.test(corpus)) return ''
  const crossShot = CROSS_SHOT_PATTERN.test(corpus)
  const explicitlyNamed = EXPLICIT_PERSON_IDENTITY_PATTERNS.find(([, identityPattern, rolePattern]) => (
    identityPattern.test(corpus)
    && (roleAppearanceCount(rows, rolePattern) >= 2 || crossShot)
  ))?.[0]
  if (explicitlyNamed) return explicitlyNamed

  const matchedRoles = PERSON_ROLE_PATTERNS.filter(([, pattern]) => pattern.test(corpus))
  if (matchedRoles.length === 1) {
    const [label, pattern] = matchedRoles[0]
    if (roleAppearanceCount(rows, pattern) >= 2 || crossShot) return label
  }
  if (!matchedRoles.length && (rows.length >= 2 || crossShot)) return '主要人物'
  return ''
}

function localVisualReferencePlan(script: Pick<ScriptImportScriptDraft, 'visual_notes' | 'asset_requirements'>): ScriptImportVisualReferencePlan {
  const rows = photoRequirementParts(
    script.visual_notes,
    script.asset_requirements.person,
    script.asset_requirements.scene,
    script.asset_requirements.reference_images,
  )
  const peopleRows = rows.filter(row => VISIBLE_PERSON_PATTERN.test(row))
  const storeRows = rows.filter(row => STORE_REFERENCE_PATTERN.test(row))
  const productRows = photoRequirementParts(
    script.asset_requirements.product,
    script.asset_requirements.reference_images,
  )
  const exactProductRows = productRows.filter(row => (
    /(?:真实|实拍|本店|自有|指定|同款|保持|还原|一致).{0,12}(?:产品|用品|包装|瓶身|外观|设备|仪器|器械)|(?:品牌包装|产品包装|瓶身外观|指定设备|指定仪器|设备型号|仪器型号)/.test(row)
  ))
  const repeatedRole = REPEATED_FIXED_PERSON_ROLE_PATTERNS.find(([, pattern]) => (
    roleAppearanceCount(peopleRows.filter(row => !PERSON_GROUP_PATTERN.test(row)), pattern) >= 2
  ))?.[0] || ''
  const explicitRole = explicitContinuityRole(peopleRows)
  const personRole = explicitRole || repeatedRole
  return {
    version: 2,
    has_visible_people: peopleRows.length > 0,
    person_generation_mode: 'text_only',
    needs_generated_story_frame: false,
    needs_reference_person: false,
    person_continuity_requested: Boolean(personRole),
    person_role: personRole,
    person_reason: peopleRows.length
      ? `脚本中的${personRole || '人物'}由 AI 按文字生成${personRole ? '并在镜头间保持一致' : ''}，无需上传人脸图`
      : '脚本没有人物画面，也不需要人物参考图',
    needs_reference_store: true,
    store_reason: storeRows.length
      ? '脚本要求出现门店环境；使用一张无人物的真实门店图固定空间'
      : '本地生活成片统一使用一张无人物的真实门店图作为空间锚点',
    person_subjects: peopleRows.slice(0, 6),
    store_subjects: storeRows.slice(0, 6),
    needs_reference_product: exactProductRows.length > 0,
    product_reason: exactProductRows.length
      ? '脚本明确要求还原指定实物外观，需要一张真实产品或设备图'
      : '普通服务、热敷、精油和价格时长用文字描述，不需要项目参考图',
    product_subjects: exactProductRows.slice(0, 6),
    generated_frame_title: '',
    allowed_reference_roles: ['store_scene', 'project_detail'],
    blocked_reference_roles: ['person', 'generated_story_frame'],
  }
}

function normalizeVisualReferencePlan(
  value: unknown,
  script: Pick<ScriptImportScriptDraft, 'visual_notes' | 'asset_requirements'>,
) {
  const fallback = localVisualReferencePlan(script)
  const source = asRecord(value)
  if (!Object.keys(source).length) return fallback
  if ((Number(source.version) || 0) < 2) return fallback
  return {
    ...fallback,
    ...source,
    version: Math.max(1, Number(source.version) || fallback.version),
    has_visible_people: typeof source.has_visible_people === 'boolean'
      ? source.has_visible_people
      : fallback.has_visible_people,
    person_generation_mode: 'text_only',
    needs_generated_story_frame: false,
    needs_reference_person: false,
    person_role: stringValue(source.person_role),
    person_reason: stringValue(source.person_reason) || fallback.person_reason,
    needs_reference_store: true,
    store_reason: stringValue(source.store_reason) || fallback.store_reason,
    person_subjects: source.person_subjects === undefined
      ? fallback.person_subjects
      : stringList(source.person_subjects),
    store_subjects: source.store_subjects === undefined
      ? fallback.store_subjects
      : stringList(source.store_subjects),
    needs_reference_product: typeof source.needs_reference_product === 'boolean'
      ? source.needs_reference_product
      : fallback.needs_reference_product,
    product_reason: stringValue(source.product_reason) || fallback.product_reason,
    product_subjects: source.product_subjects === undefined
      ? fallback.product_subjects
      : stringList(source.product_subjects),
    generated_frame_title: '',
    allowed_reference_roles: ['store_scene', 'project_detail'],
    blocked_reference_roles: ['person', 'generated_story_frame'],
  } satisfies ScriptImportVisualReferencePlan
}

function replanVisualReferences(script: ScriptImportScriptDraft, invalidateGeneratedFrame = true) {
  const plan = localVisualReferencePlan(script)
  return {
    ...script,
    visual_reference_plan: plan,
    reference_person_asset_id: plan.needs_reference_person
      ? script.reference_person_asset_id
      : null,
    reference_store_asset_id: plan.needs_reference_store
      ? script.reference_store_asset_id
      : null,
    uploaded_reference_images: script.uploaded_reference_images.filter(image => (
      image.kind !== 'person'
      && image.reference_role !== 'generated_story_frame'
      && !image.contains_generated_person
    )),
  }
}

function uploadedReferenceImages(value: unknown): ScriptImportUploadedReferenceImage[] {
  return asArray(value)
    .map((item, index) => {
      if (typeof item === 'string') {
        return item.startsWith('data:image/') ? {
          id: `upload-${index + 1}`,
          name: `参考图片 ${index + 1}`,
          kind: 'scene' as const,
          data_url: item,
          consent_checked: false,
        } : null
      }
      const record = asRecord(item)
      const dataUrl = stringValue(record.data_url, record.image_data)
      const kind = stringValue(record.kind).toLowerCase()
      if (!dataUrl && !stringValue(record.name)) return null
      return {
        ...record,
        id: stringValue(record.id) || `upload-${index + 1}`,
        name: stringValue(record.name) || `参考图片 ${index + 1}`,
        kind: (kind === 'person' || kind === 'product' ? kind : 'scene') as ScriptImportReferenceImageKind,
        data_url: dataUrl,
        consent_checked: Boolean(record.consent_checked),
      }
    })
    .filter((item): item is ScriptImportUploadedReferenceImage => {
      const candidate = item as ScriptImportUploadedReferenceImage | null
      return Boolean(
        candidate
        && candidate.kind !== 'person'
        && candidate.reference_role !== 'generated_story_frame'
        && !candidate.contains_generated_person
      )
    })
}

function audioPurpose(value: unknown): ScriptImportReferenceAudioPurpose {
  return value === 'music_mood' || value === 'rhythm' ? value : 'voice_style'
}

function uploadedReferenceAudio(value: unknown): ScriptImportUploadedReferenceAudio | null {
  const source = asRecord(value)
  const dataUrl = stringValue(source.data_url, source.audio_data)
  const playbackUrl = stringValue(source.playback_url)
  const name = stringValue(source.name)
  if (!dataUrl && !playbackUrl && !name) return null
  const size = Number(source.size_bytes)
  return {
    ...source,
    name: name || '参考音频',
    mime_type: stringValue(source.mime_type),
    data_url: dataUrl,
    size_bytes: Number.isFinite(size) ? Math.max(0, size) : 0,
    purpose: audioPurpose(source.purpose),
    ...(playbackUrl ? { playback_url: playbackUrl } : {}),
  }
}

function offerComponents(value: unknown): ScriptImportOfferComponent[] {
  if (Array.isArray(value)) {
    return value
      .map((item, index) => {
        if (typeof item === 'string') return {
          name: item.trim(),
          duration: '',
          duration_minutes: null,
        }
        const component = asRecord(item)
        const durationMinutes = Number(component.duration_minutes)
        return {
          ...component,
          name: stringValue(component.name, component.source_text) || `组成 ${index + 1}`,
          duration: stringValue(component.duration, component.duration_text),
          duration_minutes: Number.isFinite(durationMinutes) ? durationMinutes : null,
        }
      })
      .filter(component => component.name)
  }
  if (typeof value !== 'string') return []
  return value.split(/\n|➕/).map(item => item.trim()).filter(Boolean).map(name => ({
    name,
    duration: '',
    duration_minutes: null,
  }))
}

function componentText(component: ScriptImportOfferComponent) {
  return [component.duration, component.name].filter(Boolean).join(' ')
}

function componentsFromText(value: string, previous: ScriptImportOfferComponent[]) {
  return value.split('\n').map(item => item.trim()).filter(Boolean).map((line, index) => {
    const durationMatch = line.match(/^((?:\d+(?:\.\d+)?)\s*(?:分钟|分|mins?|minutes?))\s*(.*)$/i)
    const duration = durationMatch?.[1] || ''
    const name = durationMatch?.[2]?.trim() || line
    const minutes = Number(duration.match(/\d+(?:\.\d+)?/)?.[0])
    return {
      ...(previous[index] || {}),
      name,
      duration,
      duration_minutes: Number.isFinite(minutes) ? minutes : null,
    }
  })
}

function normalizeOffer(value: unknown, groupId: string, index: number): ScriptImportOfferDraft {
  const source = asRecord(value)
  return {
    ...source,
    id: stringValue(source.temp_id, source.id, source.offer_id, source.project_id) || `${groupId}-offer-${index + 1}`,
    name: stringValue(source.name, source.title, source.offer_name, source.project_name),
    price: stringValue(source.price, source.price_text, source.deal_price),
    duration: stringValue(
      source.total_duration,
      source.duration,
      source.duration_text,
      source.service_duration,
      source.confirmed_total_duration,
    ),
    components: offerComponents(
      firstDefined(source, ['components', 'service_items', 'composition', 'items']),
    ),
    needs_confirmation: stringList(source.needs_confirmation),
  }
}

function normalizeAssets(source: UnknownRecord): ScriptImportAssetRequirements {
  const nested = asRecord(firstDefined(source, [
    'asset_requirements',
    'material_requirements',
    'visual_requirements',
    'assets',
  ]))
  return {
    ...nested,
    person: textValue(
      firstDefined(nested, ['people', 'person', 'presenter', 'person_requirements']),
      firstDefined(source, ['person_requirement', 'person_requirements']),
    ),
    scene: textValue(
      firstDefined(nested, ['scenes', 'scene', 'location', 'scene_requirements']),
      firstDefined(source, ['scene_requirement', 'scene_requirements']),
    ),
    product: textValue(
      firstDefined(nested, ['products', 'product', 'goods', 'product_requirements']),
      firstDefined(source, ['product_requirement', 'product_requirements']),
    ),
    reference_images: textValue(
      firstDefined(nested, ['reference_images', 'images', 'references'])
      ?? firstDefined(source, ['reference_images', 'images']),
    ),
  }
}

function normalizeScript(value: unknown, groupId: string, index: number): ScriptImportScriptDraft {
  const outer = asRecord(value)
  const nested = asRecord(outer.script)
  const source = { ...outer, ...nested }
  const visualNotes = textValue(
    source.visuals,
    source.visual_requirements,
    source.visual_notes,
    source.shot_notes,
    source.picture_notes,
  )
  const assetRequirements = normalizeAssets(source)
  const planInput = {
    visual_notes: visualNotes,
    asset_requirements: assetRequirements,
  } as Pick<ScriptImportScriptDraft, 'visual_notes' | 'asset_requirements'>
  return {
    ...outer,
    ...nested,
    id: stringValue(
      source.temp_id,
      source.id,
      source.script_id,
      source.candidate_id,
      source.key,
    ) || `${groupId}-script-${index + 1}`,
    selected_offer_temp_id: stringValue(
      source.selected_offer_temp_id,
      source.offer_temp_id,
      source.selected_offer_id,
    ),
    title: stringValue(source.title, source.script_title, source.name),
    style: stringValue(source.style, source.tone, source.voice_style),
    declared_duration_seconds: positiveNumberText(
      source.declared_duration_seconds,
      source.duration_seconds,
      source.duration,
    ),
    voiceover: textValue(
      source.spoken_text,
      source.voiceover,
      source.oral_script,
      source.dialogue,
      source.copy,
    ),
    ending_subtitle: textValue(
      source.ending_text,
      source.ending_subtitle,
      source.subtitle,
      source.ending_text,
      source.closing_text,
    ),
    visual_notes: visualNotes,
    asset_requirements: assetRequirements,
    uploaded_reference_images: uploadedReferenceImages(
      firstDefined(source, ['uploaded_reference_images', 'reference_image_uploads']),
    ),
    uploaded_reference_audio: uploadedReferenceAudio(
      firstDefined(source, ['uploaded_reference_audio', 'reference_audio']),
    ),
    visual_reference_plan: normalizeVisualReferencePlan(
      source.visual_reference_plan,
      planInput,
    ),
    reference_person_asset_id: positiveInteger(source.reference_person_asset_id),
    reference_store_asset_id: positiveInteger(source.reference_store_asset_id),
    warnings: stringList(firstDefined(source, ['risk_warnings', 'warnings', 'risks'])),
    missing_fields: stringList(firstDefined(source, ['missing_fields', 'required_fields_missing'])),
    status: stringValue(source.status, source.video_status) || 'ready',
    progress: numberValue(source.progress),
    job_id: stringValue(source.job_id, source.jobId),
    work_url: stringValue(source.work_url, source.job_url, source.detail_url),
    result_video_url: stringValue(source.result_video_url, source.video_url, source.output_url),
    error: stringValue(source.error, source.error_message, source.failure_reason),
  }
}

function normalizeStore(value: unknown, group: UnknownRecord): ScriptImportStoreDraft {
  const source = asRecord(value)
  return {
    ...source,
    name: stringValue(source.name, source.store_name, group.store_name, group.name),
    city: stringValue(source.city, source.store_city, group.city),
    industry: stringValue(source.industry, source.category, group.industry),
    description: textValue(
      source.description,
      source.store_description,
      source.script_brief,
      group.description,
    ),
    selling_points: textValue(
      source.selling_points,
      source.core_selling_points,
      source.store_features,
      group.selling_points,
      group.core_selling_points,
    ),
  }
}

function normalizeStoreFacts(value: unknown, groupId: string): ScriptImportStoreFact[] {
  return asArray(value)
    .map((item, index) => {
      const source = asRecord(item)
      const label = stringValue(source.label, source.name)
      const factValue = textValue(source.value, source.text, source.description)
      if (!label && !factValue) return null
      return {
        ...source,
        id: stringValue(source.id) || `${groupId}-fact-${index + 1}`,
        label,
        value: factValue,
        category: stringValue(source.category) || 'other',
        source_text: stringValue(source.source_text) || factValue,
        confirmed: source.confirmed !== false,
      }
    })
    .filter((item): item is ScriptImportStoreFact => Boolean(item))
}

function normalizeGroup(value: unknown, index: number): ScriptImportStoreGroup {
  const source = asRecord(value)
  const id = stringValue(source.temp_id, source.id, source.group_id, source.store_id, source.key) || `store-group-${index + 1}`
  const nestedStore = asRecord(firstDefined(source, ['store', 'store_profile', 'profile']))
  const matchedStoreValue = Number(source.matched_store_id ?? nestedStore.matched_store_id ?? 0)
  const rawOffers = firstDefined(source, [
    'offers',
    'projects',
    'promotion_projects',
    'store_offers',
    'offer',
  ])
  const rawScripts = firstDefined(source, ['scripts', 'script_items', 'videos', 'items'])
  return {
    ...source,
    id,
    matched_store_id: Number.isInteger(matchedStoreValue) && matchedStoreValue > 0
      ? matchedStoreValue
      : null,
    store: normalizeStore(
      nestedStore,
      source,
    ),
    store_facts: normalizeStoreFacts(
      firstDefined(source, ['store_facts', 'information_items']),
      id,
    ),
    offers: asArray(rawOffers).map((offer, offerIndex) => normalizeOffer(offer, id, offerIndex)),
    scripts: asArray(rawScripts).map((script, scriptIndex) => normalizeScript(script, id, scriptIndex)),
    warnings: stringList(firstDefined(source, ['warnings', 'risks'])),
  }
}

function normalizeRequiredAction(value: unknown): ScriptImportRequiredAction | null {
  const source = asRecord(value)
  const type = stringValue(source.type, source.code)
  const message = stringValue(source.message, source.label)
  if (!type && !message) return null
  const rawCreationRunId = source.creation_run_id ?? source.creationRunId
  const creationRunId = positiveInteger(rawCreationRunId) ?? stringValue(rawCreationRunId)
  return {
    ...source,
    type,
    message,
    creation_run_id: creationRunId || null,
  }
}

function normalizeVideoItem(
  value: unknown,
  index: number,
  titleByScriptId: Map<string, string>,
): ScriptImportVideoItem {
  const source = asRecord(value)
  const scriptId = stringValue(source.script_id, source.scriptId, source.id) || `video-${index + 1}`
  const rawCreationRunId = source.creation_run_id ?? source.creationRunId
  const creationRunId = positiveInteger(rawCreationRunId) ?? stringValue(rawCreationRunId)
  return {
    ...source,
    script_id: scriptId,
    title: stringValue(source.title, source.script_title, titleByScriptId.get(scriptId)) || `视频 ${index + 1}`,
    status: stringValue(source.status, source.video_status, source.job_status) || 'queued',
    progress: numberValue(source.progress),
    creation_run_id: creationRunId || null,
    job_id: stringValue(source.job_id, source.jobId),
    work_url: stringValue(source.work_url, source.job_url, source.detail_url),
    result_video_url: stringValue(source.result_video_url, source.video_url, source.output_url),
    error: stringValue(source.error, source.error_message, source.failure_reason),
    required_action: normalizeRequiredAction(
      source.required_action ?? source.requiredAction,
    ),
  }
}

function hasAnyKey(source: UnknownRecord, keys: string[]) {
  return keys.some(key => Object.prototype.hasOwnProperty.call(source, key))
}

function normalizeBatch(value: unknown, previous?: ScriptImportBatch | null): ScriptImportBatch {
  const response = asRecord(value)
  const source = asRecord(response.batch ?? response)
  const groupKeys = ['store_groups', 'groups']
  const rawGroups = firstDefined(source, groupKeys)
  let groups = hasAnyKey(source, groupKeys)
    ? asArray(rawGroups).map(normalizeGroup)
    : previous?.store_groups || []

  if (!groups.length && hasAnyKey(source, ['scripts', 'script_items'])) {
    groups = [normalizeGroup({
      id: 'store-group-1',
      store: firstDefined(source, ['store', 'store_profile']),
      offers: firstDefined(source, ['offers', 'projects']),
      scripts: firstDefined(source, ['scripts', 'script_items']),
    }, 0)]
  }

  const titleByScriptId = new Map<string, string>()
  groups.forEach(group => group.scripts.forEach(script => titleByScriptId.set(script.id, script.title)))
  const itemKeys = ['items', 'video_items', 'jobs']
  const items = hasAnyKey(source, itemKeys)
    ? asArray(firstDefined(source, itemKeys)).map((item, index) => normalizeVideoItem(item, index, titleByScriptId))
    : previous?.items || []
  const selectedKeys = ['selected_script_ids', 'selected_ids']
  const sharedAudioKeys = ['shared_reference_audio', 'batch_reference_audio']
  const requiredActionKeys = ['required_action', 'requiredAction']

  return {
    ...(previous || {}),
    ...source,
    id: stringValue(source.id, source.batch_id, previous?.id),
    status: stringValue(source.status, source.batch_status, previous?.status) || 'analyzed',
    source_text: typeof source.source_text === 'string'
      ? source.source_text
      : previous?.source_text || '',
    store_groups: groups,
    warnings: hasAnyKey(source, ['warnings'])
      ? stringList(source.warnings)
      : previous?.warnings || [],
    unclassified: hasAnyKey(source, ['unclassified'])
      ? stringList(source.unclassified)
      : previous?.unclassified || [],
    selected_script_ids: hasAnyKey(source, selectedKeys)
      ? stringList(firstDefined(source, selectedKeys))
      : previous?.selected_script_ids || [],
    shared_reference_audio: hasAnyKey(source, sharedAudioKeys)
      ? uploadedReferenceAudio(firstDefined(source, sharedAudioKeys))
      : previous?.shared_reference_audio || null,
    items,
    required_action: hasAnyKey(source, requiredActionKeys)
      ? normalizeRequiredAction(firstDefined(source, requiredActionKeys))
      : previous?.required_action || null,
  }
}

function textLines(value: string) {
  return value.split('\n').map(item => item.trim()).filter(Boolean)
}

function serializedGroups(groups: ScriptImportStoreGroup[]): Array<Record<string, unknown>> {
  return groups.map(group => ({
    ...group,
    temp_id: group.id,
    matched_store_id: group.matched_store_id,
    store: {
      ...group.store,
      matched_store_id: group.matched_store_id,
    },
    name: group.store.name,
    city: group.store.city,
    industry: group.store.industry,
    store_facts: group.store_facts.map(fact => ({ ...fact })),
    offers: group.offers.map(offer => ({
      ...offer,
      temp_id: offer.id,
      name: offer.name,
      price: offer.price,
      total_duration: offer.duration,
      components: offer.components.map(component => ({
        ...component,
        name: component.name,
        duration: component.duration,
        duration_text: component.duration,
        duration_minutes: component.duration_minutes,
      })),
      needs_confirmation: offer.needs_confirmation,
    })),
    scripts: group.scripts.map(script => ({
      ...script,
      temp_id: script.id,
      selected_offer_temp_id: script.selected_offer_temp_id,
      title: script.title,
      style: script.style,
      declared_duration_seconds: script.declared_duration_seconds.trim()
        ? Number(script.declared_duration_seconds)
        : null,
      spoken_text: script.voiceover,
      ending_text: script.ending_subtitle,
      visual_requirements: textLines(script.visual_notes),
      material_requirements: {
        people: textLines(script.asset_requirements.person),
        scenes: textLines(script.asset_requirements.scene),
        products: textLines(script.asset_requirements.product),
        reference_images: textLines(script.asset_requirements.reference_images),
      },
      uploaded_reference_images: script.uploaded_reference_images.map(image => ({ ...image })),
      uploaded_reference_audio: script.uploaded_reference_audio
        ? { ...script.uploaded_reference_audio }
        : null,
      visual_reference_plan: { ...script.visual_reference_plan },
      reference_person_asset_id: script.reference_person_asset_id,
      reference_store_asset_id: script.reference_store_asset_id,
      risk_warnings: script.warnings,
    })),
  }))
}

function finiteNumber(value: unknown, fallback = 0) {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function normalizeExecutionPreview(value: unknown): ScriptImportExecutionPreview {
  const source = asRecord(value)
  const rawOffer = asRecord(source.offer)
  const offer = Object.keys(rawOffer).length ? {
    ...rawOffer,
    temp_id: stringValue(rawOffer.temp_id, rawOffer.id),
    name: stringValue(rawOffer.name),
    price: stringValue(rawOffer.price),
    total_duration: stringValue(rawOffer.total_duration, rawOffer.duration),
  } : null
  return {
    ...source,
    script_id: stringValue(source.script_id),
    title: stringValue(source.title),
    declared_duration_seconds: source.declared_duration_seconds == null
      ? null
      : finiteNumber(source.declared_duration_seconds),
    execution_duration_seconds: finiteNumber(source.execution_duration_seconds, 15),
    style_direction: textValue(source.style_direction),
    adaptation_note: textValue(source.adaptation_note),
    dialogue_segments: asArray(source.dialogue_segments).map((value, index) => {
      const segment = asRecord(value)
      return {
        ...segment,
        segment_id: stringValue(segment.segment_id, segment.id) || `dialogue-${index + 1}`,
        exact_text: textValue(segment.exact_text, segment.text),
        delivery: textValue(segment.delivery, segment.direction),
      }
    }),
    visual_beats: asArray(source.visual_beats).map((value, index) => {
      const beat = asRecord(value)
      return {
        ...beat,
        beat_id: stringValue(beat.beat_id, beat.id) || `beat-${index + 1}`,
        start_seconds: finiteNumber(beat.start_seconds),
        end_seconds: finiteNumber(beat.end_seconds),
        visual: textValue(beat.visual, beat.description),
        purpose: textValue(beat.purpose),
      }
    }),
    offer,
  }
}

function fileVersionSignature(dataUrl: string) {
  if (!dataUrl) return ''
  return `${dataUrl.length}:${dataUrl.slice(0, 48)}:${dataUrl.slice(-48)}`
}

function realStoreUploadSignature(images: ScriptImportUploadedReferenceImage[]) {
  return JSON.stringify(images.filter(isRealStoreUpload).map(image => ({
    id: image.id,
    file: fileVersionSignature(image.data_url),
  })))
}

function scriptPreviewFingerprint(
  group: ScriptImportStoreGroup,
  script: ScriptImportScriptDraft,
) {
  return JSON.stringify({
    store: {
      matched_store_id: group.matched_store_id,
      name: group.store.name,
      city: group.store.city,
      industry: group.store.industry,
      description: group.store.description,
      selling_points: group.store.selling_points,
      facts: group.store_facts.map(fact => ({
        id: fact.id,
        label: fact.label,
        value: fact.value,
        category: fact.category,
        confirmed: fact.confirmed,
      })),
    },
    offers: group.offers.map(offer => ({
      id: offer.id,
      name: offer.name,
      price: offer.price,
      duration: offer.duration,
      components: offer.components.map(component => ({
        name: component.name,
        duration: component.duration,
        duration_minutes: component.duration_minutes,
      })),
    })),
    script: {
      id: script.id,
      selected_offer_temp_id: script.selected_offer_temp_id,
      title: script.title,
      style: script.style,
      declared_duration_seconds: script.declared_duration_seconds,
      voiceover: script.voiceover,
      ending_subtitle: script.ending_subtitle,
      visual_notes: script.visual_notes,
      asset_requirements: script.asset_requirements,
      visual_reference_plan: script.visual_reference_plan,
      reference_person_asset_id: script.reference_person_asset_id,
      reference_store_asset_id: script.reference_store_asset_id,
      images: script.uploaded_reference_images.map(image => ({
        id: image.id,
        name: image.name,
        kind: image.kind,
        asset_origin: image.asset_origin,
        reference_role: image.reference_role,
        generated_from_person_asset_id: image.generated_from_person_asset_id,
        generated_from_store_asset_id: image.generated_from_store_asset_id,
        consent_checked: image.consent_checked,
        file: fileVersionSignature(image.data_url),
      })),
      audio: script.uploaded_reference_audio ? {
        name: script.uploaded_reference_audio.name,
        mime_type: script.uploaded_reference_audio.mime_type,
        size_bytes: script.uploaded_reference_audio.size_bytes,
        purpose: script.uploaded_reference_audio.purpose,
        file: fileVersionSignature(script.uploaded_reference_audio.data_url),
      } : null,
    },
  })
}

function storageKey(userId: number) {
  return `light-matrix:script-import:user-${userId}`
}

function rememberBatch(userId: number, id: string) {
  try {
    if (id) localStorage.setItem(storageKey(userId), id)
  } catch {
    // Private browsing can disable local storage. Server recovery still works from the page session.
  }
}

function forgetBatch(userId: number) {
  try {
    localStorage.removeItem(storageKey(userId))
  } catch {
    // Ignore storage failures; resetting the visible page should still work.
  }
}

function savedBatchId(userId: number) {
  try {
    return localStorage.getItem(storageKey(userId)) || ''
  } catch {
    return ''
  }
}

function productionStatus(status: string) {
  return /queued|pending|running|processing|generating|rendering|success|completed|done|partial|failed|cancelled/i.test(status)
}

const TERMINAL_BATCH_STATUSES = new Set([
  'success',
  'completed',
  'done',
  'partial',
  'partial_success',
  'completed_with_errors',
  'failed',
  'cancelled',
  'canceled',
])

function terminalStatus(status: string) {
  return TERMINAL_BATCH_STATUSES.has(status.trim().toLowerCase())
}

function batchStep(batch: ScriptImportBatch): ScriptImportStep {
  return batch.items.length || productionStatus(batch.status) ? 3 : 2
}

function fieldKey(groupId: string, field: string) {
  return `${groupId}:${field}`
}

function scriptFieldKey(groupId: string, scriptId: string, field: string) {
  return `${groupId}:${scriptId}:${field}`
}

function offerFieldKey(groupId: string, offerId: string, field: string) {
  return `${groupId}:${offerId}:${field}`
}

function mentionsMissing(script: ScriptImportScriptDraft, pattern: RegExp) {
  return script.missing_fields.some(field => pattern.test(field.toLowerCase()))
}

function isGeneratedStoryFrame(image: ScriptImportUploadedReferenceImage) {
  return image.kind === 'scene'
    && image.reference_role === 'generated_story_frame'
    && image.asset_origin === 'ai_generated'
    && Boolean(image.data_url)
}

function isRealStoreUpload(image: ScriptImportUploadedReferenceImage) {
  return image.kind === 'scene'
    && image.asset_origin !== 'ai_generated'
    && image.reference_role !== 'generated_story_frame'
    && image.contains_generated_person !== true
    && Boolean(image.data_url)
}

function assetReady(asset: Asset) {
  return (!asset.status || asset.status === 'normal')
    && asset.delivery?.ready === true
    && Boolean(asset.url)
}

function isUsableStoreScene(asset: Asset, storeId: number) {
  return asset.store_id === storeId
    && asset.kind === 'scene'
    && assetReady(asset)
    && !asset.is_platform_asset
    && asset.asset_origin !== 'ai_generated'
}

function isUsableReferencePerson(asset: Asset, storeId: number) {
  return asset.store_id === storeId
    && asset.kind === 'person'
    && assetReady(asset)
    && asset.presenter_usable === true
}

function safeVisualPromptText(value: string) {
  return value
    .replace(/治愈|治好|根治|治疗/g, '日常关怀')
    .replace(/康复|修复|改善|调理|缓解/g, '日常养护')
    .replace(/气血不足/g, '状态疲惫')
    .replace(/催乳/g, '哺乳期支持')
    .replace(/驱寒|渗透全身/g, '温暖舒适感')
    .replace(/(?:瞬间|立刻|马上)(?:见效|变好|恢复)/g, '自然放松')
}

function systemReferencePrompt(group: ScriptImportStoreGroup, script: ScriptImportScriptDraft) {
  const plan = script.visual_reference_plan
  const subjects = safeVisualPromptText(plan.person_subjects.slice(0, 3).join('；'))
    || '一位成年顾客自然体验门店服务'
  const anchors = [
    plan.needs_reference_person
      ? `只把所选${plan.person_role || '主要人物'}身份用于该角色，其他角色必须与其明显不同`
      : '使用不对应真实个人的虚构成年人物；多人画面必须长相、发型、年龄感和服装各不相同，禁止复制脸、克隆人或双胞胎感',
    plan.needs_reference_store
      ? '保持所选门店实拍图的空间、装修和陈设一致'
      : '使用与行业匹配的可信服务空间',
  ].join('；')
  const context = [group.store.name, group.store.industry].filter(Boolean).join(' · ')
  return [
    '9:16 竖屏写实摄影感的本地生活短视频参考画面。',
    `画面内容：${subjects}。`,
    `风格：${safeVisualPromptText(script.style) || '真实、自然、克制'}，柔和自然光，真实肤色，主体动作清楚。`,
    context ? `门店语境：${context}。` : '',
    `${anchors}。`,
    '不生成字幕、价格、二维码、水印、虚构资质或医疗效果对比。',
  ].filter(Boolean).join('')
}

function scriptIssues(
  group: ScriptImportStoreGroup,
  script: ScriptImportScriptDraft,
  assetsByStoreId?: Record<number, Asset[]>,
): FieldIssue[] {
  const issues: FieldIssue[] = []
  if (!group.store.name.trim()) {
    issues.push({ key: fieldKey(group.id, 'store-name'), label: '门店名称' })
  }
  if (!group.store.city.trim()) {
    issues.push({ key: fieldKey(group.id, 'store-city'), label: '所在城市' })
  }
  if (!group.store.industry.trim()) {
    issues.push({ key: fieldKey(group.id, 'store-industry'), label: '行业' })
  }
  if (!script.title.trim()) {
    issues.push({ key: scriptFieldKey(group.id, script.id, 'title'), label: '脚本标题' })
  }
  if (!script.style.trim()) {
    issues.push({ key: scriptFieldKey(group.id, script.id, 'style'), label: '脚本风格' })
  }
  if (!script.voiceover.trim()) {
    issues.push({ key: scriptFieldKey(group.id, script.id, 'voiceover'), label: '口播台词' })
  }
  const offer = group.offers.find(item => item.id === script.selected_offer_temp_id)
  if (group.offers.length && !offer) {
    issues.push({
      key: scriptFieldKey(group.id, script.id, 'selected-offer'),
      label: '推广项目',
    })
  }
  if (offer && !offer.price.trim() && mentionsMissing(script, /price|价格/)) {
    issues.push({ key: offerFieldKey(group.id, offer.id, 'price'), label: '推广价格' })
  }
  if (offer && !offer.duration.trim() && mentionsMissing(script, /duration|时长/)) {
    issues.push({ key: offerFieldKey(group.id, offer.id, 'duration'), label: '项目时长' })
  }
  const uploads = script.uploaded_reference_images
  const uploadKey = scriptFieldKey(group.id, script.id, 'uploads')
  const knownStoreAssets = group.matched_store_id
    && assetsByStoreId
    && Object.prototype.hasOwnProperty.call(assetsByStoreId, group.matched_store_id)
    ? assetsByStoreId[group.matched_store_id]
    : null
  const usableStoreSelection = Boolean(
    script.reference_store_asset_id
    && knownStoreAssets?.some(asset => (
      asset.id === script.reference_store_asset_id
      && isUsableStoreScene(asset, group.matched_store_id || 0)
    )),
  )
  if (
    script.visual_reference_plan.needs_reference_store
    && !usableStoreSelection
    && !uploads.some(isRealStoreUpload)
  ) {
    issues.push({
      key: scriptFieldKey(group.id, script.id, 'store-anchor'),
      label: '门店场景参考图',
    })
  }
  if (
    script.visual_reference_plan.needs_reference_product
    && !uploads.some(image => image.kind === 'product' && image.data_url)
  ) issues.push({ key: uploadKey, label: '指定实物参考图' })
  return issues
}

function storeReferenceValidationPending(
  group: ScriptImportStoreGroup,
  script: ScriptImportScriptDraft,
  assetsByStoreId: Record<number, Asset[]>,
) {
  return Boolean(
    script.visual_reference_plan.needs_reference_store
    && script.reference_store_asset_id
    && group.matched_store_id
    && !Object.prototype.hasOwnProperty.call(assetsByStoreId, group.matched_store_id),
  )
}

function serverMissingIssues(
  group: ScriptImportStoreGroup,
  script: ScriptImportScriptDraft,
  fields: string[],
) {
  const mapped = fields.map(label => {
    if (label.includes('门店名称')) return { key: fieldKey(group.id, 'store-name'), label }
    if (label.includes('城市')) return { key: fieldKey(group.id, 'store-city'), label }
    if (label === '行业' || label.includes('门店行业')) return { key: fieldKey(group.id, 'store-industry'), label }
    if (label.includes('脚本标题')) return { key: scriptFieldKey(group.id, script.id, 'title'), label }
    if (label.includes('脚本风格')) return { key: scriptFieldKey(group.id, script.id, 'style'), label }
    if (label.includes('口播')) return { key: scriptFieldKey(group.id, script.id, 'voiceover'), label }
    if (label.includes('结尾')) return { key: scriptFieldKey(group.id, script.id, 'ending-subtitle'), label }
    if (label.includes('推广项目') || label.includes('团购项目')) {
      return { key: scriptFieldKey(group.id, script.id, 'selected-offer'), label }
    }
    if (label.includes('统一参考音频')) return { key: SHARED_AUDIO_FIELD_KEY, label }
    if (label.includes('音频')) return { key: scriptFieldKey(group.id, script.id, 'audio'), label }
    if (label.includes('门店场景参考图')) {
      return { key: scriptFieldKey(group.id, script.id, 'store-anchor'), label }
    }
    if (label.includes('统一人物参考')) {
      return { key: scriptFieldKey(group.id, script.id, 'person-reference'), label }
    }
    if (label.includes('脚本人物参考画面')) {
      return { key: scriptFieldKey(group.id, script.id, 'generated-story-frame'), label }
    }
    return { key: scriptFieldKey(group.id, script.id, 'uploads'), label }
  })
  return mapped.filter((issue, index) => mapped.findIndex(item => item.key === issue.key) === index)
}

function missingScriptsFromError(reason: unknown) {
  if (!(reason instanceof ApiError)) return []
  return asArray(reason.payload.missing_scripts).map(value => {
    const source = asRecord(value)
    return {
      scriptId: stringValue(source.script_id),
      title: stringValue(source.title),
      fields: stringList(source.missing_fields),
      reason: stringValue(source.reason, source.message),
    }
  }).filter(item => item.scriptId && item.fields.length)
}

function errorText(reason: unknown, fallback: string) {
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function fileData(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error(`${file.name} 读取失败`))
    reader.readAsDataURL(file)
  })
}

function canonicalAudioMime(file: File) {
  const extension = file.name.split('.').pop()?.toLowerCase() || ''
  if (extension === 'mp3') return 'audio/mpeg'
  if (extension === 'wav') return 'audio/wav'
  if (extension === 'm4a') return 'audio/mp4'
  if (extension === 'aac') return 'audio/aac'
  const mime = file.type.toLowerCase()
  if (mime === 'audio/mpeg' || mime === 'audio/mp3') return 'audio/mpeg'
  if (mime === 'audio/wav' || mime === 'audio/x-wav' || mime === 'audio/wave') return 'audio/wav'
  if (mime === 'audio/mp4' || mime === 'audio/x-m4a' || mime === 'audio/m4a') return 'audio/mp4'
  if (mime === 'audio/aac' || mime === 'audio/x-aac') return 'audio/aac'
  return ''
}

async function audioFileData(file: File, mimeType: string) {
  const dataUrl = await fileData(file)
  return dataUrl.replace(/^data:[^;,]+(?=;base64,)/i, `data:${mimeType}`)
}

function dataUrlBytes(value: string) {
  return value.length
}

function batchDataUrlBytes(batch: ScriptImportBatch | null) {
  if (!batch) return 0
  return batch.store_groups.reduce((groupTotal, group) => (
    groupTotal + group.scripts.reduce((scriptTotal, script) => (
      scriptTotal
      + script.uploaded_reference_images.reduce((sum, image) => sum + dataUrlBytes(image.data_url), 0)
      + dataUrlBytes(script.uploaded_reference_audio?.data_url || '')
    ), 0)
  ), 0)
}

function formatFileSize(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)}MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)}KB`
  return `${bytes}B`
}

function itemStatusLabel(item: ScriptImportVideoItem) {
  const normalized = item.status.toLowerCase()
  if (/success|completed|done/.test(normalized)) return '已完成'
  if (/partial/.test(normalized)) return '部分完成'
  if (/failed|error/.test(normalized)) return '生成失败'
  if (/cancelled|canceled/.test(normalized)) return '已取消'
  if (item.required_action || itemNeedsAction(normalized)) return '需要确认'
  if (itemIsRunning(normalized)) return '正在生成'
  return '等待生成'
}

const RUNNING_VIDEO_STATUSES = new Set([
  'created',
  'validating',
  'parsing_brief',
  'generating_scripts',
  'selecting_script',
  'resolving_assets',
  'planning_video',
  'submitting',
  'submitted',
  'generating_media',
  'editing',
  'validating_output',
  'running',
  'processing',
  'generating',
  'rendering',
])

const ACTION_VIDEO_STATUSES = new Set([
  'scripts_ready',
  'awaiting_script_edit',
  'awaiting_materials',
  'awaiting_confirmation',
])

function itemIsRunning(status: string) {
  return RUNNING_VIDEO_STATUSES.has(status.trim().toLowerCase())
}

function itemNeedsAction(status: string) {
  return ACTION_VIDEO_STATUSES.has(status.trim().toLowerCase())
}

function itemState(item: ScriptImportVideoItem) {
  const normalized = item.status.toLowerCase()
  if (/success|completed|done/.test(normalized)) return 'success'
  if (/partial/.test(normalized)) return 'warning'
  if (/failed|error|cancelled|canceled/.test(normalized)) return 'failed'
  if (item.required_action || itemNeedsAction(normalized)) return 'warning'
  if (itemIsRunning(normalized)) return 'running'
  return 'queued'
}

function videoItems(batch: ScriptImportBatch) {
  if (batch.items.length) return batch.items
  const selected = new Set(batch.selected_script_ids)
  return batch.store_groups.flatMap(group => group.scripts
    .filter(script => selected.has(script.id))
    .map(script => ({
      ...script,
      script_id: script.id,
      title: script.title,
      creation_run_id: null,
      required_action: null,
    } satisfies ScriptImportVideoItem)))
}

function workPath(item: ScriptImportVideoItem) {
  if (itemState(item) !== 'success') return ''
  if (item.job_id) return `/jobs?play=${encodeURIComponent(item.job_id)}`
  if (item.work_url) return item.work_url.replace(/^\/react(?=\/|$)/, '') || '/jobs'
  return ''
}

function ScriptImportStages({ current }: { current: ScriptImportStep }) {
  return (
    <nav className="script-import-stages" aria-label="已有脚本成片进度">
      <ol>
        {stages.map(stage => {
          const state = stage.step < current ? 'done' : stage.step === current ? 'current' : 'next'
          return (
            <li key={stage.step} data-state={state} aria-current={state === 'current' ? 'step' : undefined}>
              <span aria-hidden="true">{state === 'done' ? '✓' : stage.step}</span>
              <div>
                <b>{stage.label}</b>
                <small>{stage.detail}</small>
              </div>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

function DraftField({
  label,
  value,
  onChange,
  inputRef,
  placeholder = '',
  required = false,
  multiline = false,
  attention = false,
  wide = false,
  help = '',
  inputType = 'text',
  min,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  inputRef?: RefCallback<HTMLInputElement | HTMLTextAreaElement>
  placeholder?: string
  required?: boolean
  multiline?: boolean
  attention?: boolean
  wide?: boolean
  help?: string
  inputType?: 'text' | 'number'
  min?: number
}) {
  const className = [
    'script-import-field',
    wide ? 'is-wide' : '',
    attention ? 'is-attention' : '',
  ].filter(Boolean).join(' ')
  return (
    <label className={className}>
      <span>
        {label}
        <small>{required ? '必填' : '选填'}</small>
      </span>
      {multiline ? (
        <textarea
          ref={inputRef as RefCallback<HTMLTextAreaElement>}
          className="textarea"
          value={value}
          rows={4}
          placeholder={placeholder}
          aria-invalid={attention || undefined}
          onChange={event => onChange(event.target.value)}
        />
      ) : (
        <input
          ref={inputRef as RefCallback<HTMLInputElement>}
          className="input"
          type={inputType}
          min={min}
          value={value}
          placeholder={placeholder}
          aria-invalid={attention || undefined}
          onChange={event => onChange(event.target.value)}
        />
      )}
      {help && <em>{help}</em>}
    </label>
  )
}

function ReferenceAudioPlayer({
  dataUrl,
  playbackUrl,
}: {
  dataUrl?: string
  playbackUrl?: string
}) {
  const [source, setSource] = useState(dataUrl || '')
  const [error, setError] = useState('')

  useEffect(() => {
    if (dataUrl) {
      setSource(dataUrl)
      setError('')
      return
    }
    if (!playbackUrl) {
      setSource('')
      setError('')
      return
    }
    const controller = new AbortController()
    let objectUrl = ''
    setSource('')
    setError('')
    const token = readToken()
    fetch(playbackUrl, {
      signal: controller.signal,
      cache: 'no-store',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then(response => {
        if (!response.ok) throw new Error('参考音频暂时无法读取')
        return response.blob()
      })
      .then(blob => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setSource(objectUrl)
      })
      .catch(reason => {
        if (reason instanceof DOMException && reason.name === 'AbortError') return
        setError(errorText(reason, '参考音频暂时无法读取'))
      })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [dataUrl, playbackUrl])

  if (source) {
    return <audio controls preload="metadata" src={source}>当前浏览器不支持音频播放。</audio>
  }
  return <small className="script-import-audio-playback-status">{error || '正在准备试听…'}</small>
}

export function ScriptImportPage({ me }: { me: MeResponse }) {
  const [step, setStep] = useState<ScriptImportStep>(1)
  const [sourceText, setSourceText] = useState('')
  const [batch, setBatch] = useState<ScriptImportBatch | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [starting, setStarting] = useState(false)
  const [recovering, setRecovering] = useState(false)
  const [sourceError, setSourceError] = useState('')
  const [reviewError, setReviewError] = useState('')
  const [pollError, setPollError] = useState('')
  const [expandedScripts, setExpandedScripts] = useState<Set<string>>(() => new Set())
  const [attentionFields, setAttentionFields] = useState<Set<string>>(() => new Set())
  const [uploadErrors, setUploadErrors] = useState<Record<string, string>>({})
  const [uploadKinds, setUploadKinds] = useState<Record<string, ScriptImportReferenceImageKind>>({})
  const [personConsents, setPersonConsents] = useState<Record<string, boolean>>({})
  const [audioPurposes, setAudioPurposes] = useState<Record<string, ScriptImportReferenceAudioPurpose>>({})
  const [sharedReferenceAudio, setSharedReferenceAudio] = useState<ScriptImportUploadedReferenceAudio | null>(null)
  const [sharedAudioPurpose, setSharedAudioPurpose] = useState<ScriptImportReferenceAudioPurpose>('voice_style')
  const [sharedAudioError, setSharedAudioError] = useState('')
  const [scriptPreviews, setScriptPreviews] = useState<Record<string, ScriptPreviewEntry>>({})
  const [previewErrors, setPreviewErrors] = useState<Record<string, ScriptPreviewError>>({})
  const [previewingIds, setPreviewingIds] = useState<Set<string>>(() => new Set())
  const [assetsByStoreId, setAssetsByStoreId] = useState<Record<number, Asset[]>>({})
  const [assetLibraryErrors, setAssetLibraryErrors] = useState<Record<number, string>>({})
  const [loadingAssetStoreIds, setLoadingAssetStoreIds] = useState<Set<number>>(() => new Set())
  const [generatingReferenceImageIds, setGeneratingReferenceImageIds] = useState<Set<string>>(() => new Set())
  const [referenceImageErrors, setReferenceImageErrors] = useState<Record<string, string>>({})
  const [referenceImageNotices, setReferenceImageNotices] = useState<Record<string, string>>({})
  const [referenceImagePrompts, setReferenceImagePrompts] = useState<Record<string, string>>({})
  const [retryingCreationRunIds, setRetryingCreationRunIds] = useState<Set<string>>(() => new Set())
  const [reopeningForEdit, setReopeningForEdit] = useState(false)
  const fieldRefs = useRef(new Map<string, HTMLInputElement | HTMLTextAreaElement>())
  const uploadRefs = useRef(new Map<string, HTMLElement>())
  const batchRef = useRef<ScriptImportBatch | null>(null)
  const referenceGenerationRequestIds = useRef(new Map<string, string>())

  const selectedIds = useMemo(() => {
    if (!batch?.selected_script_ids.length) return []
    const requested = new Set(batch.selected_script_ids)
    return batch.store_groups.flatMap(group => group.scripts
      .filter(script => (
        requested.has(script.id)
        && !scriptIssues(group, script, assetsByStoreId).length
      ))
      .map(script => script.id))
  }, [assetsByStoreId, batch])
  const selectedCount = selectedIds.length
  const items = useMemo(() => batch ? videoItems(batch) : [], [batch])
  const terminal = Boolean(batch && terminalStatus(batch.status))
  const completedCount = items.filter(item => itemState(item) === 'success').length
  const selectedScripts = useMemo(() => batch?.store_groups.flatMap(group => (
    group.scripts.filter(script => selectedIds.includes(script.id))
  )) || [], [batch, selectedIds])
  const needsSharedReferenceAudio = selectedCount >= 2
    && selectedScripts.some(script => !script.uploaded_reference_audio?.data_url)
  const uploadPayloadBytes = useMemo(() => (
    batchDataUrlBytes(batch)
    + (needsSharedReferenceAudio ? dataUrlBytes(sharedReferenceAudio?.data_url || '') : 0)
  ), [batch, needsSharedReferenceAudio, sharedReferenceAudio])
  const assetStoreIdsKey = useMemo(() => Array.from(new Set(
    batch?.store_groups
      .map(group => group.matched_store_id)
      .filter((storeId): storeId is number => Boolean(storeId)) || [],
  )).sort((left, right) => left - right).join(','), [batch])
  const previewFingerprints = useMemo(() => {
    const next = new Map<string, string>()
    batch?.store_groups.forEach(group => group.scripts.forEach(script => {
      next.set(script.id, scriptPreviewFingerprint(group, script))
    }))
    return next
  }, [batch])

  useEffect(() => {
    batchRef.current = batch
    setScriptPreviews(current => {
      let changed = false
      const next: Record<string, ScriptPreviewEntry> = {}
      Object.entries(current).forEach(([scriptId, entry]) => {
        if (previewFingerprints.get(scriptId) === entry.fingerprint) next[scriptId] = entry
        else changed = true
      })
      return changed ? next : current
    })
    setPreviewErrors(current => {
      let changed = false
      const next: Record<string, ScriptPreviewError> = {}
      Object.entries(current).forEach(([scriptId, entry]) => {
        if (previewFingerprints.get(scriptId) === entry.fingerprint) next[scriptId] = entry
        else changed = true
      })
      return changed ? next : current
    })
  }, [batch, previewFingerprints])

  useEffect(() => {
    if (step !== 2 || !assetStoreIdsKey) return
    const storeIds = assetStoreIdsKey.split(',').map(Number).filter(Boolean)
    const controller = new AbortController()
    setAssetsByStoreId(current => {
      const next = { ...current }
      storeIds.forEach(storeId => { delete next[storeId] })
      return next
    })
    setLoadingAssetStoreIds(current => new Set([...current, ...storeIds]))
    void Promise.all(storeIds.map(async storeId => {
      try {
        const response = await api<AssetsResponse>(
          `/api/assets?store_id=${encodeURIComponent(storeId)}`,
          { cache: 'no-store', signal: controller.signal },
        )
        if (controller.signal.aborted) return
        setAssetsByStoreId(current => ({ ...current, [storeId]: response.items || [] }))
        setAssetLibraryErrors(current => ({ ...current, [storeId]: '' }))
      } catch (reason) {
        if (reason instanceof DOMException && reason.name === 'AbortError') return
        setAssetsByStoreId(current => ({ ...current, [storeId]: [] }))
        setAssetLibraryErrors(current => ({
          ...current,
          [storeId]: errorText(reason, '门店素材暂时读取失败'),
        }))
      } finally {
        if (!controller.signal.aborted) {
          setLoadingAssetStoreIds(current => {
            const next = new Set(current)
            next.delete(storeId)
            return next
          })
        }
      }
    }))
    return () => controller.abort()
  }, [assetStoreIdsKey, step])

  useEffect(() => {
    setBatch(current => {
      if (!current?.selected_script_ids.length) return current
      const validSelectedIds = current.selected_script_ids.filter(scriptId => {
        const group = current.store_groups.find(item => item.scripts.some(script => script.id === scriptId))
        const script = group?.scripts.find(item => item.id === scriptId)
        return Boolean(group && script && (
          storeReferenceValidationPending(group, script, assetsByStoreId)
          || !scriptIssues(group, script, assetsByStoreId).length
        ))
      })
      return validSelectedIds.length === current.selected_script_ids.length
        ? current
        : { ...current, selected_script_ids: validSelectedIds }
    })
  }, [assetsByStoreId])

  useEffect(() => {
    const storedBatchId = savedBatchId(me.user.id)
    const controller = new AbortController()
    setRecovering(true)
    const recoverLatestBatch = async () => {
      let recovered: ScriptImportBatch | null = null
      if (storedBatchId) {
        try {
          const response = await api<unknown>(
            `/api/script-imports/${encodeURIComponent(storedBatchId)}`,
            { signal: controller.signal, cache: 'no-store' },
          )
          recovered = normalizeBatch(response)
          if (!recovered.id) forgetBatch(me.user.id)
        } catch (reason) {
          if (reason instanceof ApiError && reason.status === 404) {
            forgetBatch(me.user.id)
          } else {
            throw reason
          }
        }
      }
      if (!recovered?.id) {
        const response = asRecord(await api<unknown>('/api/script-imports', {
          signal: controller.signal,
          cache: 'no-store',
        }))
        recovered = asArray(response.items)
          .map(item => normalizeBatch(item))
          .find(item => item.id) || null
      }
      if (!recovered?.id) return
      rememberBatch(me.user.id, recovered.id)
      setBatch(recovered)
      setSharedReferenceAudio(recovered.shared_reference_audio || null)
      setSharedAudioPurpose(recovered.shared_reference_audio?.purpose || 'voice_style')
      setSourceText(recovered.source_text)
      setExpandedScripts(new Set(recovered.store_groups.flatMap(group => (
        group.scripts.slice(0, 1).map(script => script.id)
      ))))
      setStep(batchStep(recovered))
    }
    void recoverLatestBatch()
      .catch(reason => {
        if (reason instanceof DOMException && reason.name === 'AbortError') return
        setSourceError('上次任务暂时没能恢复，你仍可以重新粘贴脚本。')
      })
      .finally(() => {
        if (!controller.signal.aborted) setRecovering(false)
      })
    return () => controller.abort()
  }, [me.user.id])

  useEffect(() => {
    if (step !== 3 || !batch?.id || terminal) return
    let disposed = false
    const refresh = async () => {
      try {
        const response = await api<unknown>(
          `/api/script-imports/${encodeURIComponent(batch.id)}`,
          { cache: 'no-store' },
        )
        if (disposed) return
        setBatch(current => normalizeBatch(response, current))
        setPollError('')
      } catch (reason) {
        if (!disposed) setPollError(errorText(reason, '成片状态暂时刷新失败'))
      }
    }
    const timer = window.setInterval(() => void refresh(), 3000)
    return () => {
      disposed = true
      window.clearInterval(timer)
    }
  }, [batch?.id, step, terminal])

  useEffect(() => {
    if (needsSharedReferenceAudio) return
    setSharedAudioError('')
    setReviewError(current => current.includes('统一参考音频') ? '' : current)
    setAttentionFields(current => {
      if (!current.has(SHARED_AUDIO_FIELD_KEY)) return current
      const next = new Set(current)
      next.delete(SHARED_AUDIO_FIELD_KEY)
      return next
    })
  }, [needsSharedReferenceAudio])

  function inputRef(key: string): RefCallback<HTMLInputElement | HTMLTextAreaElement> {
    return node => {
      if (node) fieldRefs.current.set(key, node)
      else fieldRefs.current.delete(key)
    }
  }

  async function refreshStoreAssets(storeId: number) {
    setLoadingAssetStoreIds(current => new Set(current).add(storeId))
    setAssetLibraryErrors(current => ({ ...current, [storeId]: '' }))
    try {
      const response = await api<AssetsResponse>(
        `/api/assets?store_id=${encodeURIComponent(storeId)}`,
        { cache: 'no-store' },
      )
      setAssetsByStoreId(current => ({ ...current, [storeId]: response.items || [] }))
    } catch (reason) {
      setAssetLibraryErrors(current => ({
        ...current,
        [storeId]: errorText(reason, '门店素材暂时读取失败'),
      }))
    } finally {
      setLoadingAssetStoreIds(current => {
        const next = new Set(current)
        next.delete(storeId)
        return next
      })
    }
  }

  function markGeneratedFramesStale(scriptIds: string[]) {
    const staleIds = scriptIds.filter(scriptId => batch?.store_groups.some(group => (
      group.scripts.some(script => script.id === scriptId && script.uploaded_reference_images.some(isGeneratedStoryFrame))
    )))
    if (!staleIds.length) return
    setReferenceImageNotices(current => {
      const next = { ...current }
      staleIds.forEach(scriptId => {
        next[scriptId] = '画面相关信息已变化，旧的 AI 剧情图已移除，请按新内容重新生成。'
      })
      return next
    })
    setReferenceImagePrompts(current => {
      const next = { ...current }
      staleIds.forEach(scriptId => { next[scriptId] = '' })
      return next
    })
  }

  function clearAttention(key: string, value: string) {
    if (!value.trim()) return
    setAttentionFields(current => {
      if (!current.has(key)) return current
      const next = new Set(current)
      next.delete(key)
      return next
    })
  }

  function focusIssue(scriptId: string | null, issues: FieldIssue[]) {
    if (!issues.length) return
    if (scriptId) setExpandedScripts(current => new Set(current).add(scriptId))
    setAttentionFields(current => {
      const next = new Set(current)
      issues.forEach(issue => next.add(issue.key))
      return next
    })
    window.setTimeout(() => {
      const target = fieldRefs.current.get(issues[0].key) || uploadRefs.current.get(issues[0].key)
      target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      target?.focus({ preventScroll: true })
    }, 40)
  }

  async function analyze() {
    const trimmed = sourceText.trim()
    if (!trimmed) {
      setSourceError('请先粘贴至少一条完整脚本。')
      return
    }
    if (sourceText.length > MAX_SOURCE_LENGTH) {
      setSourceError(`一次最多识别 ${MAX_SOURCE_LENGTH.toLocaleString('zh-CN')} 个字，请拆成两包再提交。`)
      return
    }
    setAnalyzing(true)
    setSourceError('')
    try {
      const response = await api<unknown>('/api/script-imports/analyze', {
        method: 'POST',
        body: JSON.stringify({ text: trimmed }),
      })
      const next = normalizeBatch(response)
      if (!next.id) throw new Error('识别结果缺少批次编号，请稍后重试')
      setScriptPreviews({})
      setPreviewErrors({})
      setPreviewingIds(new Set())
      setReferenceImageErrors({})
      setReferenceImageNotices({})
      setReferenceImagePrompts({})
      setGeneratingReferenceImageIds(new Set())
      referenceGenerationRequestIds.current.clear()
      setBatch({ ...next, source_text: next.source_text || trimmed })
      setSharedReferenceAudio(next.shared_reference_audio || null)
      setSharedAudioPurpose(next.shared_reference_audio?.purpose || 'voice_style')
      setSharedAudioError('')
      setExpandedScripts(new Set(next.store_groups.flatMap(group => (
        group.scripts.slice(0, 1).map(script => script.id)
      ))))
      setAttentionFields(new Set())
      setReviewError('')
      rememberBatch(me.user.id, next.id)
      setStep(2)
    } catch (reason) {
      setSourceError(errorText(reason, '脚本暂时没识别出来，请稍后重试'))
    } finally {
      setAnalyzing(false)
    }
  }

  function updateStore(groupId: string, field: EditableFieldName, value: string) {
    if (!batch) return
    const key = fieldKey(groupId, field === 'name' ? 'store-name' : `store-${field}`)
    const clearsExistingStoreBinding = field === 'name' || field === 'city'
    const sourceGroup = batch.store_groups.find(group => group.id === groupId)
    const promptChanged = field === 'name' || field === 'industry'
    const affectedScriptIds = sourceGroup?.scripts.filter(script => (
      clearsExistingStoreBinding
      || (promptChanged && script.uploaded_reference_images.some(isGeneratedStoryFrame))
    )).map(script => script.id) || []
    if (promptChanged || clearsExistingStoreBinding) markGeneratedFramesStale(affectedScriptIds)
    setBatch(current => {
      if (!current) return current
      return {
        ...current,
        selected_script_ids: current.selected_script_ids.filter(id => (
          !affectedScriptIds.includes(id)
          && !((field === 'name' || field === 'city' || field === 'industry')
            && !value.trim()
            && current.store_groups.find(group => group.id === groupId)?.scripts.some(script => script.id === id))
        )),
        store_groups: current.store_groups.map(group => group.id === groupId
          ? {
            ...group,
            matched_store_id: clearsExistingStoreBinding ? null : group.matched_store_id,
            store: {
              ...group.store,
              [field]: value,
              ...(clearsExistingStoreBinding ? { matched_store_id: null } : {}),
            },
            scripts: group.scripts.map(script => ({
              ...script,
              ...(clearsExistingStoreBinding ? {
                reference_person_asset_id: null,
                reference_store_asset_id: null,
              } : {}),
              uploaded_reference_images: promptChanged || clearsExistingStoreBinding
                ? script.uploaded_reference_images.filter(
                  image => image.reference_role !== 'generated_story_frame',
                )
                : script.uploaded_reference_images,
            })),
          }
          : group),
      }
    })
    clearAttention(key, value)
  }

  function updateStoreFact(
    groupId: string,
    factId: string,
    field: 'label' | 'value',
    value: string,
  ) {
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        store_facts: group.store_facts.map(fact => fact.id === factId
          ? { ...fact, [field]: value, confirmed: true }
          : fact),
      } : group),
    } : current)
  }

  function addStoreFact(groupId: string) {
    const id = typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `fact-${Date.now()}`
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        store_facts: [...group.store_facts, {
          id,
          label: '',
          value: '',
          category: 'other',
          source_text: '',
          confirmed: true,
        }],
      } : group),
    } : current)
  }

  function removeStoreFact(groupId: string, factId: string) {
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        store_facts: group.store_facts.filter(fact => fact.id !== factId),
      } : group),
    } : current)
  }

  function updateOffer(groupId: string, offerId: string, field: OfferFieldName, value: string) {
    if (!batch) return
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        offers: group.offers.map(offer => offer.id === offerId ? { ...offer, [field]: value } : offer),
      } : group),
    } : current)
    clearAttention(offerFieldKey(groupId, offerId, field), value)
  }

  function updateOfferComponents(groupId: string, offerId: string, value: string) {
    if (!batch) return
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        offers: group.offers.map(offer => offer.id === offerId ? {
          ...offer,
          components: componentsFromText(value, offer.components),
        } : offer),
      } : group),
    } : current)
  }

  function addOffer(groupId: string) {
    const id = typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `offer-${Date.now()}`
    setBatch(current => current ? {
      ...current,
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        offers: [...group.offers, {
          id,
          name: '',
          price: '',
          duration: '',
          components: [],
          needs_confirmation: [],
        }],
      } : group),
    } : current)
  }

  function removeOffer(groupId: string, offerId: string) {
    setBatch(current => current ? {
      ...current,
      selected_script_ids: current.selected_script_ids.filter(scriptId => {
        const group = current.store_groups.find(item => item.id === groupId)
        const script = group?.scripts.find(item => item.id === scriptId)
        return script?.selected_offer_temp_id !== offerId
      }),
      store_groups: current.store_groups.map(group => group.id === groupId ? {
        ...group,
        offers: group.offers.filter(offer => offer.id !== offerId),
        scripts: group.scripts.map(script => script.selected_offer_temp_id === offerId
          ? { ...script, selected_offer_temp_id: '' }
          : script),
      } : group),
    } : current)
  }

  function updateSelectedOffer(groupId: string, scriptId: string, offerId: string) {
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const updatedScript = sourceScript
        ? { ...sourceScript, selected_offer_temp_id: offerId }
        : null
      const hasIssues = Boolean(
        sourceGroup
        && updatedScript
        && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length,
      )
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId
            ? { ...script, selected_offer_temp_id: offerId }
            : script),
        } : group),
      }
    })
    clearAttention(scriptFieldKey(groupId, scriptId, 'selected-offer'), offerId)
  }

  function updateScript(groupId: string, scriptId: string, field: ScriptFieldName, value: string) {
    const affectsGeneratedFrame = field === 'style' || field === 'visual_notes'
    if (affectsGeneratedFrame) markGeneratedFramesStale([scriptId])
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const editedScript = sourceScript ? { ...sourceScript, [field]: value } : null
      const updatedScript = editedScript && field === 'visual_notes'
        ? replanVisualReferences(editedScript)
        : editedScript && affectsGeneratedFrame
          ? {
            ...editedScript,
            uploaded_reference_images: editedScript.uploaded_reference_images.filter(
              image => image.reference_role !== 'generated_story_frame',
            ),
          }
          : editedScript
      const hasIssues = Boolean(sourceGroup && updatedScript && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length)
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId && updatedScript
            ? updatedScript
            : script),
        } : group),
      }
    })
    if (affectsGeneratedFrame) {
      setReferenceImageErrors(current => ({ ...current, [scriptId]: '' }))
      setReferenceImagePrompts(current => ({ ...current, [scriptId]: '' }))
    }
    const keyName = field === 'ending_subtitle' ? 'ending-subtitle' : field
    clearAttention(scriptFieldKey(groupId, scriptId, keyName), value)
  }

  function updateAsset(groupId: string, scriptId: string, field: AssetFieldName, value: string) {
    const affectsGeneratedFrame = field === 'person' || field === 'scene' || field === 'reference_images'
    if (affectsGeneratedFrame) markGeneratedFramesStale([scriptId])
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const editedScript = sourceScript ? {
        ...sourceScript,
        asset_requirements: { ...sourceScript.asset_requirements, [field]: value },
      } : null
      const updatedScript = editedScript
        ? replanVisualReferences(editedScript, affectsGeneratedFrame)
        : null
      const hasIssues = Boolean(sourceGroup && updatedScript && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length)
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId && updatedScript
            ? updatedScript
            : script),
        } : group),
      }
    })
    if (affectsGeneratedFrame) {
      setReferenceImageErrors(current => ({ ...current, [scriptId]: '' }))
      setReferenceImagePrompts(current => ({ ...current, [scriptId]: '' }))
    }
    clearAttention(scriptFieldKey(groupId, scriptId, `asset-${field}`), value)
  }

  function updateReferenceAssetId(
    groupId: string,
    scriptId: string,
    field: 'reference_person_asset_id' | 'reference_store_asset_id',
    assetId: number | null,
  ) {
    markGeneratedFramesStale([scriptId])
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const updatedScript = sourceScript ? {
        ...sourceScript,
        [field]: assetId,
        uploaded_reference_images: sourceScript.uploaded_reference_images.filter(
          image => image.reference_role !== 'generated_story_frame',
        ),
      } : null
      const hasIssues = Boolean(sourceGroup && updatedScript && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length)
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId && updatedScript
            ? updatedScript
            : script),
        } : group),
      }
    })
    setReferenceImageErrors(current => ({ ...current, [scriptId]: '' }))
    setReferenceImagePrompts(current => ({ ...current, [scriptId]: '' }))
    const attentionKey = scriptFieldKey(
      groupId,
      scriptId,
      field === 'reference_person_asset_id' ? 'person-reference' : 'store-anchor',
    )
    if (assetId) clearAttention(attentionKey, String(assetId))
  }

  async function generateReferenceImage(groupId: string, scriptId: string) {
    const currentBatch = batchRef.current
    const group = currentBatch?.store_groups.find(item => item.id === groupId)
    const script = group?.scripts.find(item => item.id === scriptId)
    if (!currentBatch || !group || !script) return

    const knownAssets = group.matched_store_id
      && Object.prototype.hasOwnProperty.call(assetsByStoreId, group.matched_store_id)
      ? assetsByStoreId[group.matched_store_id]
      : null
    const usableStoreSelection = Boolean(
      script.reference_store_asset_id
      && (!knownAssets || knownAssets.some(asset => (
        asset.id === script.reference_store_asset_id
        && isUsableStoreScene(asset, group.matched_store_id || 0)
      ))),
    )
    const usablePersonSelection = Boolean(
      script.reference_person_asset_id
      && (!knownAssets || knownAssets.some(asset => (
        asset.id === script.reference_person_asset_id
        && isUsableReferencePerson(asset, group.matched_store_id || 0)
      ))),
    )
    const missing: FieldIssue[] = []
    if (
      script.visual_reference_plan.needs_reference_store
      && !usableStoreSelection
      && !script.uploaded_reference_images.some(isRealStoreUpload)
    ) {
      missing.push({
        key: scriptFieldKey(group.id, script.id, 'store-anchor'),
        label: '门店场景参考图',
      })
    }
    if (
      script.visual_reference_plan.needs_reference_person
      && !usablePersonSelection
    ) {
      missing.push({
        key: scriptFieldKey(group.id, script.id, 'person-reference'),
        label: '统一人物参考',
      })
    }
    if (missing.length) {
      const message = `生成前请先补充${missing.map(item => item.label).join('、')}。`
      setReferenceImageErrors(current => ({ ...current, [scriptId]: message }))
      focusIssue(scriptId, missing)
      return
    }

    const fingerprint = scriptPreviewFingerprint(group, script)
    const requestKey = `${currentBatch.id}:${script.id}:${fingerprint}`
    let requestId = referenceGenerationRequestIds.current.get(requestKey)
    if (!requestId) {
      const randomPart = typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID().replace(/-/g, '')
        : `${Date.now()}_${Math.random().toString(36).slice(2)}`
      requestId = `script_ref_${randomPart}`
      referenceGenerationRequestIds.current.set(requestKey, requestId)
    }

    setGeneratingReferenceImageIds(current => new Set(current).add(scriptId))
    setReferenceImageErrors(current => ({ ...current, [scriptId]: '' }))
    try {
      const response = asRecord(await api<unknown>(
        `/api/script-imports/${encodeURIComponent(currentBatch.id)}/reference-images/generate`,
        {
          method: 'POST',
          body: JSON.stringify({
            request_id: requestId,
            script_id: script.id,
            store_groups: serializedGroups(currentBatch.store_groups),
          }),
        },
      ))
      const generatedImage = uploadedReferenceImages([response.image])[0]
      if (!generatedImage || !isGeneratedStoryFrame(generatedImage)) {
        throw new Error('AI 已响应，但返回的参考画面无法读取，请重试')
      }

      const latestBatch = batchRef.current || currentBatch
      const latestScript = latestBatch.store_groups
        .find(item => item.id === groupId)?.scripts
        .find(item => item.id === scriptId) || script
      const oldGeneratedBytes = latestScript.uploaded_reference_images
        .filter(image => image.reference_role === 'generated_story_frame')
        .reduce((sum, image) => sum + dataUrlBytes(image.data_url), 0)
      const nextPayloadBytes = batchDataUrlBytes(latestBatch)
        + dataUrlBytes(sharedReferenceAudio?.data_url || '')
        - oldGeneratedBytes
        + dataUrlBytes(generatedImage.data_url)
      if (nextPayloadBytes > MAX_BATCH_DATA_URL_BYTES) {
        setReferenceImageErrors(current => ({
          ...current,
          [scriptId]: `AI 画面已生成，但加入后整批参考文件会超过 24MB（预计 ${formatFileSize(nextPayloadBytes)}）。请先删除或压缩其他参考文件，再点击生成按钮；系统会复用刚才的结果。`,
        }))
        return
      }

      setBatch(current => {
        if (!current) return current
        return {
          ...current,
          store_groups: current.store_groups.map(currentGroup => currentGroup.id === groupId ? {
            ...currentGroup,
            scripts: currentGroup.scripts.map(currentScript => currentScript.id === scriptId ? {
              ...currentScript,
              visual_reference_plan: normalizeVisualReferencePlan(
                response.visual_reference_plan,
                currentScript,
              ),
              uploaded_reference_images: [
                ...currentScript.uploaded_reference_images.filter(
                  image => image.reference_role !== 'generated_story_frame',
                ),
                generatedImage,
              ],
            } : currentScript),
          } : currentGroup),
        }
      })
      setReferenceImagePrompts(current => ({
        ...current,
        [scriptId]: stringValue(response.prompt) || systemReferencePrompt(group, script),
      }))
      setReferenceImageNotices(current => ({ ...current, [scriptId]: '' }))
      clearAttention(
        scriptFieldKey(group.id, script.id, 'generated-story-frame'),
        'generated',
      )
    } catch (reason) {
      referenceGenerationRequestIds.current.delete(requestKey)
      setReferenceImageErrors(current => ({
        ...current,
        [scriptId]: errorText(reason, 'AI 参考画面暂时生成失败，请稍后重试'),
      }))
    } finally {
      setGeneratingReferenceImageIds(current => {
        const next = new Set(current)
        next.delete(scriptId)
        return next
      })
    }
  }

  function updateUploadedReferenceImages(
    groupId: string,
    scriptId: string,
    images: ScriptImportUploadedReferenceImage[],
  ) {
    const previousScript = batch?.store_groups
      .find(group => group.id === groupId)?.scripts
      .find(script => script.id === scriptId)
    const realStoreChanged = Boolean(previousScript)
      && realStoreUploadSignature(previousScript?.uploaded_reference_images || [])
        !== realStoreUploadSignature(images)
    if (realStoreChanged) markGeneratedFramesStale([scriptId])
    const effectiveImages = realStoreChanged
      ? images.filter(image => image.reference_role !== 'generated_story_frame')
      : images
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const updatedScript = sourceScript ? { ...sourceScript, uploaded_reference_images: effectiveImages } : null
      const hasIssues = Boolean(sourceGroup && updatedScript && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length)
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId
            ? { ...script, uploaded_reference_images: effectiveImages }
            : script),
        } : group),
      }
    })
    const sourceGroup = batch?.store_groups.find(group => group.id === groupId)
    const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
    const updatedScript = sourceScript ? { ...sourceScript, uploaded_reference_images: effectiveImages } : null
    const uploadKey = scriptFieldKey(groupId, scriptId, 'uploads')
    const hasUploadIssue = Boolean(
      sourceGroup
      && updatedScript
      && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).some(issue => issue.key === uploadKey),
    )
    if (!hasUploadIssue) {
      clearAttention(scriptFieldKey(groupId, scriptId, 'uploads'), 'uploaded')
    }
  }

  async function addReferenceImages(
    groupId: string,
    script: ScriptImportScriptDraft,
    event: ChangeEvent<HTMLInputElement>,
  ) {
    const input = event.currentTarget
    const files = Array.from(input.files || [])
    input.value = ''
    if (!files.length) return
    const uploadKey = `${groupId}:${script.id}`
    const kind = uploadKinds[uploadKey] || 'scene'
    const consentChecked = Boolean(personConsents[uploadKey])
    if (kind === 'person' && !consentChecked) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: '上传人物图片前，请先确认已获得本人授权。',
      }))
      return
    }
    const oversized = files.find(file => file.size > MAX_REFERENCE_IMAGE_BYTES)
    if (oversized) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: `${oversized.name} 超过 4MB，请先压缩后上传。`,
      }))
      return
    }
    const unsupported = files.find(file => !['image/jpeg', 'image/png', 'image/webp'].includes(file.type.toLowerCase()))
    if (unsupported) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: `${unsupported.name} 不是 JPG、PNG 或 WebP 图片。`,
      }))
      return
    }
    const manualImageCount = script.uploaded_reference_images.filter(
      image => image.reference_role !== 'generated_story_frame',
    ).length
    const remaining = MAX_REFERENCE_IMAGES - manualImageCount
    if (remaining <= 0) {
      setUploadErrors(current => ({ ...current, [uploadKey]: `每条脚本最多 ${MAX_REFERENCE_IMAGES} 张参考图。` }))
      return
    }
    try {
      const urls = await Promise.all(files.slice(0, remaining).map(fileData))
      const nextPayloadBytes = uploadPayloadBytes + urls.reduce((sum, value) => sum + dataUrlBytes(value), 0)
      if (nextPayloadBytes > MAX_BATCH_DATA_URL_BYTES) {
        setUploadErrors(current => ({
          ...current,
          [uploadKey]: `整批参考文件将超过 24MB（当前 ${formatFileSize(uploadPayloadBytes)}），请减少或压缩后再上传。`,
        }))
        return
      }
      const nextImages = urls.map((dataUrl, index) => ({
        id: `${script.id}-upload-${Date.now()}-${index + 1}`,
        name: files[index]?.name || `参考图片 ${index + 1}`,
        kind,
        data_url: dataUrl,
        consent_checked: kind === 'person' ? consentChecked : false,
        asset_origin: 'merchant_upload',
        reference_role: kind === 'scene'
          ? 'store_scene'
          : kind === 'product'
            ? 'project_detail'
            : undefined,
      } satisfies ScriptImportUploadedReferenceImage))
      updateUploadedReferenceImages(
        groupId,
        script.id,
        [...script.uploaded_reference_images, ...nextImages],
      )
      setUploadErrors(current => ({ ...current, [uploadKey]: files.length > remaining
        ? `已添加 ${remaining} 张；每条脚本最多 ${MAX_REFERENCE_IMAGES} 张。`
        : '' }))
      if (kind === 'scene') {
        clearAttention(scriptFieldKey(groupId, script.id, 'store-anchor'), 'uploaded')
        setReferenceImageErrors(current => ({ ...current, [script.id]: '' }))
      }
    } catch (reason) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: errorText(reason, '参考图读取失败'),
      }))
    }
  }

  function updateUploadedReferenceAudio(
    groupId: string,
    scriptId: string,
    audio: ScriptImportUploadedReferenceAudio | null,
  ) {
    setBatch(current => {
      if (!current) return current
      const sourceGroup = current.store_groups.find(group => group.id === groupId)
      const sourceScript = sourceGroup?.scripts.find(script => script.id === scriptId)
      const updatedScript = sourceScript ? { ...sourceScript, uploaded_reference_audio: audio } : null
      const hasIssues = Boolean(sourceGroup && updatedScript && scriptIssues(sourceGroup, updatedScript, assetsByStoreId).length)
      return {
        ...current,
        selected_script_ids: hasIssues
          ? current.selected_script_ids.filter(id => id !== scriptId)
          : current.selected_script_ids,
        store_groups: current.store_groups.map(group => group.id === groupId ? {
          ...group,
          scripts: group.scripts.map(script => script.id === scriptId
            ? { ...script, uploaded_reference_audio: audio }
            : script),
        } : group),
      }
    })
    if (audio?.data_url) {
      clearAttention(scriptFieldKey(groupId, scriptId, 'audio'), 'uploaded')
    }
  }

  async function addReferenceAudio(
    groupId: string,
    script: ScriptImportScriptDraft,
    event: ChangeEvent<HTMLInputElement>,
  ) {
    const input = event.currentTarget
    const file = input.files?.[0]
    input.value = ''
    if (!file) return
    const uploadKey = `${groupId}:${script.id}:audio`
    const mimeType = canonicalAudioMime(file)
    if (!mimeType) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: '仅支持 MP3、WAV、M4A 或 AAC 音频。',
      }))
      return
    }
    if (file.size > MAX_REFERENCE_AUDIO_BYTES) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: `${file.name} 超过 15MB，请压缩或截取后上传。`,
      }))
      return
    }
    try {
      const dataUrl = await audioFileData(file, mimeType)
      const previousBytes = dataUrlBytes(script.uploaded_reference_audio?.data_url || '')
      const nextPayloadBytes = uploadPayloadBytes - previousBytes + dataUrlBytes(dataUrl)
      if (nextPayloadBytes > MAX_BATCH_DATA_URL_BYTES) {
        setUploadErrors(current => ({
          ...current,
          [uploadKey]: `整批参考文件将超过 24MB（当前 ${formatFileSize(uploadPayloadBytes)}），请压缩音频或减少图片。`,
        }))
        return
      }
      updateUploadedReferenceAudio(groupId, script.id, {
        name: file.name,
        mime_type: mimeType,
        data_url: dataUrl,
        size_bytes: file.size,
        purpose: audioPurposes[uploadKey] || 'voice_style',
      })
      setUploadErrors(current => ({ ...current, [uploadKey]: '' }))
    } catch (reason) {
      setUploadErrors(current => ({
        ...current,
        [uploadKey]: errorText(reason, '参考音频读取失败'),
      }))
    }
  }

  async function addSharedReferenceAudio(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    input.value = ''
    if (!file) return
    const mimeType = canonicalAudioMime(file)
    if (!mimeType) {
      setSharedAudioError('仅支持 MP3、WAV、M4A 或 AAC 音频。')
      return
    }
    if (file.size > MAX_REFERENCE_AUDIO_BYTES) {
      setSharedAudioError(`${file.name} 超过 15MB，请压缩或截取后上传。`)
      return
    }
    try {
      const dataUrl = await audioFileData(file, mimeType)
      const previousBytes = dataUrlBytes(sharedReferenceAudio?.data_url || '')
      const nextPayloadBytes = uploadPayloadBytes - previousBytes + dataUrlBytes(dataUrl)
      if (nextPayloadBytes > MAX_BATCH_DATA_URL_BYTES) {
        setSharedAudioError(`整批参考文件将超过 24MB（当前 ${formatFileSize(uploadPayloadBytes)}），请压缩音频或减少图片。`)
        return
      }
      setSharedReferenceAudio({
        name: file.name,
        mime_type: mimeType,
        data_url: dataUrl,
        size_bytes: file.size,
        purpose: sharedAudioPurpose,
      })
      setSharedAudioError('')
      setReviewError(current => current.includes('统一参考音频') ? '' : current)
      clearAttention(SHARED_AUDIO_FIELD_KEY, 'uploaded')
    } catch (reason) {
      setSharedAudioError(errorText(reason, '统一参考音频读取失败'))
    }
  }

  async function loadScriptPreview(
    group: ScriptImportStoreGroup,
    script: ScriptImportScriptDraft,
  ): Promise<ScriptImportExecutionPreview | null> {
    if (!batch) return null
    const issues = scriptIssues(group, script, assetsByStoreId)
    const fingerprint = scriptPreviewFingerprint(group, script)
    if (issues.length) {
      const message = `“${script.title || '未命名脚本'}”还缺少${issues.map(issue => issue.label).join('、')}，补齐后才能生成 15 秒执行稿。`
      setReviewError(message)
      setPreviewErrors(current => ({
        ...current,
        [script.id]: { fingerprint, message },
      }))
      focusIssue(script.id, issues)
      return null
    }
    setPreviewingIds(current => new Set(current).add(script.id))
    setPreviewErrors(current => {
      if (!current[script.id]) return current
      const next = { ...current }
      delete next[script.id]
      return next
    })
    try {
      const response = await api<unknown>(`/api/script-imports/${encodeURIComponent(batch.id)}/preview`, {
        method: 'POST',
        body: JSON.stringify({
          store_groups: serializedGroups(batch.store_groups),
          script_id: script.id,
        }),
      })
      const preview = normalizeExecutionPreview(asRecord(response).preview)
      if (
        preview.script_id !== script.id
        || preview.dialogue_segments.length !== 3
        || preview.visual_beats.length !== 4
      ) throw new Error('15 秒执行稿内容不完整，请刷新后重试')

      const latestBatch = batchRef.current
      const latestGroup = latestBatch?.store_groups.find(item => item.scripts.some(candidate => candidate.id === script.id))
      const latestScript = latestGroup?.scripts.find(candidate => candidate.id === script.id)
      if (
        !latestGroup
        || !latestScript
        || scriptPreviewFingerprint(latestGroup, latestScript) !== fingerprint
      ) return null

      setScriptPreviews(current => ({
        ...current,
        [script.id]: { fingerprint, preview },
      }))
      setReviewError(current => (
        current.includes('执行稿') || current.includes('口播台词需要调整')
          ? ''
          : current
      ))
      return preview
    } catch (reason) {
      const missing = missingScriptsFromError(reason).find(item => item.scriptId === script.id)
      const missingIssues = missing ? serverMissingIssues(group, script, missing.fields) : []
      const message = missing
        ? missing.reason
          ? `“${missing.title || script.title || '未命名脚本'}”的口播台词需要调整：${missing.reason}`
          : `“${missing.title || script.title || '未命名脚本'}”还缺少${missing.fields.join('、')}。`
        : errorText(reason, '15 秒执行稿暂时生成失败，请稍后重试')
      if (missingIssues.length) focusIssue(script.id, missingIssues)
      setReviewError(message)
      setPreviewErrors(current => ({
        ...current,
        [script.id]: { fingerprint, message },
      }))
      return null
    } finally {
      setPreviewingIds(current => {
        const next = new Set(current)
        next.delete(script.id)
        return next
      })
    }
  }

  function selectScript(group: ScriptImportStoreGroup, script: ScriptImportScriptDraft, checked: boolean) {
    if (!batch) return
    if (!checked) {
      setBatch(current => current ? {
        ...current,
        selected_script_ids: current.selected_script_ids.filter(id => id !== script.id),
      } : current)
      return
    }
    const prospectiveIds = [...selectedIds, script.id]
    for (const candidateGroup of batch.store_groups) {
      for (const candidateScript of candidateGroup.scripts) {
        if (!prospectiveIds.includes(candidateScript.id)) continue
        const issues = scriptIssues(candidateGroup, candidateScript, assetsByStoreId)
        if (issues.length) {
          setReviewError(`“${candidateScript.title || '未命名脚本'}”还缺少${issues.map(issue => issue.label).join('、')}，补齐后才能选择。`)
          focusIssue(candidateScript.id, issues)
          return
        }
      }
    }
    setReviewError('')
    setBatch(current => current && !current.selected_script_ids.includes(script.id) ? {
      ...current,
      selected_script_ids: [...selectedIds, script.id],
    } : current)
    void loadScriptPreview(group, script)
  }

  async function startVideos() {
    if (!batch || !selectedCount) {
      setReviewError('请先选择至少一条信息完整的脚本。')
      return
    }
    for (const group of batch.store_groups) {
      for (const selectedScript of group.scripts.filter(script => selectedIds.includes(script.id))) {
        const issues = scriptIssues(group, selectedScript, assetsByStoreId)
        if (issues.length) {
          setReviewError(`“${selectedScript.title || '未命名脚本'}”的信息还没补齐。`)
          focusIssue(selectedScript.id, issues)
          return
        }
      }
    }
    if (uploadPayloadBytes > MAX_BATCH_DATA_URL_BYTES) {
      setReviewError('整批参考图片和音频超过 24MB，请压缩或删除部分文件后再生成。')
      return
    }
    setStarting(true)
    setReviewError('')
    try {
      for (const group of batch.store_groups) {
        for (const selectedScript of group.scripts.filter(script => selectedIds.includes(script.id))) {
          const fingerprint = scriptPreviewFingerprint(group, selectedScript)
          const currentPreview = scriptPreviews[selectedScript.id]
          if (currentPreview?.fingerprint === fingerprint) continue
          const preview = await loadScriptPreview(group, selectedScript)
          if (!preview) return
        }
      }
      const payload: ScriptImportStartPayload = {
        store_groups: serializedGroups(batch.store_groups),
        selected_script_ids: selectedIds,
        shared_reference_audio: sharedReferenceAudio,
      }
      const response = await api<unknown>(`/api/script-imports/${encodeURIComponent(batch.id)}/start`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      const next = normalizeBatch(response, batch)
      setBatch({
        ...next,
        selected_script_ids: next.selected_script_ids.length ? next.selected_script_ids : selectedIds,
      })
      setStep(3)
    } catch (reason) {
      const missingScripts = missingScriptsFromError(reason)
      const firstMissing = missingScripts[0]
      if (firstMissing) {
        const located = missingScripts.flatMap(missing => {
          const missingGroup = batch.store_groups.find(item => item.scripts.some(script => script.id === missing.scriptId))
          const missingScript = missingGroup?.scripts.find(item => item.id === missing.scriptId)
          return missingGroup && missingScript
            ? [{ missing, group: missingGroup, script: missingScript }]
            : []
        })
        setExpandedScripts(current => {
          const next = new Set(current)
          located.forEach(item => next.add(item.script.id))
          return next
        })
        setAttentionFields(current => {
          const next = new Set(current)
          located.forEach(item => serverMissingIssues(
            item.group,
            item.script,
            item.missing.fields,
          ).forEach(issue => next.add(issue.key)))
          return next
        })
        const group = batch.store_groups.find(item => item.scripts.some(script => script.id === firstMissing.scriptId))
        const script = group?.scripts.find(item => item.id === firstMissing.scriptId)
        if (group && script) {
          const issues = serverMissingIssues(group, script, firstMissing.fields)
          setReviewError(firstMissing.reason
            ? `“${firstMissing.title || script.title || '未命名脚本'}”的${firstMissing.fields[0] || '信息'}需要调整：${firstMissing.reason}`
            : `“${firstMissing.title || script.title || '未命名脚本'}”还缺少${firstMissing.fields.join('、')}。`)
          focusIssue(script.id, issues)
          return
        }
      }
      setReviewError(errorText(reason, '暂时没能开始生成，请核对后重试'))
    } finally {
      setStarting(false)
    }
  }

  function resetImport() {
    forgetBatch(me.user.id)
    setBatch(null)
    setStep(1)
    setSourceText('')
    setSourceError('')
    setReviewError('')
    setPollError('')
    setExpandedScripts(new Set())
    setAttentionFields(new Set())
    setUploadErrors({})
    setUploadKinds({})
    setPersonConsents({})
    setAudioPurposes({})
    setSharedReferenceAudio(null)
    setSharedAudioPurpose('voice_style')
    setSharedAudioError('')
    setScriptPreviews({})
    setPreviewErrors({})
    setPreviewingIds(new Set())
    setAssetsByStoreId({})
    setAssetLibraryErrors({})
    setLoadingAssetStoreIds(new Set())
    setGeneratingReferenceImageIds(new Set())
    setReferenceImageErrors({})
    setReferenceImageNotices({})
    setReferenceImagePrompts({})
    setRetryingCreationRunIds(new Set())
    setReopeningForEdit(false)
    referenceGenerationRequestIds.current.clear()
  }

  function renderStepOne() {
    const overLimit = sourceText.length > MAX_SOURCE_LENGTH
    return (
      <section className="creation-launch script-import-workspace" aria-labelledby="script-import-source-title">
        <div className="script-import-source-heading">
          <div>
            <h3 id="script-import-source-title">粘贴完整脚本包</h3>
            <p>可以一次粘贴多个品牌、多条脚本和画面要求。系统会先分门店、拆脚本，再让你逐项核对。</p>
          </div>
          <span>不会直接覆盖现有资料</span>
        </div>
        <label className={`script-import-source${sourceError ? ' is-invalid' : ''}`}>
          <span className="sr-only">完整脚本包</span>
          <textarea
            className="textarea"
            value={sourceText}
              placeholder={'把需要生成视频的脚本直接粘贴在这里。\n\n系统会自动识别门店信息、推广项目、价格时长、口播台词和画面需求；一次粘贴多条脚本也能分别拆解。'}
            aria-invalid={Boolean(sourceError) || overLimit || undefined}
            disabled={analyzing}
            onChange={event => {
              setSourceText(event.target.value)
              setSourceError('')
            }}
          />
        </label>
        <div className="script-import-source-meta" data-over-limit={overLimit || undefined}>
          <span>识别后再确认；不清楚的信息会保留为空，不会自行编造。</span>
          <small>{sourceText.length.toLocaleString('zh-CN')} / {MAX_SOURCE_LENGTH.toLocaleString('zh-CN')}</small>
        </div>
        {sourceError && <div className="script-import-error" role="alert">{sourceError}</div>}
        <button
          type="button"
          className="btn btn-primary creation-generate"
          disabled={analyzing || !sourceText.trim() || overLimit}
          onClick={() => void analyze()}
        >
          {analyzing ? '正在识别门店、项目和脚本…' : '识别整包脚本信息'}
        </button>
        <p className="creation-generate-note">这一步只整理信息，不会开始扣费或生成视频。</p>
      </section>
    )
  }

  function renderOffer(group: ScriptImportStoreGroup, offer: ScriptImportOfferDraft, index: number) {
    return (
      <div className="script-import-offer-row" key={offer.id}>
        <div className="script-import-row-heading">
          <b>推广项目 {index + 1}</b>
          <button type="button" className="script-import-text-action" onClick={() => removeOffer(group.id, offer.id)}>
            删除项目
          </button>
        </div>
        <div className="script-import-fields script-import-offer-fields">
          <DraftField
            label="项目名称"
            value={offer.name}
            onChange={value => updateOffer(group.id, offer.id, 'name', value)}
            placeholder="例如：肩颈推拿 + 草本热敷"
          />
          <DraftField
            label="价格"
            value={offer.price}
            inputRef={inputRef(offerFieldKey(group.id, offer.id, 'price'))}
            attention={attentionFields.has(offerFieldKey(group.id, offer.id, 'price'))}
            onChange={value => updateOffer(group.id, offer.id, 'price', value)}
            placeholder="例如：60 元"
          />
          <DraftField
            label="时长"
            value={offer.duration}
            inputRef={inputRef(offerFieldKey(group.id, offer.id, 'duration'))}
            attention={attentionFields.has(offerFieldKey(group.id, offer.id, 'duration'))}
            onChange={value => updateOffer(group.id, offer.id, 'duration', value)}
            placeholder="例如：70 分钟"
          />
          <DraftField
            label="项目组成"
            value={offer.components.map(componentText).join('\n')}
            onChange={value => updateOfferComponents(group.id, offer.id, value)}
            placeholder={'每行一项，例如：\n50 分钟专业推拿\n20 分钟草本热敷'}
            multiline
            wide
          />
        </div>
        {offer.needs_confirmation.length > 0 && (
          <p className="script-import-offer-warning">待核对：{offer.needs_confirmation.join('、')}</p>
        )}
      </div>
    )
  }

  function renderReferenceImages(group: ScriptImportStoreGroup, script: ScriptImportScriptDraft) {
    const images = script.uploaded_reference_images
    const manualImages = images.filter(image => (
      image.kind !== 'person'
      && image.reference_role !== 'generated_story_frame'
      && !image.contains_generated_person
    ))
    const uploadKey = `${group.id}:${script.id}`
    const photoChecklist = referencePhotoChecklist(script)
    const storeId = group.matched_store_id
    const storeAssets = storeId ? assetsByStoreId[storeId] || [] : []
    const storeSceneAssets = storeId
      ? storeAssets.filter(asset => isUsableStoreScene(asset, storeId))
      : []
    const assetLibraryLoaded = Boolean(
      storeId && Object.prototype.hasOwnProperty.call(assetsByStoreId, storeId),
    )
    const usableStoreSelection = Boolean(
      assetLibraryLoaded
      && script.reference_store_asset_id
      && storeSceneAssets.some(asset => asset.id === script.reference_store_asset_id),
    )
    const firstMissingRequiredKind = photoChecklist.find(item => (
      item.required
      && !(item.kind === 'scene' && usableStoreSelection)
      && !manualImages.some(image => image.kind === item.kind && image.data_url)
    ))?.kind
    const requestedUploadKind = uploadKinds[uploadKey]
    const uploadKind = photoChecklist.some(item => item.kind === requestedUploadKind)
      ? requestedUploadKind
      : firstMissingRequiredKind || photoChecklist[0]?.kind || 'scene'
    const activePhotoGuide = photoChecklist.find(item => item.kind === uploadKind) || photoChecklist[0]
    const attentionKey = scriptFieldKey(group.id, script.id, 'uploads')
    const storeAttentionKey = scriptFieldKey(group.id, script.id, 'store-anchor')
    const hasRealStoreUpload = images.some(isRealStoreUpload)
    const readyReferenceCount = manualImages.length + (usableStoreSelection ? 1 : 0)
    const assetsLoading = Boolean(storeId && loadingAssetStoreIds.has(storeId))
    const assetError = storeId ? assetLibraryErrors[storeId] : ''
    return (
      <div className={`script-import-reference-images${attentionFields.has(attentionKey) ? ' is-attention' : ''}`}>
        <div className="script-import-reference-heading">
          <div>
            <b>成片需要的真实参考图</b>
            <span>参考图只负责还原真实外观；宝妈、技师、顾客等人物会根据脚本文字直接生成</span>
          </div>
        </div>

        <div className="script-import-visual-plan" aria-label="系统识别的画面任务">
          <div>
            <span>人物画面</span>
            <b>{script.visual_reference_plan.has_visible_people ? 'AI 按文字生成' : '本条没有人物'}</b>
            <small>{script.visual_reference_plan.person_reason}</small>
          </div>
          <div>
            <span>真实场景</span>
            <b>需要 1 张无人物场景图</b>
            <small>{script.visual_reference_plan.store_reason}</small>
          </div>
          <div>
            <span>项目与价格</span>
            <b>{script.visual_reference_plan.needs_reference_product ? '需要 1 张指定实物图' : '按已确认文字生成'}</b>
            <small>{script.visual_reference_plan.product_reason}</small>
          </div>
        </div>

        <p className="script-import-no-generation">
          不要上传人脸、人物合影或 AI 人物图。系统会把脚本中的人物、动作、状态和“不同角色不能长得一样”等要求写进视频提示词。
        </p>

        {script.visual_reference_plan.needs_reference_store && (
          <section className={`script-import-anchor-card${attentionFields.has(storeAttentionKey) ? ' is-attention' : ''}`}>
            <div className="script-import-anchor-heading">
              <div>
                <b>1. 选择或上传真实门店图</b>
                <span>门头、前台或服务房间任选一张；画面里不要有人脸、身份证、手机号、二维码或镜面人影</span>
              </div>
              {(usableStoreSelection || hasRealStoreUpload) && <strong>已完成</strong>}
            </div>
            {storeId ? (
              <>
                <label className="script-import-anchor-select">
                  <span>从“{group.store.name || '当前门店'}”已保存素材中选择</span>
                  <select
                    ref={node => {
                      if (node) uploadRefs.current.set(storeAttentionKey, node)
                      else uploadRefs.current.delete(storeAttentionKey)
                    }}
                    className="select"
                    value={script.reference_store_asset_id || ''}
                    aria-invalid={attentionFields.has(storeAttentionKey) || undefined}
                    disabled={assetsLoading}
                    onChange={event => updateReferenceAssetId(
                      group.id,
                      script.id,
                      'reference_store_asset_id',
                      positiveInteger(event.target.value),
                    )}
                  >
                    <option value="">{assetsLoading ? '正在读取门店素材…' : '不选已保存素材，改为在下方上传'}</option>
                    {storeSceneAssets.map(asset => (
                      <option key={asset.id} value={asset.id}>{asset.name}</option>
                    ))}
                  </select>
                </label>
                <div className="script-import-anchor-actions">
                  <span>{storeSceneAssets.length
                    ? `有 ${storeSceneAssets.length} 张可用门店实拍`
                    : assetsLoading
                      ? '正在检查可用门店实拍…'
                      : '当前门店还没有可用实拍，可直接在下方临时上传'}</span>
                  <button type="button" onClick={() => void refreshStoreAssets(storeId)} disabled={assetsLoading}>
                    刷新素材
                  </button>
                  <Link to="/store" target="_blank" rel="noreferrer">去门店设置补充 ↗</Link>
                </div>
                {assetError && <p className="script-import-upload-note" role="status">{assetError}</p>}
                {assetLibraryLoaded && script.reference_store_asset_id && !usableStoreSelection && (
                  <p className="script-import-anchor-warning">之前选择的门店图已不可用，请从上方重新选择或在下方上传实拍图。</p>
                )}
              </>
            ) : (
              <p className="script-import-anchor-warning">
                这是新识别的门店，暂时没有可加载的素材库；请在下方上传一张真实门店图，成片任务启动后会自动保存到该门店。
              </p>
            )}
            {hasRealStoreUpload && (
              <p className="script-import-anchor-success">已上传真实门店图；即使不选择素材库图片，也可以作为门店锚点。</p>
            )}
          </section>
        )}

        <div className="script-import-reference-heading script-import-photo-upload-heading">
          <div>
            <b>参考图清单</b>
            <span>这里只上传真实门店或确实需要还原外观的项目实物；当前已准备 {readyReferenceCount} 张，本次最多新上传 {MAX_REFERENCE_IMAGES} 张</span>
          </div>
          {manualImages.length > 0 && (
            <button
              type="button"
              className="script-import-text-action"
              onClick={() => updateUploadedReferenceImages(
                group.id,
                script.id,
                [],
              )}
            >
              清空参考图
            </button>
          )}
        </div>
        <ol className="script-import-photo-checklist" aria-label="本条脚本参考图片拍摄清单">
          {photoChecklist.map(item => {
            const uploadedCount = manualImages.filter(image => image.kind === item.kind && image.data_url).length
              + (item.kind === 'scene' && usableStoreSelection ? 1 : 0)
            const selected = item.kind === uploadKind
            return (
              <li key={item.kind}>
                <button
                  type="button"
                  className={selected ? 'is-selected' : ''}
                  aria-pressed={selected}
                  onClick={() => {
                    setUploadKinds(current => ({ ...current, [uploadKey]: item.kind }))
                    setUploadErrors(current => ({ ...current, [uploadKey]: '' }))
                  }}
                >
                  <span className="script-import-photo-kind">{item.kindLabel}</span>
                  <span className="script-import-photo-copy">
                    <span className="script-import-photo-title">
                      <strong>{item.title}</strong>
                      <small data-level={item.required ? 'required' : item.aiGeneratable ? 'ai' : 'optional'}>
                        {item.required ? '必传' : item.aiGeneratable ? 'AI 可生成' : '选传'}
                      </small>
                    </span>
                    <span><b>拍什么：</b>{concisePhotoSubjects(item.subjects)}</span>
                    <span><b>怎么拍：</b>{item.captureTip}</span>
                  </span>
                  <span
                    className="script-import-photo-status"
                    data-state={uploadedCount ? 'done' : item.required ? 'missing' : 'optional'}
                  >
                    {uploadedCount ? `已准备 ${uploadedCount} 张` : item.required ? '待上传' : item.aiGeneratable ? 'AI 自动生成' : '按需上传'}
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
        <p className="script-import-checklist-help">服务名称、价格和时长属于文字事实，不需要拍照；只有包装、仪器或用品的真实外观必须一致时，才上传项目图。</p>
        {manualImages.length > 0 && (
          <div className="script-import-reference-list" aria-label={`已添加 ${manualImages.length} 张真实参考图片`}>
            {manualImages.map((image, index) => (
              <div key={image.id || `${image.name}-${index}`}>
                {image.data_url
                  ? <img src={image.data_url} alt={`${image.name} · ${image.kind}`} />
                  : <span className="script-import-image-placeholder">图片已随任务保存</span>}
                <small>{image.kind === 'product' ? '项目实物' : '真实门店'}</small>
                <button
                  type="button"
                  aria-label={`删除参考图 ${index + 1}`}
                  onClick={() => updateUploadedReferenceImages(
                    group.id,
                    script.id,
                    images.filter(item => item.id !== image.id),
                  )}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        {activePhotoGuide && (
          <div className="script-import-current-photo-guide" role="status">
            <b>现在上传：{activePhotoGuide.title}</b>
            <span>{concisePhotoSubjects(activePhotoGuide.subjects)}</span>
          </div>
        )}
        <div className="script-import-upload-controls">
          <label>
            <span>要上传的照片类别</span>
            <select
              ref={node => {
                if (node) uploadRefs.current.set(attentionKey, node)
                else uploadRefs.current.delete(attentionKey)
              }}
              className="select"
              value={uploadKind}
              onChange={event => {
                const kind = event.target.value as ScriptImportReferenceImageKind
                setUploadKinds(current => ({ ...current, [uploadKey]: kind }))
                setUploadErrors(current => ({ ...current, [uploadKey]: '' }))
              }}
            >
              {photoChecklist.map(item => (
                <option key={item.kind} value={item.kind}>
                  {item.title}（{item.required ? '必传' : item.aiGeneratable ? 'AI 可生成' : '选传'}）
                </option>
              ))}
            </select>
          </label>
        </div>
        <input
          className="script-import-file-input"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          multiple
          disabled={manualImages.length >= MAX_REFERENCE_IMAGES}
          aria-label={`给“${script.title || '未命名脚本'}”添加参考图片`}
          onChange={event => void addReferenceImages(group.id, script, event)}
        />
        {uploadErrors[uploadKey] && <p className="script-import-upload-note" role="status">{uploadErrors[uploadKey]}</p>}
        <p className="script-import-file-help">请上传真实拍摄的 JPG、PNG 或 WebP，单张 4MB 内；不要使用网图、人物图或带个人信息的截图。</p>
      </div>
    )
  }

  function renderReferenceAudio(group: ScriptImportStoreGroup, script: ScriptImportScriptDraft) {
    const audio = script.uploaded_reference_audio
    const uploadKey = `${group.id}:${script.id}:audio`
    const attentionKey = scriptFieldKey(group.id, script.id, 'audio')
    const purpose = audio?.purpose || audioPurposes[uploadKey] || 'voice_style'
    const playbackUrl = audio?.data_url || audio?.playback_url || ''
    return (
      <div className={`script-import-reference-audio${attentionFields.has(attentionKey) ? ' is-attention' : ''}`}>
        <div className="script-import-reference-heading">
          <div>
            <b>参考音频</b>
            <span>每条最多 1 段；支持 MP3、WAV、M4A、AAC，建议不超过 15MB</span>
          </div>
          {audio && (
            <button
              type="button"
              className="script-import-text-action"
              onClick={() => updateUploadedReferenceAudio(group.id, script.id, null)}
            >
              移除本条音频
            </button>
          )}
        </div>
        <label className="script-import-audio-purpose">
          <span>用途</span>
          <select
            className="select"
            value={purpose}
            onChange={event => {
              const nextPurpose = event.target.value as ScriptImportReferenceAudioPurpose
              setAudioPurposes(current => ({ ...current, [uploadKey]: nextPurpose }))
              if (audio) updateUploadedReferenceAudio(group.id, script.id, { ...audio, purpose: nextPurpose })
            }}
          >
            <option value="voice_style">口播语气</option>
            <option value="music_mood">背景氛围</option>
            <option value="rhythm">节奏参考</option>
          </select>
        </label>
        {audio && (
          <div className="script-import-audio-file">
            <div>
              <b>{audio.name}</b>
              <span>{audio.size_bytes ? formatFileSize(audio.size_bytes) : '已随任务保存'}</span>
            </div>
            {playbackUrl && <ReferenceAudioPlayer dataUrl={audio.data_url} playbackUrl={audio.playback_url} />}
          </div>
        )}
        <input
          ref={node => {
            if (node) uploadRefs.current.set(attentionKey, node)
            else uploadRefs.current.delete(attentionKey)
          }}
          className="script-import-file-input"
          type="file"
          accept=".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac"
          aria-label={`给“${script.title || '未命名脚本'}”添加参考音频`}
          onChange={event => void addReferenceAudio(group.id, script, event)}
        />
        {uploadErrors[uploadKey] && <p className="script-import-upload-note" role="status">{uploadErrors[uploadKey]}</p>}
        <p className="script-import-file-help">可选上传；单条音频优先用于本脚本，未单独上传的多选脚本会使用统一参考音频。当前版本仅保存为创作参考，视频模型仍会原生生成声音，不代表克隆或统一音色。</p>
      </div>
    )
  }

  function renderSharedReferenceAudio() {
    if (selectedCount < 2) return null
    const audio = sharedReferenceAudio
    const playbackUrl = audio?.data_url || audio?.playback_url || ''
    const scriptsUsingShared = selectedScripts.filter(script => !script.uploaded_reference_audio?.data_url).length
    const satisfiedByIndividualAudio = scriptsUsingShared === 0
    return (
      <section
        className={`script-import-shared-audio${attentionFields.has(SHARED_AUDIO_FIELD_KEY) ? ' is-attention' : ''}`}
        aria-labelledby="script-import-shared-audio-title"
      >
        <div className="script-import-reference-heading">
          <div>
            <h4 id="script-import-shared-audio-title">统一参考音频</h4>
            <p>可上传一次作为创作备注；当前模型不会读取这段音频。</p>
          </div>
          <span className={`script-import-shared-state${needsSharedReferenceAudio ? ' is-required' : ''}`}>
            {satisfiedByIndividualAudio ? '每条已有单独音频' : audio ? `已为 ${scriptsUsingShared} 条脚本保存参考` : '建议上传，但不阻止生成'}
          </span>
        </div>

        <div className="script-import-shared-audio-controls">
          <label className="script-import-audio-purpose">
            <span>用途</span>
            <select
              className="select"
              value={audio?.purpose || sharedAudioPurpose}
              onChange={event => {
                const purpose = event.target.value as ScriptImportReferenceAudioPurpose
                setSharedAudioPurpose(purpose)
                if (audio) setSharedReferenceAudio({ ...audio, purpose })
              }}
            >
              <option value="voice_style">口播语气</option>
              <option value="music_mood">背景氛围</option>
              <option value="rhythm">节奏参考</option>
            </select>
          </label>
          {audio && (
            <button
              type="button"
              className="script-import-text-action"
              onClick={() => {
                setSharedReferenceAudio(null)
                setSharedAudioError('已移除。多条视频仍可生成，但模型声音可能不一致。')
              }}
            >
              移除统一音频
            </button>
          )}
        </div>

        {audio && (
          <div className="script-import-audio-file">
            <div>
              <b>{audio.name}</b>
              <span>{audio.size_bytes ? formatFileSize(audio.size_bytes) : '已随任务保存'}</span>
            </div>
            {playbackUrl && <ReferenceAudioPlayer dataUrl={audio.data_url} playbackUrl={audio.playback_url} />}
          </div>
        )}

        <input
          ref={node => {
            if (node) uploadRefs.current.set(SHARED_AUDIO_FIELD_KEY, node)
            else uploadRefs.current.delete(SHARED_AUDIO_FIELD_KEY)
          }}
          className="script-import-file-input"
          type="file"
          accept=".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac"
          aria-label="添加统一参考音频"
          onChange={event => void addSharedReferenceAudio(event)}
        />
        {sharedAudioError && <p className="script-import-upload-note" role="status">{sharedAudioError}</p>}
        <p className="script-import-file-help">支持 MP3、WAV、M4A、AAC，建议不超过 15MB。多条视频会分别生成声音；当前上传也不能保证音色一致。</p>
      </section>
    )
  }

  function renderExecutionPreview(
    group: ScriptImportStoreGroup,
    script: ScriptImportScriptDraft,
    issues: FieldIssue[],
  ) {
    const fingerprint = scriptPreviewFingerprint(group, script)
    const entry = scriptPreviews[script.id]
    const preview = entry?.fingerprint === fingerprint ? entry.preview : null
    const errorEntry = previewErrors[script.id]
    const previewError = errorEntry?.fingerprint === fingerprint ? errorEntry.message : ''
    const loading = previewingIds.has(script.id)
    return (
      <section className="script-import-execution-preview" aria-labelledby={`execution-preview-${script.id}`}>
        <div className="script-import-subsection-heading">
          <div>
            <h5 id={`execution-preview-${script.id}`}>最终 15 秒执行稿</h5>
            <p>这里展示真正送去成片的锁定台词和画面；确认生成前必须先通过同一套检查。</p>
          </div>
          <button
            type="button"
            className="btn btn-outline"
            disabled={Boolean(issues.length) || loading}
            title={issues.length ? `还缺少${issues.map(issue => issue.label).join('、')}` : undefined}
            onClick={() => void loadScriptPreview(group, script)}
          >
            {loading ? '正在生成执行稿…' : preview ? '刷新执行稿' : '生成执行稿'}
          </button>
        </div>

        {previewError && <div className="script-import-preview-error" role="alert">{previewError}</div>}
        {!preview && !previewError && (
          <div className="script-import-preview-empty">
            {issues.length
              ? `补齐${issues.map(issue => issue.label).join('、')}后即可预览。`
              : loading ? '正在把原稿压缩成可直接拍摄的 15 秒执行稿…' : '信息已完整，可以先看执行稿再决定是否生成。'}
          </div>
        )}

        {preview && (
          <div className="script-import-preview-content">
            <div className="script-import-preview-meta">
              <span>原稿 {preview.declared_duration_seconds || script.declared_duration_seconds || '—'} 秒</span>
              <span>执行 {preview.execution_duration_seconds} 秒</span>
              <span>{preview.dialogue_segments.length} 句锁定台词</span>
              <span>{preview.visual_beats.length} 段画面</span>
            </div>

            <div className="script-import-preview-summary">
              <div>
                <b>风格方向</b>
                <p>{preview.style_direction || script.style || '按已确认风格执行'}</p>
              </div>
              <div>
                <b>本条推广项目</b>
                <p>{preview.offer
                  ? [preview.offer.name, preview.offer.price, preview.offer.total_duration].filter(Boolean).join(' · ')
                  : '本条脚本未绑定推广项目'}</p>
              </div>
            </div>

            <div className="script-import-preview-columns">
              <section aria-labelledby={`preview-dialogue-${script.id}`}>
                <h6 id={`preview-dialogue-${script.id}`}>3 句锁定台词</h6>
                <ol className="script-import-dialogue-list">
                  {preview.dialogue_segments.map((segment, index) => (
                    <li key={segment.segment_id}>
                      <span>{index + 1}</span>
                      <div>
                        <b>{segment.exact_text}</b>
                        <small>{segment.delivery || '自然口播'}</small>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
              <section aria-labelledby={`preview-visual-${script.id}`}>
                <h6 id={`preview-visual-${script.id}`}>4 段执行画面</h6>
                <ol className="script-import-visual-list">
                  {preview.visual_beats.map((beat, index) => (
                    <li key={beat.beat_id}>
                      <span>{index + 1}</span>
                      <div>
                        <b>{beat.start_seconds}–{beat.end_seconds} 秒</b>
                        <p>{beat.visual}</p>
                        {beat.purpose && <small>{beat.purpose}</small>}
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            </div>

            <div className="script-import-adaptation-note">
              <b>改写说明</b>
              <p>{preview.adaptation_note || '已按 15 秒成片要求压缩原稿。'}</p>
            </div>
          </div>
        )}
      </section>
    )
  }

  function renderScript(group: ScriptImportStoreGroup, script: ScriptImportScriptDraft, index: number) {
    const checked = selectedIds.includes(script.id)
    const expanded = expandedScripts.has(script.id)
    const issues = scriptIssues(group, script, assetsByStoreId)
    return (
      <div className={`script-import-script-row${checked ? ' is-selected' : ''}`} key={script.id}>
        <label
          className="script-import-script-select"
          data-disabled={issues.length > 0 || undefined}
        >
          <input
            type="checkbox"
            checked={checked}
            aria-disabled={issues.length > 0 || undefined}
            title={issues.length ? '请先补齐本条脚本的信息和参考图' : undefined}
            aria-label={`选择“${script.title || `脚本 ${index + 1}`}”生成独立视频`}
            onChange={event => selectScript(group, script, event.target.checked)}
          />
        </label>
        <details
          open={expanded}
          onToggle={event => {
            const isOpen = event.currentTarget.open
            setExpandedScripts(current => {
              const next = new Set(current)
              if (isOpen) next.add(script.id)
              else next.delete(script.id)
              return next
            })
          }}
        >
          <summary>
            <span>
              <b>{script.title || `脚本 ${index + 1} · 待补标题`}</b>
              <small>{script.style || '待补风格'} · {script.declared_duration_seconds ? `原稿 ${script.declared_duration_seconds} 秒` : '原稿时长待补'} · {script.voiceover.length.toLocaleString('zh-CN')} 字口播</small>
            </span>
            <span className="script-import-script-summary-state">
              {issues.length ? `缺 ${issues.length} 项` : checked ? '已选择' : '信息完整'}
            </span>
          </summary>
          <div className="script-import-script-body">
            {script.warnings.length > 0 && (
              <div className="script-import-inline-warning" role="note">
                {script.warnings.join('；')}
              </div>
            )}
            {group.offers.length > 0 && (
              <label className={`script-import-offer-binding${attentionFields.has(scriptFieldKey(group.id, script.id, 'selected-offer')) ? ' is-attention' : ''}`}>
                <span>
                  <b>本条视频推广哪个项目</b>
                  <small>必选 · 成片只会采用这里选中的价格、时长和项目组成</small>
                </span>
                <select
                  ref={node => {
                    const key = scriptFieldKey(group.id, script.id, 'selected-offer')
                    if (node) uploadRefs.current.set(key, node)
                    else uploadRefs.current.delete(key)
                  }}
                  className="select"
                  value={script.selected_offer_temp_id}
                  aria-invalid={attentionFields.has(scriptFieldKey(group.id, script.id, 'selected-offer')) || undefined}
                  onChange={event => updateSelectedOffer(group.id, script.id, event.target.value)}
                >
                  <option value="">请选择推广项目</option>
                  {group.offers.map((offer, offerIndex) => (
                    <option value={offer.id} key={offer.id}>
                      {offer.name || `推广项目 ${offerIndex + 1}`}
                      {offer.price ? ` · ${offer.price}` : ''}
                      {offer.duration ? ` · ${offer.duration}` : ''}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="script-import-fields">
              <DraftField
                label="脚本标题"
                value={script.title}
                required
                attention={attentionFields.has(scriptFieldKey(group.id, script.id, 'title'))}
                inputRef={inputRef(scriptFieldKey(group.id, script.id, 'title'))}
                onChange={value => updateScript(group.id, script.id, 'title', value)}
              />
              <DraftField
                label="风格"
                value={script.style}
                required
                attention={attentionFields.has(scriptFieldKey(group.id, script.id, 'style'))}
                inputRef={inputRef(scriptFieldKey(group.id, script.id, 'style'))}
                onChange={value => updateScript(group.id, script.id, 'style', value)}
                placeholder="例如：真实接地气、温柔治愈"
              />
              <DraftField
                label="原稿时长（秒）"
                value={script.declared_duration_seconds}
                inputType="number"
                min={1}
                onChange={value => updateScript(group.id, script.id, 'declared_duration_seconds', value)}
                placeholder="例如：45"
                help="本次成片 15 秒，系统会压缩改写，原稿不会丢失"
              />
              <DraftField
                label="口播台词"
                value={script.voiceover}
                required
                multiline
                wide
                attention={attentionFields.has(scriptFieldKey(group.id, script.id, 'voiceover'))}
                inputRef={inputRef(scriptFieldKey(group.id, script.id, 'voiceover'))}
                onChange={value => updateScript(group.id, script.id, 'voiceover', value)}
              />
              <DraftField
                label="结尾文字"
                value={script.ending_subtitle}
                multiline
                wide
                onChange={value => updateScript(group.id, script.id, 'ending_subtitle', value)}
                help="选填；用于理解收口内容，不会让视频模型直接生成字幕"
              />
              <DraftField
                label="画面说明"
                value={script.visual_notes}
                multiline
                wide
                onChange={value => updateScript(group.id, script.id, 'visual_notes', value)}
                placeholder="镜头顺序、构图、氛围和动作要求"
              />
            </div>

            <section className="script-import-assets" aria-labelledby={`script-assets-${script.id}`}>
              <div className="script-import-subsection-heading">
                <div>
                  <h5 id={`script-assets-${script.id}`}>生成所需信息</h5>
                  <p>系统先把画面文字和真正要上传的参考图分开；人物描述不会变成人物上传任务。</p>
                </div>
              </div>
              <details className="script-import-unclassified">
                <summary>查看或修改 AI 识别的画面描述</summary>
                <div className="script-import-fields">
                  <DraftField
                    label="人物（仅文字生成）"
                    value={script.asset_requirements.person}
                    multiline
                    onChange={value => updateAsset(group.id, script.id, 'person', value)}
                    placeholder="例如：上班族、专业技师、宝妈"
                    help="用于生成虚构人物，不会要求上传人脸"
                  />
                  <DraftField
                    label="场景描述"
                    value={script.asset_requirements.scene}
                    multiline
                    onChange={value => updateAsset(group.id, script.id, 'scene', value)}
                    placeholder="例如：门头、前台、服务房间"
                  />
                  <DraftField
                    label="必须还原外观的实物"
                    value={script.asset_requirements.product}
                    multiline
                    wide
                    onChange={value => updateAsset(group.id, script.id, 'product', value)}
                    placeholder="只有指定包装、仪器或用品外观必须一致时才填写"
                  />
                  <DraftField
                    label="原稿里的参考图说明"
                    value={script.asset_requirements.reference_images}
                    multiline
                    wide
                    onChange={value => updateAsset(group.id, script.id, 'reference_images', value)}
                    placeholder="系统识别到的原始说明；普通人物、情绪和动作不会被当成上传任务"
                  />
                </div>
              </details>
              {renderReferenceImages(group, script)}
              {renderReferenceAudio(group, script)}
            </section>
            {renderExecutionPreview(group, script, issues)}
          </div>
        </details>
      </div>
    )
  }

  function renderGroup(group: ScriptImportStoreGroup, index: number) {
    const selectedInGroup = group.scripts.filter(script => selectedIds.includes(script.id)).length
    return (
      <section className="script-import-group" key={group.id} aria-labelledby={`script-group-${group.id}`}>
        <header className="script-import-group-heading">
          <div>
            <span>门店分组 {index + 1}</span>
            <h3 id={`script-group-${group.id}`}>{group.store.name || '待补门店名称'}</h3>
            <p>{group.scripts.length} 条脚本 · 已选择 {selectedInGroup} 条</p>
          </div>
          {group.warnings.length > 0 && <b>{group.warnings.length} 条提醒</b>}
        </header>

        {group.warnings.length > 0 && (
          <div className="script-import-inline-warning" role="note">{group.warnings.join('；')}</div>
        )}

        <section className="script-import-subsection" aria-labelledby={`store-profile-${group.id}`}>
          <div className="script-import-subsection-heading">
            <div>
              <h4 id={`store-profile-${group.id}`}>门店资料</h4>
              <p>识别到的新资料会随这次批次提交；请先核对，不会静默覆盖。</p>
            </div>
            <span className={`script-import-store-binding${group.matched_store_id ? ' is-bound' : ' is-unbound'}`}>
              <b>{group.matched_store_id ? '已绑定已有门店' : '未绑定已有门店'}</b>
              <small>{group.matched_store_id
                ? `门店编号 #${group.matched_store_id}；修改名称或城市会解除绑定`
                : '将按当前名称和城市保存为门店身份'}</small>
            </span>
          </div>
          <div className="script-import-fields">
            <DraftField
              label="门店名称"
              value={group.store.name}
              required
              attention={attentionFields.has(fieldKey(group.id, 'store-name'))}
              inputRef={inputRef(fieldKey(group.id, 'store-name'))}
              onChange={value => updateStore(group.id, 'name', value)}
            />
            <DraftField
              label="城市"
              value={group.store.city}
              required
              attention={attentionFields.has(fieldKey(group.id, 'store-city'))}
              inputRef={inputRef(fieldKey(group.id, 'store-city'))}
              onChange={value => updateStore(group.id, 'city', value)}
            />
            <DraftField
              label="行业"
              value={group.store.industry}
              required
              attention={attentionFields.has(fieldKey(group.id, 'store-industry'))}
              inputRef={inputRef(fieldKey(group.id, 'store-industry'))}
              onChange={value => updateStore(group.id, 'industry', value)}
            />
          </div>
          <div className="script-import-facts-heading">
            <b>识别到的其他门店事实</b>
            <button type="button" className="script-import-text-action" onClick={() => addStoreFact(group.id)}>＋ 添加事实</button>
          </div>
          {group.store_facts.length ? (
            <div className="script-import-facts">
              {group.store_facts.map(fact => (
                <div key={fact.id}>
                  <input
                    className="input"
                    value={fact.label}
                    aria-label="门店事实名称"
                    placeholder="例如：核心卖点"
                    onChange={event => updateStoreFact(group.id, fact.id, 'label', event.target.value)}
                  />
                  <textarea
                    className="textarea"
                    value={fact.value}
                    rows={2}
                    aria-label={`${fact.label || '门店事实'}内容`}
                    placeholder="填写原文中明确出现的信息"
                    onChange={event => updateStoreFact(group.id, fact.id, 'value', event.target.value)}
                  />
                  <button
                    type="button"
                    className="script-import-text-action"
                    onClick={() => removeStoreFact(group.id, fact.id)}
                  >
                    删除
                  </button>
                </div>
              ))}
            </div>
          ) : <p className="script-import-empty-row">没有识别到店名、城市和行业以外的门店事实。</p>}
        </section>

        <section className="script-import-subsection" aria-labelledby={`offers-${group.id}`}>
          <div className="script-import-subsection-heading">
            <div>
              <h4 id={`offers-${group.id}`}>推广项目</h4>
              <p>价格、时长与组成分开确认；没有写明的内容可以继续留空。</p>
            </div>
            <button type="button" className="btn btn-outline" onClick={() => addOffer(group.id)}>＋ 添加项目</button>
          </div>
          {group.offers.length
            ? group.offers.map((offer, offerIndex) => renderOffer(group, offer, offerIndex))
            : <p className="script-import-empty-row">这组脚本没有识别到明确的推广项目。</p>}
        </section>

        <section className="script-import-subsection script-import-scripts" aria-labelledby={`scripts-${group.id}`}>
          <div className="script-import-subsection-heading">
            <div>
              <h4 id={`scripts-${group.id}`}>选择要生成的视频</h4>
              <p>每条脚本会生成一条独立视频；勾选缺字段的脚本时，会自动展开并定位到待补内容。</p>
            </div>
          </div>
          {group.scripts.length
            ? group.scripts.map((script, scriptIndex) => renderScript(group, script, scriptIndex))
            : <p className="script-import-empty-row">这一组暂时没有识别出可生成的脚本。</p>}
        </section>
      </section>
    )
  }

  function renderStepTwo() {
    if (!batch) return null
    return (
      <section className="creation-launch script-import-workspace script-import-review" aria-labelledby="script-import-review-title">
        <div className="script-import-review-heading">
          <div>
            <h3 id="script-import-review-title">核对识别结果</h3>
            <p>修改只影响这次批次。勾选几条，就分别生成几条视频。</p>
          </div>
          <button type="button" className="btn btn-ghost" onClick={() => setStep(1)}>返回修改原文</button>
        </div>

        {renderSharedReferenceAudio()}

        {batch.warnings.length > 0 && (
          <div className="script-import-notice is-warning" role="note">
            <b>识别提醒</b>
            <span>{batch.warnings.join('；')}</span>
          </div>
        )}

        {batch.unclassified.length > 0 && (
          <details className="script-import-unclassified">
            <summary>还有 {batch.unclassified.length} 段内容没能归类</summary>
            <div>{batch.unclassified.map((item, index) => <p key={`${item}-${index}`}>{item}</p>)}</div>
          </details>
        )}

        {batch.store_groups.length
          ? batch.store_groups.map(renderGroup)
          : (
              <div className="script-import-no-result" role="alert">
                <b>没有识别到可用脚本</b>
                <p>返回修改原文，尽量保留“脚本标题、口播台词、画面搭配”等标记后再试。</p>
              </div>
            )}

        {reviewError && <div className="script-import-error script-import-review-error" role="alert">{reviewError}</div>}

        <div className="script-import-sticky-bar" aria-live="polite">
          <div>
            <b>已选择 {selectedCount} 条</b>
            <span>{selectedCount ? '将分别创建同等数量的独立视频任务' : '请选择信息完整的脚本'} · 参考文件 {formatFileSize(uploadPayloadBytes)} / 24MB</span>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selectedCount || starting || !batch.store_groups.length}
            onClick={() => void startVideos()}
          >
            {starting ? '正在核对执行稿并创建任务…' : `确认信息并生成 ${selectedCount} 条视频`}
          </button>
        </div>
      </section>
    )
  }

  function renderWorkLink(item: ScriptImportVideoItem) {
    if (itemState(item) !== 'success') return null
    const path = workPath(item)
    if (path && /^https?:\/\//i.test(path)) {
      return <a className="btn btn-outline" href={path} target="_blank" rel="noreferrer">打开作品</a>
    }
    if (path) return <Link className="btn btn-outline" to={path}>打开作品</Link>
    if (item.result_video_url) {
      return <a className="btn btn-outline" href={item.result_video_url} target="_blank" rel="noreferrer">打开视频</a>
    }
    return null
  }

  async function retryVideoItem(item: ScriptImportVideoItem) {
    const currentBatch = batchRef.current
    const creationRunId = item.creation_run_id
    if (!currentBatch?.id || !creationRunId) return
    const retryKey = String(creationRunId)
    if (retryingCreationRunIds.has(retryKey)) return

    setRetryingCreationRunIds(current => new Set(current).add(retryKey))
    setPollError('')
    let retryAccepted = false
    try {
      const submitRetry = (confirmRecharge: boolean) => api<unknown>(
        `/api/creation-runs/${encodeURIComponent(retryKey)}/retry`,
        {
          method: 'POST',
          body: JSON.stringify({ confirm_recharge: confirmRecharge }),
        },
      )
      let rawResponse: unknown
      try {
        rawResponse = await submitRetry(false)
      } catch (reason) {
        if (
          reason instanceof ApiError
          && stringValue(reason.payload.error_code) === 'retry_recharge_required'
        ) {
          const coinCost = Number(reason.payload.coin_cost || 0)
          const confirmed = window.confirm(
            `这条失败视频的点数已经退回。是否重新扣除 ${coinCost.toLocaleString('zh-CN')} ${me.billing?.name || '光影点'}并再次生成？`,
          )
          if (!confirmed) return
          rawResponse = await submitRetry(true)
        } else {
          throw reason
        }
      }
      const response = asRecord(rawResponse)
      retryAccepted = true
      const nextStatus = stringValue(response.status) || 'created'
      const nextProgress = numberValue(asRecord(response.stage_progress).percent)
        ?? Math.max(1, item.progress || 0)
      setBatch(current => current ? {
        ...current,
        status: 'running',
        required_action: null,
        items: current.items.map(currentItem => (
          String(currentItem.creation_run_id || '') === retryKey
            ? {
                ...currentItem,
                status: nextStatus,
                progress: nextProgress,
                error: '',
                required_action: normalizeRequiredAction(
                  response.required_action ?? response.requiredAction,
                ),
              }
            : currentItem
        )),
      } : current)
      setStep(3)

      const latest = await api<unknown>(
        `/api/script-imports/${encodeURIComponent(currentBatch.id)}`,
        { cache: 'no-store' },
      )
      setBatch(current => normalizeBatch(latest, current))
    } catch (reason) {
      setPollError(errorText(
        reason,
        retryAccepted
          ? '重新尝试已提交，但状态暂时刷新失败'
          : '这条视频暂时无法重新尝试',
      ))
    } finally {
      setRetryingCreationRunIds(current => {
        const next = new Set(current)
        next.delete(retryKey)
        return next
      })
    }
  }

  async function reopenBatchForEditing(item: ScriptImportVideoItem) {
    const currentBatch = batchRef.current
    if (!currentBatch?.id || reopeningForEdit) return
    setReopeningForEdit(true)
    setPollError('')
    try {
      const response = await api<unknown>(
        `/api/script-imports/${encodeURIComponent(currentBatch.id)}/reopen`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      const reopened = normalizeBatch(response)
      setBatch(reopened)
      rememberBatch(me.user.id, reopened.id)
      setStep(2)
      setExpandedScripts(new Set([item.script_id]))
      setReviewError('已移除旧任务中的人物参考图。请确认无人物门店场景图后重新生成。')
    } catch (reason) {
      setPollError(errorText(reason, '暂时无法返回确认信息'))
    } finally {
      setReopeningForEdit(false)
    }
  }

  function renderVideoAction(item: ScriptImportVideoItem) {
    if (itemState(item) === 'success') return renderWorkLink(item)
    if (stringValue(item.error_code) === 'reference_image_privacy_rejected') {
      return (
        <button
          type="button"
          className="btn btn-outline"
          disabled={reopeningForEdit}
          onClick={() => void reopenBatchForEditing(item)}
        >
          {reopeningForEdit ? '正在返回…' : '返回确认信息'}
        </button>
      )
    }
    const retryableFailure = /failed|error/i.test(item.status)
      && Boolean(item.creation_run_id)
      && stringValue(item.error_code) !== 'reference_image_privacy_rejected'
    if (!retryableFailure) return null
    const retryKey = String(item.creation_run_id)
    const retrying = retryingCreationRunIds.has(retryKey)
    return (
      <div className="script-import-video-action-stack">
        <button
          type="button"
          className="btn btn-outline"
          disabled={reopeningForEdit || retrying}
          onClick={() => void reopenBatchForEditing(item)}
        >
          {reopeningForEdit ? '正在返回…' : '修改信息'}
        </button>
        <button
          type="button"
          className="btn btn-outline"
          disabled={retrying || reopeningForEdit}
          onClick={() => void retryVideoItem(item)}
        >
          {retrying ? '正在重新尝试…' : '原样重试'}
        </button>
      </div>
    )
  }

  function renderStepThree() {
    if (!batch) return null
    const running = items.some(item => itemState(item) === 'running')
    const queued = items.some(item => itemState(item) === 'queued')
    const requiredAction = terminal
      ? null
      : batch.required_action
        || items.find(item => (
          itemNeedsAction(item.status) && item.required_action
        ))?.required_action
        || null
    const productionTitle = terminal
      ? '本批视频生成结果'
      : requiredAction?.type === 'open_creation_run'
        ? '有视频需要补充确认'
        : requiredAction
          ? '这批视频还没有开始'
          : running
            ? '正在批量生成独立视频'
            : queued
              ? '视频任务等待开始'
              : '正在创建视频任务'
    const requiredActionLabel = requiredAction?.type === 'open_creation_run'
      ? '需要处理一项信息'
      : requiredAction
        ? '当前批次尚未生成'
        : ''
    return (
      <section className="creation-launch script-import-workspace script-import-production" aria-labelledby="script-import-production-title">
        <div className="script-import-production-heading">
          <div>
            <h3 id="script-import-production-title">{productionTitle}</h3>
            <p>{items.length} 条脚本对应 {items.length} 条视频，不会合并成一条长视频。</p>
          </div>
          <span>{completedCount} / {items.length} 已完成</span>
        </div>

        {requiredAction && (
          <div className="script-import-notice is-warning" role="status">
            <b>{requiredActionLabel}</b>
            <span>{requiredAction.message || '处理完提示信息后，这批视频才能继续。'}</span>
          </div>
        )}

        {pollError && (
          <div className="script-import-notice is-warning" role="status">
            <b>状态刷新暂时中断</b>
            <span>{pollError}，页面会继续自动重试。</span>
          </div>
        )}

        {items.length ? (
          <ol className="script-import-video-list">
            {items.map((item, index) => {
              const state = itemState(item)
              const progress = numberValue(item.progress)
              return (
                <li key={`${item.script_id}-${index}`} data-state={state}>
                  <span className="script-import-video-index">{index + 1}</span>
                  <div className="script-import-video-copy">
                    <div>
                      <b>{item.title || `视频 ${index + 1}`}</b>
                      <span data-state={state}>{itemStatusLabel(item)}</span>
                    </div>
                    {progress !== null && state === 'running' && (
                      <div className="script-import-progress" aria-label={`生成进度 ${progress}%`}>
                        <span style={{ width: `${progress}%` }} />
                      </div>
                    )}
                    {(item.error || item.required_action?.message) && (
                      <p role={item.error ? 'alert' : 'status'}>
                        {item.error || item.required_action?.message}
                      </p>
                    )}
                  </div>
                  <div className="script-import-video-action">{renderVideoAction(item)}</div>
                </li>
              )
            })}
          </ol>
        ) : (
          <div className="script-import-production-waiting" role="status">
            <span aria-hidden="true" />
            <div>
              <b>{requiredAction ? '视频任务尚未开始' : '正在创建视频任务'}</b>
              <small>{requiredAction?.message || '任务明细创建后会自动出现在这里。'}</small>
            </div>
          </div>
        )}

        <footer className="script-import-production-footer">
          <p>
            {terminal
              ? '已经完成的作品可以单独打开；失败任务不会影响其他视频。'
              : requiredAction
                ? '这里会显示真实任务状态；处理提示后，页面会继续自动刷新。'
                : queued && !running
                  ? '任务目前还未开始生成；可以离开页面，返回后会继续恢复进度。'
                  : '可以离开这个页面，返回后会从批次记录恢复进度。'}
          </p>
          {terminal && <button type="button" className="btn btn-primary" onClick={resetImport}>再导入一包脚本</button>}
        </footer>
      </section>
    )
  }

  return (
    <div className="creation-page script-import-page">
      <ScriptImportStages current={step} />

      <header className="creation-page-header">
        <span>已有完整脚本</span>
        <h2>整包识别，逐条生成视频</h2>
        <p>把现成脚本、卖点和画面要求一起粘贴进来。系统会识别门店资料、推广项目和素材需求，确认后每条脚本单独成片。</p>
      </header>

      {me.store && step === 1 && (
        <section className="creation-store-strip" aria-label="当前账号门店资料">
          <div>
            <small>当前账号门店</small>
            <b>{me.store.name}</b>
            <span>{me.store.city || '城市未填写'}</span>
          </div>
          <p>脚本里识别到的新门店信息会先进入核对页，不会在识别时直接覆盖。</p>
          <Link to="/store">查看资料</Link>
        </section>
      )}

      {recovering && !batch ? (
        <section className="creation-launch script-import-workspace">
          <div className="creation-loading" role="status">
            <span aria-hidden="true" />
            <div><b>正在恢复上次脚本批次</b><small>识别结果和成片进度会回到原来的步骤。</small></div>
          </div>
        </section>
      ) : step === 1 ? renderStepOne() : step === 2 ? renderStepTwo() : renderStepThree()}
    </div>
  )
}
