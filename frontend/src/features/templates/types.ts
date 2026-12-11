export const STORE_ATMOSPHERE_TEMPLATE_ID = 'store_atmosphere_offer'
export const STORE_ATMOSPHERE_TEMPLATE_VERSION_ID = 'store_atmosphere_offer_v1'

export interface TemplateGallerySlot {
  slotId: string
  slotType: string
  label: string
  required: boolean
  maxChars: number | null
  count: number | null
}

export interface TemplateGalleryCapabilities {
  bgm: boolean
  userAudioUpload: boolean
  voiceReferenceConsumed: boolean
  voiceClone: boolean
  subtitles: boolean
  textOverlays: boolean
  structureEdit: boolean
}

export interface TemplateGalleryItem {
  galleryTemplateId: string
  galleryTemplateVersionId: string
  versionNumber: number
  status: string
  title: string
  summary: string
  durationSeconds: number
  aspectRatio: string
  mode: string
  presenterMode: string
  requiresExplicitOffer: boolean
  slots: TemplateGallerySlot[]
  requiredAssetCount: number
  capabilities: TemplateGalleryCapabilities
  specSha256: string
}

export interface TemplateGalleryResponse {
  items?: unknown[]
}

type UnknownRecord = Record<string, unknown>

function record(value: unknown): UnknownRecord {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as UnknownRecord
    : {}
}

function text(value: unknown) {
  return typeof value === 'string' ? value.trim() : ''
}

function number(value: unknown) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function flag(value: unknown) {
  return value === true
}

export function normalizeTemplateGalleryItem(value: unknown): TemplateGalleryItem | null {
  const source = record(value)
  const galleryTemplateId = text(source.gallery_template_id)
  const galleryTemplateVersionId = text(source.gallery_template_version_id)
  if (!galleryTemplateId || !galleryTemplateVersionId) return null
  const capabilities = record(source.capabilities)
  const slots = Array.isArray(source.slots)
    ? source.slots.map((slot) => {
        const row = record(slot)
        return {
          slotId: text(row.slot_id),
          slotType: text(row.slot_type),
          label: text(row.label),
          required: flag(row.required),
          maxChars: row.max_chars === undefined ? null : number(row.max_chars),
          count: row.count === undefined ? null : number(row.count),
        }
      }).filter(slot => slot.slotId && slot.label)
    : []
  return {
    galleryTemplateId,
    galleryTemplateVersionId,
    versionNumber: number(source.version_number),
    status: text(source.status),
    title: text(source.title),
    summary: text(source.summary),
    durationSeconds: number(source.duration_seconds),
    aspectRatio: text(source.aspect_ratio),
    mode: text(source.mode),
    presenterMode: text(source.presenter_mode),
    requiresExplicitOffer: flag(source.requires_explicit_offer),
    slots,
    requiredAssetCount: number(source.required_asset_count),
    capabilities: {
      bgm: flag(capabilities.bgm),
      userAudioUpload: flag(capabilities.user_audio_upload),
      voiceReferenceConsumed: flag(capabilities.voice_reference_consumed),
      voiceClone: flag(capabilities.voice_clone),
      subtitles: flag(capabilities.subtitles),
      textOverlays: flag(capabilities.text_overlays),
      structureEdit: flag(capabilities.structure_edit),
    },
    specSha256: text(source.spec_sha256),
  }
}

export function templateCreatePath(item: Pick<TemplateGalleryItem, 'galleryTemplateId' | 'galleryTemplateVersionId'>) {
  const query = new URLSearchParams({
    template: item.galleryTemplateId,
    version: item.galleryTemplateVersionId,
  })
  return `/templates/use?${query.toString()}`
}

export function isStoreAtmosphereTemplate(templateId: string, versionId: string) {
  return (
    templateId === STORE_ATMOSPHERE_TEMPLATE_ID
    && versionId === STORE_ATMOSPHERE_TEMPLATE_VERSION_ID
  )
}
