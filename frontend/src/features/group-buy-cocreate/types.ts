export type CoCreateSessionId = string | number

export type CoCreateSessionState =
  | 'initializing'
  | 'active'
  | 'confirming'
  | 'handoff_ready'
  | 'handed_off'
  | 'cancelled'
  | string

export type CoCreateRevisionStatus =
  | 'pending'
  | 'applied'
  | 'confirmed'
  | 'superseded'
  | 'stale'
  | string

export type CoCreateChatOperationStatus =
  | 'queued'
  | 'running'
  | 'repairing'
  | 'retrying'
  | 'succeeded'
  | 'failed'
  | 'cancel_requested'
  | 'cancelled'
  | 'unknown'

export interface CoCreateChatErrorDetails {
  estimated_seconds?: number
  target_seconds?: number
  overflow_seconds?: number
  actual_units?: number
  recommended_max_units?: number
  segment_index?: number
  [key: string]: unknown
}

export interface CoCreateChatOperation {
  request_id: string
  status: CoCreateChatOperationStatus
  attempt: number
  max_attempts: number
  error_category?: string
  failure_code?: string
  error_code?: string
  error_details?: CoCreateChatErrorDetails
  error_message?: string
  status_message?: string
  retryable: boolean
  retry_mode?: 'transient' | 'repair' | 'none' | string
  repair_kind?: string
  repair_round?: number
  next_action?: string
  user_message_id?: string | number
  assistant_message_id?: string | number
  client_message_id?: string
  retry_of_request_id?: string
  response_type?: 'discussion' | 'clarification' | 'proposal' | string
  proposal_revision_id?: string | number
  stale?: boolean
  created_at?: string
  updated_at?: string
  started_at?: string
  completed_at?: string
}

export interface CoCreateDialogueSegment {
  segment_id: string
  label?: string
  speaker_role?: string
  exact_text: string
  start: number
  end: number
}

export interface CoCreateVisualBeat {
  id: string
  title: string
  start: number
  end: number
  visual: string
  action: string
  camera: string
  reference_roles: string[]
}

export interface CoCreateValidationIssue {
  code?: string
  message: string
  severity?: 'info' | 'warning' | 'error' | 'blocking' | string
}

export interface CoCreateTimelineUpgradeError {
  code?: string
  message: string
  details?: Record<string, unknown>
}

export interface CoCreateRevision {
  id?: string | number
  revision: number
  parent_revision?: number | null
  status: CoCreateRevisionStatus
  title?: string
  dialogue_segments: CoCreateDialogueSegment[]
  visual_brief?: string
  visual_beats?: CoCreateVisualBeat[]
  target_duration: number
  total_duration?: number
  asset_requirements?: Record<string, unknown> | Array<Record<string, unknown>>
  draft_hash?: string
  facts_digest?: string
  source?: 'initial_ai' | 'ai_proposal' | 'manual_edit' | string
  change_summary?: string | string[]
  verified_facts?: string[]
  validation_issues?: CoCreateValidationIssue[]
  timeline_upgrade_error?: CoCreateTimelineUpgradeError | null
  estimated_duration_seconds?: number
  created_at?: string
}

export interface CoCreateMessage {
  id?: string | number
  client_message_id?: string
  role: 'user' | 'assistant' | 'system'
  kind?: 'message' | 'question' | 'suggestion' | 'status' | string
  content: string
  operation_status?: 'queued' | 'processing' | 'completed' | 'failed' | string
  operation_request_id?: string
  error_category?: string
  error_code?: string
  created_at?: string
  optimistic?: boolean
}

export interface CoCreateContextSnapshot {
  id?: number
  name?: string
  city?: string
  price_text?: string
  deal_price?: string
  service_duration?: string
  source_text?: string
  [key: string]: unknown
}

export interface CoCreateSession {
  id: CoCreateSessionId
  state: CoCreateSessionState
  session_version: number
  store_id: number
  offer_id: number
  offer_version: number
  store_snapshot?: CoCreateContextSnapshot
  offer_snapshot?: CoCreateContextSnapshot
  context_digest?: string
  facts_digest?: string
  current_revision_id?: string | number | null
  pending_revision_id?: string | number | null
  confirmed_revision_id?: string | number | null
  creation_run_id?: string | number | null
  created_at?: string
  updated_at?: string
  cancelled_at?: string | null
}

export type CoCreateHandoffStage =
  | 'preparing_materials'
  | 'awaiting_materials'
  | 'awaiting_cost_confirmation'
  | 'generating'
  | 'completed'
  | 'failed'
  | string

export interface CoCreateHandoff {
  stage?: CoCreateHandoffStage
  status?: string
  message?: string
  progress?: number
  missing_assets?: string[]
  creation_run_id?: string | number | null
  video_url?: string
  error?: string
}

export type CoCreateDirectorPlanStatus = 'draft' | 'confirmed' | string

export interface CoCreateDirectorPlan {
  id: string | number
  status: CoCreateDirectorPlanStatus
  version: number
  planner_source?: string
  planner_warning?: string
  last_instruction?: string
  created_at?: string
  updated_at?: string
  confirmed_at?: string | null
}

export interface CoCreateExecutionSegment {
  index: number
  duration_seconds: number
  dialogue: string
  visual_intent: string
  transition: string
  reference_strategy: string
}

export interface CoCreateExecutionPlan {
  rationale: string
  total_duration_seconds: number
  segment_count: number
  segments: CoCreateExecutionSegment[]
  required_asset_roles: string[]
  effective_required_asset_roles?: string[]
  adapter_warnings?: string[]
  estimated_coin_cost: number
  plan_hash: string
}

export type CoCreateMaterialAssetKind = 'person' | 'scene' | 'product'

export interface CoCreateMaterialCandidate {
  asset_id: number
  disabled: boolean
  error_code?: string
  error?: string
  name?: string
  scene_role?: string
}

export interface CoCreateMaterialRequirement {
  requirement_id: string
  label: string
  purpose: string
  allowed_asset_kinds: CoCreateMaterialAssetKind[]
  count: number
  required: boolean
  candidates?: CoCreateMaterialCandidate[]
}

export interface CoCreateMaterialBinding {
  requirement_id: string
  asset_id: number
}

export interface CoCreateSegmentSceneSelection {
  segment_index: number
  use_scene_reference: boolean
  scene_asset_id: number | null
}

export interface CoCreateMaterialSelection {
  person_asset_id: number | null
  voice_asset_id: number | null
  bindings: CoCreateMaterialBinding[]
  segment_scene_assignments?: CoCreateSegmentSceneSelection[]
  segment_assignments_hash?: string
  selection_hash?: string
}

export interface CoCreateMaterialArrangementActor {
  required: boolean
  usage_scope: 'full_video' | string
  recommended_asset_id: number | null
  selected_asset_id?: number | null
  reason: string
  source: string
}

export interface CoCreateMaterialSceneAssignment {
  required: boolean
  recommended_asset_id: number | null
  selected_asset_id: number | null
  allowed_scene_roles: string[]
  reason: string
  source: string
  candidate_asset_ids: number[]
  compatibility?: string
  warnings?: string[]
}

export interface CoCreateMaterialArrangementSegment {
  segment_index: number
  start_seconds: number
  end_seconds: number
  duration_seconds: number
  dialogue_segment_ids: string[]
  visual_beat_ids: string[]
  visual_summary: string
  person_usage: 'on_screen' | 'not_used' | string
  scene_assignment: CoCreateMaterialSceneAssignment
  warnings?: string[]
}

export interface CoCreateMaterialArrangement {
  schema_version: number
  planner_source: 'ai' | 'deterministic' | string
  disclosure: string
  arrangement_hash: string
  base_arrangement_hash?: string
  planner_warning?: string
  person: CoCreateMaterialArrangementActor
  voice: CoCreateMaterialArrangementActor
  segments: CoCreateMaterialArrangementSegment[]
}

export interface CoCreateProductionQuote {
  quote_hash: string
  estimated_coin_cost: number
  material_selection: CoCreateMaterialSelection
  selection_hash?: string
  script_hash?: string
  plan_hash?: string
  arrangement_hash?: string
  segment_assignments_hash?: string
  quoted_at?: string
  expires_at?: string
}

export interface CoCreateProductionPreparation {
  status?: 'awaiting_materials' | 'awaiting_quote' | 'quoted' | 'blocked' | string
  plan_id: string | number
  version: number
  plan_hash: string
  script_revision_id?: string | number | null
  script_hash?: string
  material_requirements: CoCreateMaterialRequirement[]
  material_arrangement?: CoCreateMaterialArrangement | null
  voice_required?: boolean
  voice_candidates?: CoCreateMaterialCandidate[]
  material_selection?: CoCreateMaterialSelection | null
  quote?: CoCreateProductionQuote | null
  disabled?: boolean
  error_code?: string
  error?: string
}

export interface CoCreateProductionSegmentProgress {
  index: number
  duration_seconds: number
  status: string
}

export interface CoCreateProductionProgress {
  phase: string
  current_segment: number | null
  total_segments: number
  completed_segments: number
  segments: CoCreateProductionSegmentProgress[]
  compose_status: string
}

export interface CoCreateSessionSnapshot {
  session: CoCreateSession
  current_revision: CoCreateRevision | null
  pending_revision: CoCreateRevision | null
  confirmed_revision?: CoCreateRevision | null
  handoff?: CoCreateHandoff | null
  director_plan?: CoCreateDirectorPlan | null
  execution_plan?: CoCreateExecutionPlan | null
  production_preparation?: CoCreateProductionPreparation | null
  production_progress?: CoCreateProductionProgress | null
  active_chat_operation?: CoCreateChatOperation | null
  latest_chat_operation?: CoCreateChatOperation | null
}

export interface CoCreateMessageSubmission extends CoCreateSessionSnapshot {
  operation: CoCreateChatOperation
  user_message?: CoCreateMessage | null
  idempotent_replay?: boolean
}

export interface CoCreateMessagesPage {
  items: CoCreateMessage[]
  next_cursor?: string | null
  has_more?: boolean
}

export interface CreateCoCreateSessionInput {
  store_id: number
  offer_id: number
  expected_offer_version: number
  request_id: string
  initial_message?: string
  start_from_blank?: boolean
}

export interface SaveCoCreateDraftInput {
  request_id: string
  base_revision: number
  session_version: number
  title?: string
  target_duration: number
  dialogue_segments: CoCreateDialogueSegment[]
  visual_beats: CoCreateVisualBeat[]
  visual_brief?: string
  asset_requirements?: Record<string, unknown> | Array<Record<string, unknown>>
}

export interface CoCreateRevisionDraft {
  title?: string
  target_duration: number
  dialogue_segments: CoCreateDialogueSegment[]
  visual_beats: CoCreateVisualBeat[]
  visual_brief?: string
  asset_requirements?: Record<string, unknown> | Array<Record<string, unknown>>
}

export interface SavePendingCoCreateDraftInput {
  request_id: string
  draft: CoCreateRevisionDraft
  base_revision: number
  session_version: number
  expected_pending_hash: string
}

export interface DiscardPendingCoCreateDraftInput {
  request_id: string
  base_revision: number
  session_version: number
  expected_pending_hash: string
}

export interface SendCoCreateMessageInput {
  request_id: string
  client_message_id: string
  base_revision: number
  session_version: number
  content: string
  intent?: 'auto' | 'discuss' | 'rewrite'
  action?: 'auto' | 'discuss' | 'rewrite'
}

export type CoCreateApplySection = 'dialogue' | 'visual' | 'meta'

export interface ApplyCoCreateRevisionInput {
  request_id: string
  base_revision: number
  session_version: number
  sections?: CoCreateApplySection[]
  confirmation_message?: string
  client_message_id?: string
}

export interface ConfirmCoCreateScriptInput {
  request_id: string
  revision: number
  draft_hash: string
  session_version?: number
}

export interface ReplanCoCreateDirectorPlanInput {
  request_id: string
  plan_id: string | number
  expected_version: number
  expected_plan_hash: string
  instruction: string
}

export interface ConfirmCoCreateDirectorPlanInput {
  request_id: string
  plan_id: string | number
  expected_version: number
  expected_plan_hash: string
  quote_hash: string
  max_video_coin_cost: number
}

export interface QuoteCoCreateProductionInput {
  request_id: string
  plan_id: string | number
  expected_version: number
  expected_plan_hash: string
  expected_arrangement_hash?: string
  material_selection: CoCreateMaterialSelection
}

export interface ArrangeCoCreateMaterialsInput {
  request_id: string
  plan_id: string | number
  expected_version: number
  expected_plan_hash: string
}

export interface CoCreateDirectorPlanUpdate {
  director_plan: CoCreateDirectorPlan | null
  execution_plan: CoCreateExecutionPlan | null
  production_preparation?: CoCreateProductionPreparation | null
  snapshot: CoCreateSessionSnapshot | null
}

export interface GroupBuyCoCreatePageProps {
  sessionId?: CoCreateSessionId | null
  storeId?: number | null
  offerId?: number | null
  expectedOfferVersion?: number | null
  initialBrief?: string
  storeName?: string
  offerName?: string
  billingName?: string
  onSessionCreated?: (snapshot: CoCreateSessionSnapshot) => void
  onChangeContext?: () => void
  onOpenMaterials?: (snapshot: CoCreateSessionSnapshot) => void
  onOpenWorks?: (snapshot: CoCreateSessionSnapshot) => void
  renderHandoff?: (snapshot: CoCreateSessionSnapshot) => React.ReactNode
}
