import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  cancelUnfinishedCoCreateSession,
  cancelCreationRun,
  createUnfinishedSessionCancelRequestId,
  loadActiveCreationRuns,
  loadJobs,
  loadUnfinishedCoCreateSessions,
} from '../features/jobs/api'
import { formatDate, isActiveStatus, statusLabel } from '../features/jobs/format'
import type { ActiveCreationRun, UnfinishedCoCreateSession, VideoJob } from '../features/jobs/types'
import { WorksGallery } from '../features/jobs/WorksGallery'
import { WorksPlayer } from '../features/jobs/WorksPlayer'

const backgroundRunStatuses = new Set([
  'created', 'validating', 'parsing_brief', 'generating_scripts',
  'selecting_script', 'resolving_assets', 'planning_video', 'submitting',
  'submitted', 'generating_media', 'editing', 'validating_output',
])

export function JobsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [jobs, setJobs] = useState<VideoJob[]>([])
  const [runs, setRuns] = useState<ActiveCreationRun[]>([])
  const [drafts, setDrafts] = useState<UnfinishedCoCreateSession[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [actionNotice, setActionNotice] = useState('')
  const [selectedJob, setSelectedJob] = useState<VideoJob | null>(null)
  const returnFocusRef = useRef<HTMLButtonElement | null>(null)
  const continueSectionRef = useRef<HTMLElement | null>(null)
  const continueHeadingRef = useRef<HTMLHeadingElement | null>(null)
  const refreshInFlightRef = useRef<Promise<void> | null>(null)
  const cancelledDraftIdsRef = useRef(new Set<number>())

  const refresh = useCallback((force = false) => {
    if (refreshInFlightRef.current) return refreshInFlightRef.current
    const request = (async () => {
      try {
        const [jobsResult, runsResult, draftsResult] = await Promise.allSettled([
          loadJobs(force),
          loadActiveCreationRuns(),
          loadUnfinishedCoCreateSessions(),
        ])
        const failures: string[] = []
        if (jobsResult.status === 'fulfilled') setJobs(jobsResult.value)
        else failures.push(jobsResult.reason instanceof Error ? jobsResult.reason.message : '作品加载失败')
        if (runsResult.status === 'fulfilled') setRuns(runsResult.value)
        else failures.push(runsResult.reason instanceof Error ? runsResult.reason.message : '任务加载失败')
        if (draftsResult.status === 'fulfilled') {
          setDrafts(draftsResult.value.filter(draft => !cancelledDraftIdsRef.current.has(draft.id)))
        }
        else failures.push(draftsResult.reason instanceof Error ? draftsResult.reason.message : '未完成创作加载失败')
        setError(failures.join('；'))
      } finally {
        setLoading(false)
      }
    })()
    refreshInFlightRef.current = request
    void request.finally(() => {
      if (refreshInFlightRef.current === request) refreshInFlightRef.current = null
    })
    return request
  }, [])

  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => {
    const hasBackgroundRun = runs.some(run => backgroundRunStatuses.has(run.status))
    const hasWorkingDraft = drafts.some(draft => draft.display_status === 'ai_working')
    if (!hasBackgroundRun && !hasWorkingDraft && !jobs.some((job) => isActiveStatus(job.status))) return
    const timer = window.setInterval(() => { void refresh(true) }, 3_000)
    return () => window.clearInterval(timer)
  }, [drafts, jobs, refresh, runs])

  const works = useMemo(
    () => jobs.filter((job) => job.status === 'success' && Boolean(job.result_video_url)),
    [jobs],
  )
  const activeJobs = useMemo(
    () => jobs.filter((job) => isActiveStatus(job.status)),
    [jobs],
  )
  const runByJobId = useMemo(() => new Map(
    runs
      .filter(run => Number(run.job_id || 0) > 0)
      .map(run => [Number(run.job_id), run]),
  ), [runs])
  const preparingRuns = useMemo(
    () => runs.filter(run => !run.job_id || !activeJobs.some(job => job.id === Number(run.job_id))),
    [activeJobs, runs],
  )
  const activeCount = preparingRuns.length + activeJobs.length
  const requestedJobId = Number(searchParams.get('play'))

  useEffect(() => {
    if (!Number.isInteger(requestedJobId) || requestedJobId <= 0 || selectedJob) return
    const requestedJob = works.find((job) => job.id === requestedJobId)
    if (!requestedJob) return
    setSelectedJob(requestedJob)
    setSearchParams({}, { replace: true })
  }, [requestedJobId, selectedJob, setSearchParams, works])

  const openPlayer = useCallback((job: VideoJob, trigger: HTMLButtonElement) => {
    returnFocusRef.current = trigger
    setSelectedJob(job)
  }, [])

  const closePlayer = useCallback(() => {
    setSelectedJob(null)
  }, [])

  const handleCancelled = useCallback(async (message: string) => {
    setActionNotice(message)
    if (refreshInFlightRef.current) await refreshInFlightRef.current
    await Promise.resolve()
    await refresh(true)
  }, [refresh])

  const handleDraftCancelled = useCallback(async (draftId: number) => {
    cancelledDraftIdsRef.current.add(draftId)
    setDrafts(current => current.filter(draft => draft.id !== draftId))
    setActionNotice('未完成创作已取消，已有成片不会受到影响。')
    window.requestAnimationFrame(() => {
      const nextAction = continueSectionRef.current?.querySelector<HTMLAnchorElement>(
        '.unfinished-creation-card__action',
      )
      if (nextAction) nextAction.focus()
      else continueHeadingRef.current?.focus()
    })
    if (refreshInFlightRef.current) await refreshInFlightRef.current
    await refresh(true)
  }, [refresh])

  return (
    <div className="works-page" aria-busy={loading}>
      <div className="works-page-head">
        <div>
          <h2>创作与作品</h2>
          <p>没做完的脚本、生成中的任务和已经完成的成片，都可以从这里接着处理。</p>
        </div>
        <div className="works-page-actions">
          <span className="works-count">
            <span>{drafts.length} 条待继续</span>
            <i aria-hidden="true" />
            <span>{activeCount} 项生成中</span>
            <i aria-hidden="true" />
            <span>{works.length} 条成片</span>
          </span>
        </div>
      </div>
      {actionNotice && (
        <div className="works-action-notice" role="status">
          <span>{actionNotice}</span>
          <button type="button" onClick={() => setActionNotice('')} aria-label="关闭提示">关闭</button>
        </div>
      )}
      {loading ? (
        <WorksSkeleton />
      ) : error && jobs.length === 0 && runs.length === 0 && drafts.length === 0 ? (
        <div className="migration-inline-error">
          <b>暂时无法加载创作记录</b>
          <span>{error}</span>
          <button className="btn btn-ghost" onClick={() => void refresh(true)}>重新加载</button>
        </div>
      ) : (
        <>
          {error && (
            <div className="works-refresh-notice" role="status">
              <span>已有创作记录仍可查看，部分内容暂时没有刷新。</span>
              <button type="button" onClick={() => void refresh(true)}>重试</button>
            </div>
          )}
          <section
            ref={continueSectionRef}
            className="continue-creation-section"
            aria-labelledby="continue-creation-heading"
          >
            <div className="creative-section-heading">
              <div>
                <h3 ref={continueHeadingRef} id="continue-creation-heading" tabIndex={-1}>待你继续</h3>
                <p>草稿、待确认的 AI 修改和待选素材都保存在这里。</p>
              </div>
              <span>{drafts.length} 条</span>
            </div>
            {drafts.length ? (
              <div className="unfinished-creation-list">
                {drafts.map(draft => (
                  <UnfinishedCreationCard
                    key={draft.id}
                    draft={draft}
                    onCancelled={handleDraftCancelled}
                  />
                ))}
              </div>
            ) : (
              <div className="creative-section-empty">
                <b>当前没有待继续的创作</b>
                <span>从团购引流开始一条新视频，离开时进度会自动保存在这里。</span>
                <Link to="/group-buy">开始团购创作</Link>
              </div>
            )}
          </section>

          <section className="active-task-section" aria-labelledby="active-task-heading">
              <div className="active-task-heading">
                <div>
                  <h3 id="active-task-heading">正在生成</h3>
                  <p>已经提交制作的视频任务会继续在后台运行。</p>
                </div>
                <small>{activeCount} 项</small>
              </div>
              {activeCount ? <div className="active-task-list">
                {preparingRuns.map(run => (
                  <ActiveRunCard key={`run-${run.id}`} run={run} onCancelled={handleCancelled} />
                ))}
                {activeJobs.map(job => (
                  <ActiveJobCard
                    key={`job-${job.id}`}
                    job={job}
                    run={runByJobId.get(job.id)}
                    onCancelled={handleCancelled}
                  />
                ))}
              </div> : (
                <div className="creative-section-empty creative-section-empty--compact">
                  <b>当前没有正在生成的视频</b>
                  <span>提交制作后可以离开页面，任务会继续运行。</span>
                </div>
              )}
          </section>

          <section className="completed-works-section" aria-labelledby="completed-works-heading">
            <div className="works-section-title">
              <div>
                <h3 id="completed-works-heading">已完成作品</h3>
                <p>点击成片可以播放、查看脚本或下载。</p>
              </div>
              <span>{works.length} 条</span>
            </div>
            <WorksGallery jobs={works} onOpen={openPlayer} />
          </section>
        </>
      )}
      {selectedJob && (
        <WorksPlayer
          job={selectedJob}
          onClose={closePlayer}
          returnFocusTo={returnFocusRef.current}
        />
      )}
    </div>
  )
}

function UnfinishedCreationCard({
  draft,
  onCancelled,
}: {
  draft: UnfinishedCoCreateSession
  onCancelled: (draftId: number) => Promise<void>
}) {
  const [phase, setPhase] = useState<'idle' | 'confirming' | 'submitting'>('idle')
  const [error, setError] = useState('')
  const cancelButtonRef = useRef<HTMLButtonElement>(null)
  const declineButtonRef = useRef<HTMLButtonElement>(null)
  const requestIdRef = useRef('')
  const context = [draft.store_name, draft.offer_name].filter(Boolean).join(' · ')
  const time = formatDate(draft.updated_at || draft.created_at)

  useEffect(() => {
    if (phase !== 'confirming') return
    const frame = window.requestAnimationFrame(() => declineButtonRef.current?.focus())
    return () => window.cancelAnimationFrame(frame)
  }, [phase])

  const openConfirmation = useCallback(() => {
    requestIdRef.current = createUnfinishedSessionCancelRequestId(draft.id)
    setError('')
    setPhase('confirming')
  }, [draft.id])

  const closeConfirmation = useCallback(() => {
    requestIdRef.current = ''
    setError('')
    setPhase('idle')
    window.requestAnimationFrame(() => cancelButtonRef.current?.focus())
  }, [])

  const submitCancellation = useCallback(async () => {
    if (phase === 'submitting') return
    const requestId = requestIdRef.current || createUnfinishedSessionCancelRequestId(draft.id)
    requestIdRef.current = requestId
    setError('')
    setPhase('submitting')
    try {
      await cancelUnfinishedCoCreateSession(draft.id, requestId, draft.session_version)
      await onCancelled(draft.id)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '暂时无法取消，请稍后再试。')
      setPhase('confirming')
    }
  }, [draft.id, onCancelled, phase])

  return (
    <article
      className="unfinished-creation-card"
      data-status={draft.display_status}
      data-cancel-phase={phase}
    >
      <div className="unfinished-creation-card__status" aria-hidden="true"><i /></div>
      <div className="unfinished-creation-card__body">
        <div className="unfinished-creation-card__meta">
          <span>{draft.status_label}</span>
          <small>{time}</small>
        </div>
        <h4>{draft.title}</h4>
        <p>{context || '团购视频创作'}{draft.target_duration ? ` · ${draft.target_duration} 秒` : ''}</p>
        <small>{draft.status_message}</small>
      </div>
      {phase === 'idle' ? (
        <div className="unfinished-creation-card__actions">
          <Link className="unfinished-creation-card__action" to={draft.resume_path} state={{ from: '/jobs' }}>
            {draft.action_label}<span aria-hidden="true">→</span>
          </Link>
          <button
            ref={cancelButtonRef}
            className="unfinished-creation-card__cancel"
            type="button"
            onClick={openConfirmation}
          >
            取消创作
          </button>
        </div>
      ) : (
        <div
          className="unfinished-creation-cancel"
          role="group"
          aria-label={`取消未完成创作：${draft.title}`}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && phase !== 'submitting') closeConfirmation()
          }}
        >
          <p>{draft.display_status === 'ai_working'
            ? 'AI 正在处理；取消后本轮结果不会保存。已有成片不会受到影响。'
            : '仅移除这条未完成创作，不会影响已经生成的成片。'}</p>
          {error && <span className="unfinished-creation-cancel__error" role="alert">{error}</span>}
          <div className="unfinished-creation-cancel__buttons">
            <button
              ref={declineButtonRef}
              type="button"
              onClick={closeConfirmation}
              disabled={phase === 'submitting'}
            >
              暂不取消
            </button>
            <button
              className="unfinished-creation-cancel__confirm"
              type="button"
              onClick={() => void submitCancellation()}
              disabled={phase === 'submitting'}
            >
              {phase === 'submitting' ? '正在取消…' : '确认取消'}
            </button>
          </div>
        </div>
      )}
    </article>
  )
}

function runPath(run: ActiveCreationRun) {
  return run.required_action?.path
    || (run.group_buy_cocreate_session_id
      ? `/group-buy/ai/${run.group_buy_cocreate_session_id}`
      : '/create/production')
}

function ActiveRunCard({
  run,
  onCancelled,
}: {
  run: ActiveCreationRun
  onCancelled: (message: string) => Promise<void>
}) {
  const percent = Math.max(0, Math.min(100, Number(run.stage_progress?.percent || 0)))
  return (
    <article className="active-task-card">
      <div className="active-task-card__mark" aria-hidden="true"><i /></div>
      <div className="active-task-card__body">
        <small>任务 {run.id} · {formatDate(run.created_at)}</small>
        <h4>{run.title || '视频任务正在准备'}</h4>
        <p role="status" aria-live="polite" aria-atomic="true">
          {run.required_action?.message || run.stage_progress?.label || '系统正在准备下一步。'}
        </p>
        <div
          className="active-task-progress"
          role="progressbar"
          aria-label="任务进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
        >
          <i style={{ transform: `scaleX(${percent / 100})` }} />
        </div>
      </div>
      <TaskActions run={run} onCancelled={onCancelled} />
    </article>
  )
}

function ActiveJobCard({
  job,
  run,
  onCancelled,
}: {
  job: VideoJob
  run?: ActiveCreationRun
  onCancelled: (message: string) => Promise<void>
}) {
  const shots = job.shot_jobs || []
  const completed = shots.filter(shot => shot.status === 'success').length
  const generatingMatch = job.status.match(/^generating_shot_(\d+)$/)
  const progressText = job.status === 'composing'
    ? shots.length
      ? `${shots.length} 个片段已经生成，正在拼接完整视频`
      : '片段已经生成，正在拼接完整视频'
    : generatingMatch && shots.length
      ? `正在生成第 ${generatingMatch[1]}/${shots.length} 段，已完成 ${completed} 段`
      : statusLabel(job.status)
  const percent = job.status === 'composing'
    ? 92
    : shots.length
      ? Math.round((completed / shots.length) * 82) + (generatingMatch ? 8 : 0)
      : 8
  return (
    <article className="active-task-card">
      <div className="active-task-card__mark" aria-hidden="true"><i /></div>
      <div className="active-task-card__body">
        <small>{job.store_name || '当前门店'} · 任务 {run?.id || job.id}</small>
        <h4>{job.title || job.template_title || '团购视频生成中'}</h4>
        <p role="status" aria-live="polite" aria-atomic="true">{progressText}</p>
        <div
          className="active-task-progress"
          role="progressbar"
          aria-label="任务进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.min(98, percent)}
        >
          <i style={{ transform: `scaleX(${Math.min(98, percent) / 100})` }} />
        </div>
      </div>
      {run && (
        <TaskActions run={run} onCancelled={onCancelled} />
      )}
    </article>
  )
}

function TaskActions({
  run,
  onCancelled,
}: {
  run: ActiveCreationRun
  onCancelled: (message: string) => Promise<void>
}) {
  const [phase, setPhase] = useState<'idle' | 'confirming' | 'submitting'>('idle')
  const [error, setError] = useState('')
  const cancelButtonRef = useRef<HTMLButtonElement>(null)
  const declineButtonRef = useRef<HTMLButtonElement>(null)
  const canCancel = run.cancelability?.can_cancel === true

  useEffect(() => {
    if (phase !== 'confirming') return
    const frame = window.requestAnimationFrame(() => declineButtonRef.current?.focus())
    return () => window.cancelAnimationFrame(frame)
  }, [phase])

  useEffect(() => {
    if (phase === 'confirming' && !canCancel) {
      setPhase('idle')
      setError('')
    }
  }, [canCancel, phase])

  const closeConfirmation = useCallback(() => {
    setPhase('idle')
    setError('')
    window.requestAnimationFrame(() => cancelButtonRef.current?.focus())
  }, [])

  const submitCancellation = useCallback(async () => {
    if (phase === 'submitting') return
    setPhase('submitting')
    setError('')
    try {
      const response = await cancelCreationRun(run.id)
      await onCancelled(
        response.cancellation?.message
          || response.cancel_message
          || '任务已停止，不会再继续生成。',
      )
      setPhase('idle')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '暂时无法停止，请稍后再试。')
      setPhase('confirming')
    }
  }, [onCancelled, phase, run.id])

  if (phase === 'idle') {
    return (
      <div className="active-task-card__actions">
        <Link className="btn btn-ghost migration-button-link" to={runPath(run)} state={{ from: '/jobs' }}>
          查看任务
        </Link>
        {canCancel ? (
          <button
            ref={cancelButtonRef}
            className="active-task-stop"
            type="button"
            onClick={() => setPhase('confirming')}
          >
            停止任务
          </button>
        ) : run.cancelability?.message ? (
          <span className="active-task-cancelability">{run.cancelability.message}</span>
        ) : null}
      </div>
    )
  }

  return (
    <div
      className="active-task-cancel"
      role="group"
      aria-label={`停止任务 ${run.id}`}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && phase !== 'submitting') closeConfirmation()
      }}
    >
      <p>停止后不会再继续处理，未完成的视频也不会进入作品库。</p>
      {error && <span className="active-task-cancel__error" role="alert">{error}</span>}
      <div>
        <button
          ref={declineButtonRef}
          type="button"
          onClick={closeConfirmation}
          disabled={phase === 'submitting'}
        >
          暂不停止
        </button>
        <button
          className="active-task-cancel__confirm"
          type="button"
          onClick={() => void submitCancellation()}
          disabled={phase === 'submitting'}
        >
          {phase === 'submitting' ? '正在停止…' : '确认停止'}
        </button>
      </div>
    </div>
  )
}

function WorksSkeleton() {
  return (
    <div className="works-skeleton-grid" role="status" aria-label="正在加载成片作品">
      {[1, 2, 3, 4].map((item) => <div key={item} className="works-skeleton-card" />)}
    </div>
  )
}
