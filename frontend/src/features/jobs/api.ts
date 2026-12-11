import { api, readToken } from '../../api/client'
import type {
  ActiveCreationRun,
  CancelUnfinishedCoCreateSessionResponse,
  CancelCreationRunResponse,
  CreationRunsResponse,
  JobsResponse,
  UnfinishedCoCreateSession,
  UnfinishedCoCreateSessionsResponse,
  VideoJob,
} from './types'

const JOBS_CACHE_MS = 15_000
let jobsCache: { token: string; expiresAt: number; items: VideoJob[] } | null = null
let jobsRequest: { token: string; promise: Promise<VideoJob[]> } | null = null

export function loadJobs(force = false): Promise<VideoJob[]> {
  const token = readToken() || ''
  if (!force && jobsCache?.token === token && jobsCache.expiresAt > Date.now()) return Promise.resolve(jobsCache.items)
  if (!force && jobsRequest?.token === token) return jobsRequest.promise
  const promise = api<JobsResponse>('/api/video-jobs')
    .then((response) => {
      const items = response.items || []
      if (readToken() === token) jobsCache = { token, expiresAt: Date.now() + JOBS_CACHE_MS, items }
      return items
    })
    .finally(() => {
      if (jobsRequest?.promise === promise) jobsRequest = null
    })
  jobsRequest = { token, promise }
  return promise
}

export async function loadActiveCreationRuns(): Promise<ActiveCreationRun[]> {
  const response = await api<CreationRunsResponse>(
    '/api/creation-runs?active=1&scope=all',
    { cache: 'no-store' },
  )
  return response.items || []
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}

function optionalPositiveInteger(value: unknown): number | null {
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
}

function normalizeUnfinishedSession(value: unknown): UnfinishedCoCreateSession | null {
  const source = asRecord(value)
  const id = optionalPositiveInteger(source.id)
  if (!id) return null
  const storeName = String(source.store_name || '').trim()
  const offerName = String(source.offer_name || '').trim()
  const title = String(source.title || '').trim()
    || [storeName, offerName].filter(Boolean).join(' · ')
    || `团购视频草稿 ${id}`
  return {
    id,
    session_version: optionalPositiveInteger(source.session_version) || 1,
    title,
    target_duration: optionalPositiveInteger(source.target_duration),
    state: String(source.state || 'active'),
    display_status: String(source.display_status || 'draft'),
    status_label: String(source.status_label || '创作尚未完成'),
    status_message: String(source.status_message || '可以回到上次离开的地方继续。'),
    action_label: String(source.action_label || '继续创作'),
    resume_path: String(source.resume_path || `/group-buy/ai/${id}`),
    store_id: optionalPositiveInteger(source.store_id),
    store_name: storeName,
    offer_id: optionalPositiveInteger(source.offer_id),
    offer_name: offerName,
    created_at: String(source.created_at || '').trim() || undefined,
    updated_at: String(source.updated_at || '').trim() || undefined,
    pending_revision_id: optionalPositiveInteger(source.pending_revision_id),
    creation_run_id: optionalPositiveInteger(source.creation_run_id),
    active_chat_operation: Object.keys(asRecord(source.active_chat_operation)).length
      ? asRecord(source.active_chat_operation)
      : null,
  }
}

export async function loadUnfinishedCoCreateSessions(limit = 20): Promise<UnfinishedCoCreateSession[]> {
  const safeLimit = Math.max(1, Math.min(100, Math.trunc(limit) || 20))
  const response = await api<UnfinishedCoCreateSessionsResponse>(
    `/api/group-buy/co-creation-sessions?unfinished=1&limit=${safeLimit}`,
    { cache: 'no-store' },
  )
  return (Array.isArray(response.items) ? response.items : [])
    .map(normalizeUnfinishedSession)
    .filter((item): item is UnfinishedCoCreateSession => Boolean(item))
}

export function createUnfinishedSessionCancelRequestId(sessionId: number) {
  const suffix = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`
  return `cocancel_${sessionId}_${suffix}`.slice(0, 96)
}

export function cancelUnfinishedCoCreateSession(
  sessionId: number,
  requestId: string,
  sessionVersion: number,
): Promise<CancelUnfinishedCoCreateSessionResponse> {
  return api<CancelUnfinishedCoCreateSessionResponse>(
    `/api/group-buy/co-creation-sessions/${sessionId}/cancel`,
    {
      method: 'POST',
      body: JSON.stringify({
        request_id: requestId,
        session_version: sessionVersion,
      }),
    },
  )
}

export function cancelCreationRun(runId: number): Promise<CancelCreationRunResponse> {
  return api<CancelCreationRunResponse>(`/api/creation-runs/${runId}/cancel`, {
    method: 'POST',
    body: JSON.stringify({ reason: 'user_requested' }),
  })
}

export async function loadJob(jobId: number): Promise<VideoJob> {
  return api<VideoJob>(`/api/video-jobs/${jobId}`)
}

export function updateJobCache(job: VideoJob) {
  if (!jobsCache || jobsCache.token !== (readToken() || '')) return
  jobsCache = {
    ...jobsCache,
    items: jobsCache.items.map((item) => item.id === job.id ? job : item),
  }
}

export function invalidateJobsCache() {
  jobsCache = null
  jobsRequest = null
}
