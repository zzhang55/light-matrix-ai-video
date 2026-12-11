export type CreationMode = 'direct_video' | 'scripts_first'
export type CreationPlatform = 'douyin' | 'meituan'
export type CreationContentMode = 'auto' | 'boss_talk' | 'ai_micro_story'
export type CreationPresenterMode = 'platform' | 'own' | 'generated' | 'none'
export type CreationAssetKind = 'person' | 'scene' | 'product'

export interface CreativeReferenceAnalysis {
  source_summary: string
  mechanism_summary: string
  mechanisms: string[]
  adaptation_direction: string
  interaction_idea: string
  shooting_note: string
  copy_risk: string
  generation_instruction: string
}

export interface CreativeReferenceAnalysisResponse {
  analysis: CreativeReferenceAnalysis
}

export interface CreationRunPayload {
  request_id: string
  raw_instruction: string
  store_brief?: string
  offer_brief?: string
  mode: CreationMode
  source_type?: 'template_gallery' | 'group_buy_workspace'
  group_buy_mode?: 'ai_co_create' | 'massage_template'
  group_buy_store_id?: number
  group_buy_offer_version?: number
  voice_asset_id?: number
  service_room_asset_id?: number
  gallery_template_id?: string
  gallery_template_version_id?: string
  template_inputs?: {
    project_name: string
    project_selling_point: string
    cta_text: string
  }
  offer_id?: number
  platform?: CreationPlatform
  content_mode?: CreationContentMode
  target_duration?: number
  presenter_mode?: CreationPresenterMode
  presenter_profile_id?: number | null
  person_asset_id?: number | null
  max_video_coin_cost: number
  max_script_coin_cost?: number
}

export interface CreationOfferSummary {
  id: number | null
  name: string
  dealPrice: string
  duration: string
  platforms: CreationPlatform[]
}

export interface CreationRequiredAction {
  code: string
  label: string
  message: string
  path: string
  stage: string
  coinCost: number | null
}

export interface CreationAssetRequirement {
  requirementId: string
  label: string
  purpose: string
  allowedAssetKinds: CreationAssetKind[]
  evidenceAssetIds: number[]
  count: number
  required: boolean
}

export interface CreationAssetPlanSnapshot {
  generationMode: string
  selectionGuidance: string
  requirements: CreationAssetRequirement[]
}

export interface CreationAssetBinding {
  requirementId: string
  assetId: number
}

export interface CreationRoleReferenceSpec {
  roleId: string
  roleLabel: string
  speakerRoles: string[]
  dialogueSegmentIds: string[]
  visibleOnScreen: boolean
}

export interface CreationVoiceReferenceDraft {
  id?: number
  name: string
  mimeType: string
  sizeBytes: number
  dataUrl?: string
  playbackUrl?: string
  consentConfirmed?: boolean
  modelDelivery?: string
  deliveryNote?: string
}

export interface CreationRoleReferenceDraft {
  roleId: string
  roleLabel: string
  voiceReference: CreationVoiceReferenceDraft | null
}

export interface CreationRoleReferenceSnapshot extends CreationRoleReferenceDraft {
  speakerRoles: string[]
  dialogueSegmentIds: string[]
  visibleOnScreen: boolean
  personAssetId: number | null
  personMode: 'reference' | 'generated'
  voiceMode: 'reference' | 'generated'
}

export interface CreationResumePayload {
  run_revision?: string
  asset_bindings?: Array<{
    requirement_id: string
    asset_id: number
  }>
  role_references?: {
    version: 1
    roles: Array<{
      role_id: string
      role_label: string
      person_asset_id: number | null
      voice_reference: null | {
        id?: number
        name: string
        mime_type: string
        size_bytes: number
        data_url?: string
        consent_confirmed?: boolean
      }
    }>
  }
}

export interface CreationReadinessCheck {
  key: string
  label: string
  ready: boolean
  blocking: boolean
  message: string
  action: CreationRequiredAction | null
}

export interface CreationReadiness {
  ready: boolean
  estimatedCoinCost: number | null
  maxVideoCoinCost: number | null
  defaultPlatform: CreationPlatform
  defaultOfferId: number | null
  defaultOffer: CreationOfferSummary | null
  recommendedContentMode: CreationContentMode
  checks: CreationReadinessCheck[]
  requiredAction: CreationRequiredAction | null
}

export interface CreationScriptShot {
  order: number
  duration: number | null
  dialogue: string
  visual: string
  subtitle: string
  action: string
  camera: string
  performance: string
}

export interface CreationVisualBeat {
  id: string
  start: number | null
  end: number | null
  role: string
  visual: string
  action: string
  camera: string
}

export interface CreationScriptAssetNeed {
  id: string
  label: string
  purpose: string
  kinds: CreationAssetKind[]
  count: number
  required: boolean
}

export interface CreationDialogueSegment {
  segmentId: string
  speakerRole: string
  visibility: string
  delivery: string
  exactText: string
}

export interface CreationDialogueEdit {
  segmentId: string
  exactText: string
}

export interface CreationSegmentRewriteRequest {
  candidateId: string
  sourceHash: string
  targetKind: 'dialogue' | 'visual'
  segmentId: string
  segmentText: string
  selectedText: string
  instruction: string
}

export interface CreationSegmentRewriteResponse {
  selected_text: string
  replacement: string
}

export type CreationWholeRewriteAction = 'discuss' | 'rewrite'

export interface CreationRewriteHistoryMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface CreationRewriteDirection {
  label: string
  instruction: string
}

export interface CreationWholeRewriteRequest {
  candidateId: string
  sourceHash: string
  action: CreationWholeRewriteAction
  segments: CreationDialogueEdit[]
  visualBrief: string
  instruction: string
  history: CreationRewriteHistoryMessage[]
}

export interface CreationWholeRewriteProposal {
  change_summary: string
  segments: Array<{
    segment_id: string
    exact_text: string
  }>
  visual_brief: string
  spoken_character_count: number
}

export interface CreationWholeRewriteResponse {
  action: CreationWholeRewriteAction
  reply: string
  directions: CreationRewriteDirection[]
  proposal: CreationWholeRewriteProposal | null
}

export type CreationScriptEditStatus = 'draft' | 'confirmed'

export interface CreationScriptEditState {
  state: CreationScriptEditStatus
  candidateId: string
  scriptIndex: number
  sourceHash: string
  originalSegments: CreationDialogueSegment[]
  finalSegments: CreationDialogueSegment[] | null
  roughStoryboard: CreationVisualBeat[]
  originalVisualBrief: string
  finalVisualBrief: string | null
}

export interface CreationScriptCandidate {
  id: string
  index: number
  title: string
  direction: string
  hook: string
  scriptText: string
  targetAudience: string
  coreSellingPoint: string
  whyItWorks: string
  subtitleCues: string[]
  musicMood: string
  musicInstruction: string
  cta: string
  materialSuggestions: string[]
  factsUsed: string[]
  missingFacts: string[]
  factNotes: string[]
  riskNotes: string[]
  duration: number | null
  score: number | null
  selected: boolean
  recommended: boolean
  status: string
  dialogueSegments: CreationDialogueSegment[]
  shots: CreationScriptShot[]
  visualBrief: string
  peoplePlan: string[]
  scenePlan: string[]
  visualBeats: CreationVisualBeat[]
  assetNeeds: CreationScriptAssetNeed[]
  selectionGuidance: string
  noSubtitles: boolean
}

export type CreationScriptSlotStatus = 'queued' | 'generating' | 'ready' | 'failed' | 'skipped'

export interface CreationScriptSlot {
  candidateId: string
  index: number
  direction: string
  routeId: string
  status: CreationScriptSlotStatus
  script: CreationScriptCandidate | null
  failureCategory: string
  failureMessage: string
  retryable: boolean
  attemptCount: number
}

export interface CreationScriptSlotCounts {
  total: number
  ready: number
  generating: number
  queued: number
  failed: number
  skipped: number
}

export interface CreationStepItem {
  label: string
  value: string
}

export interface CreationStepDetail {
  /** Normalized to a zero-based index for the seven visible UI steps. */
  index: number
  key: string
  title: string
  summary: string
  items: CreationStepItem[]
  available: boolean
  isCurrent: boolean
}

export interface CreationGalleryTemplateRef {
  galleryTemplateId: string
}

export interface CreationGalleryTemplateVersionRef {
  galleryTemplateId: string
  galleryTemplateVersionId: string
  versionNumber: number | null
  formatVersion: number | null
  specSha256: string
  rightsStatus: string
}

export interface CreationRun {
  id: string
  requestId: string
  scriptBatchId: string
  scriptAttempt: number
  status: string
  stageCode: string
  stageIndex: number
  stageLabel: string
  progress: number
  mode: CreationMode
  sourceType: string
  groupBuyMode: string
  galleryTemplateId: string
  galleryTemplateVersionId: string
  galleryTemplateRef: CreationGalleryTemplateRef | null
  galleryTemplateVersionRef: CreationGalleryTemplateVersionRef | null
  templateSpecSha256: string
  templateInputSha256: string
  templateExecutionSha256: string
  platform: CreationPlatform
  offerId: number | null
  contentMode: CreationContentMode
  estimatedCoinCost: number | null
  scriptCoinCost: number | null
  chargedCoinCost: number | null
  scripts: CreationScriptCandidate[]
  scriptSlots: CreationScriptSlot[]
  scriptSlotCounts: CreationScriptSlotCounts
  scriptBatchStatus: string
  stepDetails: CreationStepDetail[]
  scriptEdit: CreationScriptEditState | null
  selectionConfirmed: boolean
  selectedScriptId: string
  selectedScriptIndex: number | null
  assetPlanSnapshot: CreationAssetPlanSnapshot | null
  assetBindingsSnapshot: CreationAssetBinding[]
  roleReferenceSpecs: CreationRoleReferenceSpec[]
  roleReferencesSnapshot: CreationRoleReferenceSnapshot[]
  jobId: string
  resultVideoUrl: string
  requiredAction: CreationRequiredAction | null
  error: string
  retryable: boolean
  createdAt: string
  updatedAt: string
}

export interface StoredCreationSubmission {
  version: 1
  store_id?: number
  request_id: string
  run_id?: string
  payload: CreationRunPayload
  created_at: string
}
