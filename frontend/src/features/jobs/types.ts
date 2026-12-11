export interface ShotJob {
  order: number
  duration?: number
  dialogue?: string
  status: string
  result_url?: string | null
  provider_task_status?: string | null
  started_at?: string | null
  finished_at?: string | null
  error?: string | null
}

export interface VideoJob {
  id: number
  status: string
  template_title?: string
  title?: string
  presenter_mode?: 'platform' | 'own' | 'generated' | 'none'
  person_name?: string
  scene_name?: string
  store_name?: string
  product_name?: string
  cover_url?: string | null
  quality_tier?: string
  created_at?: string
  duration_seconds?: number
  result_video_url?: string | null
  aspect_ratio?: string
  provider?: string
  cost_amount?: number
  coin_cost?: number
  coin_refunded?: boolean
  refund_reason?: string | null
  error_message?: string | null
  script_text?: string
  shot_jobs?: ShotJob[]
}

export interface JobsResponse {
  items: VideoJob[]
}

export type UnfinishedCoCreateDisplayStatus =
  | 'draft'
  | 'ai_working'
  | 'pending_review'
  | 'awaiting_materials'
  | string

export interface UnfinishedCoCreateSession {
  id: number
  session_version: number
  title: string
  target_duration?: number | null
  state: string
  display_status: UnfinishedCoCreateDisplayStatus
  status_label: string
  status_message: string
  action_label: string
  resume_path: string
  store_id?: number | null
  store_name?: string
  offer_id?: number | null
  offer_name?: string
  created_at?: string
  updated_at?: string
  pending_revision_id?: number | null
  creation_run_id?: number | null
  active_chat_operation?: Record<string, unknown> | null
}

export interface UnfinishedCoCreateSessionsResponse {
  items: unknown[]
}

export interface CancelUnfinishedCoCreateSessionResponse {
  state?: string
  session_version?: number
  already_cancelled?: boolean
  idempotent_replay?: boolean
  session?: {
    id?: number
    state?: string
  }
}

export interface ActiveCreationRun {
  id: number
  status: string
  job_id?: number | null
  title?: string
  store_id?: number
  group_buy_cocreate_session_id?: number | null
  required_action?: {
    path?: string
    message?: string
  } | null
  stage_progress?: {
    label?: string
    percent?: number
  } | null
  cancelability?: {
    can_cancel: boolean
    code?: string
    message?: string
  } | null
  can_cancel?: boolean
  cancel_message?: string
  created_at?: string
}

export interface CreationRunsResponse {
  items: ActiveCreationRun[]
}

export interface CancelCreationRunResponse extends ActiveCreationRun {
  cancellation?: {
    status?: string
    message?: string
    coin_refunded?: boolean
  } | null
}
