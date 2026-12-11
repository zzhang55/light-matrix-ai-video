export type ScriptImportStep = 1 | 2 | 3

export interface ScriptImportStoreDraft {
  name: string
  city: string
  industry: string
  description: string
  selling_points: string
  [key: string]: unknown
}

export interface ScriptImportOfferDraft {
  id: string
  name: string
  price: string
  duration: string
  components: ScriptImportOfferComponent[]
  needs_confirmation: string[]
  [key: string]: unknown
}

export interface ScriptImportOfferComponent {
  name: string
  duration: string
  duration_minutes: number | null
  [key: string]: unknown
}

export interface ScriptImportAssetRequirements {
  person: string
  scene: string
  product: string
  reference_images: string
  [key: string]: unknown
}

export type ScriptImportReferenceImageKind = 'person' | 'scene' | 'product'

export interface ScriptImportUploadedReferenceImage {
  id: string
  name: string
  kind: ScriptImportReferenceImageKind
  data_url: string
  consent_checked: boolean
  asset_origin?: 'merchant_upload' | 'ai_generated' | string
  reference_role?: 'store_scene' | 'generated_story_frame' | 'project_detail' | string
  contains_generated_person?: boolean
  generated_from_person_asset_id?: number | null
  generated_from_store_asset_id?: number | null
  prompt_summary?: string
  [key: string]: unknown
}

export interface ScriptImportVisualReferencePlan {
  version: number
  has_visible_people: boolean
  person_generation_mode: 'text_only' | string
  needs_generated_story_frame: boolean
  needs_reference_person: boolean
  person_continuity_requested: boolean
  person_role: string
  person_reason: string
  needs_reference_store: boolean
  store_reason: string
  needs_reference_product: boolean
  product_reason: string
  person_subjects: string[]
  store_subjects: string[]
  product_subjects: string[]
  generated_frame_title: string
  allowed_reference_roles: string[]
  blocked_reference_roles: string[]
  [key: string]: unknown
}

export type ScriptImportReferenceAudioPurpose = 'voice_style' | 'music_mood' | 'rhythm'

export interface ScriptImportUploadedReferenceAudio {
  name: string
  mime_type: string
  data_url: string
  size_bytes: number
  purpose: ScriptImportReferenceAudioPurpose
  playback_url?: string
  [key: string]: unknown
}

export interface ScriptImportScriptDraft {
  id: string
  selected_offer_temp_id: string
  title: string
  style: string
  declared_duration_seconds: string
  voiceover: string
  ending_subtitle: string
  visual_notes: string
  asset_requirements: ScriptImportAssetRequirements
  uploaded_reference_images: ScriptImportUploadedReferenceImage[]
  uploaded_reference_audio: ScriptImportUploadedReferenceAudio | null
  visual_reference_plan: ScriptImportVisualReferencePlan
  reference_person_asset_id: number | null
  reference_store_asset_id: number | null
  warnings: string[]
  missing_fields: string[]
  status: string
  progress: number | null
  job_id: string
  work_url: string
  result_video_url: string
  error: string
  [key: string]: unknown
}

export interface ScriptImportStoreGroup {
  id: string
  matched_store_id: number | null
  store: ScriptImportStoreDraft
  store_facts: ScriptImportStoreFact[]
  offers: ScriptImportOfferDraft[]
  scripts: ScriptImportScriptDraft[]
  warnings: string[]
  [key: string]: unknown
}

export interface ScriptImportStoreFact {
  id: string
  label: string
  value: string
  category: string
  source_text: string
  confirmed: boolean
  [key: string]: unknown
}

export interface ScriptImportRequiredAction {
  type: string
  message: string
  creation_run_id: number | string | null
  [key: string]: unknown
}

export interface ScriptImportVideoItem {
  script_id: string
  title: string
  status: string
  progress: number | null
  creation_run_id: number | string | null
  job_id: string
  work_url: string
  result_video_url: string
  error: string
  required_action: ScriptImportRequiredAction | null
  [key: string]: unknown
}

export interface ScriptImportPreviewDialogueSegment {
  segment_id: string
  exact_text: string
  delivery: string
  [key: string]: unknown
}

export interface ScriptImportPreviewVisualBeat {
  beat_id: string
  start_seconds: number
  end_seconds: number
  visual: string
  purpose: string
  [key: string]: unknown
}

export interface ScriptImportExecutionPreview {
  script_id: string
  title: string
  declared_duration_seconds: number | null
  execution_duration_seconds: number
  style_direction: string
  adaptation_note: string
  dialogue_segments: ScriptImportPreviewDialogueSegment[]
  visual_beats: ScriptImportPreviewVisualBeat[]
  offer: {
    temp_id: string
    name: string
    price: string
    total_duration: string
    [key: string]: unknown
  } | null
  [key: string]: unknown
}

export interface ScriptImportBatch {
  id: string
  status: string
  source_text: string
  store_groups: ScriptImportStoreGroup[]
  warnings: string[]
  unclassified: string[]
  selected_script_ids: string[]
  shared_reference_audio?: ScriptImportUploadedReferenceAudio | null
  items: ScriptImportVideoItem[]
  required_action: ScriptImportRequiredAction | null
  [key: string]: unknown
}

export type ScriptImportBatchResponse =
  | ScriptImportBatch
  | { batch: ScriptImportBatch }

export interface ScriptImportStartPayload {
  store_groups: Array<Record<string, unknown>>
  selected_script_ids: string[]
  shared_reference_audio: ScriptImportUploadedReferenceAudio | null
}
