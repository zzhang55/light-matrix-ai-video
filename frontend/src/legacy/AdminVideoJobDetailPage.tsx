import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { loadJob, updateJobCache } from '../features/jobs/api'
import { downloadAuthenticatedVideo } from '../features/jobs/download'
import { formatDate, isActiveStatus, presenterName, providerLabel, qualityLabel, statusLabel } from '../features/jobs/format'
import type { ShotJob, VideoJob } from '../features/jobs/types'
import { api } from '../api/client'

export function AdminVideoJobDetailPage({ billingName, backTo = '/admin', backLabel = '返回管理后台' }: { billingName: string; backTo?: string; backLabel?: string }) {
  const { jobId } = useParams()
  const numericJobId = Number(jobId)
  const [job, setJob] = useState<VideoJob | null>(null)
  const [error, setError] = useState('')
  const [retryBusy, setRetryBusy] = useState<number | null>(null)
  const [downloadBusy, setDownloadBusy] = useState<Set<number>>(() => new Set())
  const [downloadErrors, setDownloadErrors] = useState<Record<number, string>>({})
  const activeJobIdRef = useRef<number | null>(null)
  const downloadInFlightRef = useRef<Set<string>>(new Set())

  const refresh = useCallback(async () => {
    if (!Number.isInteger(numericJobId) || numericJobId <= 0) {
      setError('任务编号不正确')
      return
    }
    try {
      const nextJob = await loadJob(numericJobId)
      setJob(nextJob)
      updateJobCache(nextJob)
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '任务详情加载失败')
    }
  }, [numericJobId])

  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => {
    activeJobIdRef.current = Number.isInteger(numericJobId) && numericJobId > 0 ? numericJobId : null
    downloadInFlightRef.current.clear()
    setDownloadBusy(new Set())
    setDownloadErrors({})
  }, [numericJobId])
  useEffect(() => {
    if (!job || !isActiveStatus(job.status)) return
    const timer = window.setInterval(() => { void refresh() }, 2_500)
    return () => window.clearInterval(timer)
  }, [job, refresh])
  if (error) return <div className="migration-inline-error"><b>暂时无法打开任务</b><span>{error}</span><Link className="btn btn-ghost migration-button-link" to={backTo}>{backLabel}</Link></div>
  if (!job) return <DetailSkeleton />
  const shots = [...(job.shot_jobs || [])].sort((left, right) => left.order - right.order)
  async function retryShot(order:number){
    if(retryBusy!==null)return
    if(job?.coin_refunded&&!window.confirm(`这次任务的 ${Number(job.coin_cost||0).toLocaleString('zh-CN')} ${billingName} 已经退回。确认重新扣除后重试这个镜头吗？`))return
    setRetryBusy(order)
    try { await api(`/api/video-jobs/${job!.id}/shots/${order}/retry`,{method:'POST',body:JSON.stringify({confirm_recharge:Boolean(job?.coin_refunded)})}); await refresh() }
    catch(reason){ setError(reason instanceof Error?reason.message:'重试失败') }
    finally{ setRetryBusy(null) }
  }
  async function downloadShot(shot: ShotJob) {
    const activeJobId = job!.id
    const downloadKey = `${activeJobId}:${shot.order}`
    if (downloadInFlightRef.current.has(downloadKey)) return
    downloadInFlightRef.current.add(downloadKey)
    setDownloadBusy((current) => new Set(current).add(shot.order))
    setDownloadErrors((current) => {
      const next = { ...current }
      delete next[shot.order]
      return next
    })
    try {
      const order = String(shot.order).padStart(2, '0')
      const duration = Math.max(0, Number(shot.duration || 0))
      await downloadAuthenticatedVideo(
        `/api/video-jobs/${activeJobId}/shots/${shot.order}/download`,
        `light-matrix-job-${activeJobId}-shot-${order}-${duration}s.mp4`,
      )
    } catch (reason) {
      if (activeJobIdRef.current !== activeJobId) return
      setDownloadErrors((current) => ({
        ...current,
        [shot.order]: reason instanceof Error ? reason.message : '下载失败，请稍后重试',
      }))
    } finally {
      downloadInFlightRef.current.delete(downloadKey)
      if (activeJobIdRef.current !== activeJobId) return
      setDownloadBusy((current) => {
        const next = new Set(current)
        next.delete(shot.order)
        return next
      })
    }
  }
  return (
    <>
      <Link className="btn btn-ghost migration-button-link migration-back" to={backTo}>← {backLabel}</Link>
      <div className="detail-layout">
        <div className="video-wrap">
          {job.status === 'success' && job.result_video_url ? (
            <video controls poster={job.cover_url || undefined}><source src={job.result_video_url} type="video/mp4" /></video>
          ) : (
            <div className="phone migration-job-phone">
              {job.cover_url && <img src={job.cover_url} alt="" />}
              <div className="phone-overlay migration-phone-state"><div>{job.status === 'failed' ? '!' : '✦'}</div><p>{statusLabel(job.status)}</p><small>{job.error_message || (isActiveStatus(job.status) ? '任务处理中，页面会自动更新' : '')}</small></div>
            </div>
          )}
        </div>
        <section className="detail-card">
          <span className={`status ${job.status}`}>{statusLabel(job.status)}</span>
          <h2 className="migration-detail-title">{job.template_title || job.title || '门店视频'}</h2>
          <p className="muted">任务 #{job.id} · {formatDate(job.created_at)}</p>
          <div className="meta-list">
            <Meta label="出镜方式" value={presenterName(job)} />
            <Meta label="门店场景" value={job.scene_name || '—'} />
            <Meta label="生成规格" value={qualityLabel(job.quality_tier)} />
            <Meta label="画面比例" value={job.aspect_ratio || '—'} />
            <Meta label="生成引擎" value={job.provider || '—'} />
            <Meta label="供应商成本" value={`¥ ${Number(job.cost_amount || 0).toFixed(2)}`} />
            <Meta label={`${billingName}消耗`} value={`${Number(job.coin_cost || 0).toLocaleString('zh-CN')} 点`} />
            {job.coin_refunded && <Meta label={`${billingName}处理`} value={`已自动退回 ${Number(job.coin_cost || 0).toLocaleString('zh-CN')} 点`} />}
          </div>
          <h4>视频文案</h4>
          <div className="script-box migration-script-box">{job.script_text || '暂无视频文案'}</div>
          {shots.length > 0 && <><h4 className="migration-shot-title">分镜进度</h4><div className="shot-progress">{shots.map((shot) => {
            const preparingDownload = downloadBusy.has(shot.order)
            const downloadError = downloadErrors[shot.order]
            return <div className="shot-row" key={shot.order}>
              <span className="shot-order">{shot.order}</span>
              <div>
                <b>镜头 {shot.order} · {shot.duration || 0} 秒</b>
                <small>{shot.dialogue || '暂无台词'}</small>
                {shot.status === 'generating' && <small>{providerLabel(shot.provider_task_status) || '正在生成视频'}</small>}
                {shot.status === 'success' && !shot.result_url && <small role="status">片段文件暂不可用，请刷新后重试</small>}
                {downloadError && <small role="alert">{downloadError}</small>}
              </div>
              <span className={`status ${shot.status}`}>{statusLabel(shot.status)}</span>
              {shot.status === 'success' && shot.result_url && <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 44 }}
                disabled={preparingDownload}
                aria-busy={preparingDownload}
                aria-label={`下载镜头 ${shot.order}，${shot.duration || 0} 秒`}
                onClick={() => void downloadShot(shot)}
              >{preparingDownload ? '正在准备下载…' : '↓ 下载片段'}</button>}
              {shot.status==='failed'&&<button type="button" className="btn btn-ghost" disabled={retryBusy!==null} onClick={()=>void retryShot(shot.order)}>{retryBusy===shot.order?'正在重试…':job.coin_refunded?'重新扣点并重试':'重试此镜头'}</button>}
            </div>
          })}</div></>}
          {job.status === 'success' && job.result_video_url && <a className="btn btn-primary btn-block migration-button-link migration-download" href={job.result_video_url} download>↓ 下载成片</a>}
          {job.status === 'failed' && <div className="migration-failure-note"><b>这次生成没有完成</b><p>{job.refund_reason || job.error_message || '请稍后重试失败的镜头'}</p></div>}
        </section>
      </div>
    </>
  )
}

function Meta({ label, value }: { label: string; value: string }) {
  return <div className="meta-item"><small>{label}</small><b>{value}</b></div>
}

function DetailSkeleton() {
  return <div className="detail-layout" aria-label="正在加载任务详情"><div className="migration-detail-skeleton" /><div className="migration-detail-skeleton" /></div>
}
