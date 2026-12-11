import { Link } from 'react-router-dom'
import { formatDate, presenterName, qualityLabel, statusLabel } from './format'
import type { VideoJob } from './types'

export function JobList({ jobs, detailBase, compact = false, showStore = false }: { jobs: VideoJob[]; detailBase: '/admin/jobs'; compact?: boolean; showStore?: boolean }) {
  if (!jobs.length) {
    return <div className="card empty"><div className="empty-mark">◌</div><b>还没有生成记录</b><p>完成第一条视频后，可以在这里查看进度和下载成片。</p></div>
  }
  return (
    <div className={`job-list${compact ? ' migration-job-list-compact' : ''}`}>
      {jobs.map((job) => (
        <article className="job-row" key={job.id}>
          {job.cover_url ? <img className="job-cover" src={job.cover_url} alt="" /> : <div className="job-cover migration-cover-placeholder">✦</div>}
          <div className="job-main"><h4>{job.template_title || job.title || '门店视频'}</h4><p>{showStore&&job.store_name?`${job.store_name} · `:''}{presenterName(job)} / {job.scene_name || '未选择场景'}</p></div>
          <span className={`status ${job.status}`}>{statusLabel(job.status)}</span>
          <span className="muted migration-job-meta">{qualityLabel(job.quality_tier)}</span>
          <span className="muted migration-job-meta">{formatDate(job.created_at)}</span>
          <div><Link className="btn btn-ghost migration-button-link" to={`${detailBase}/${job.id}`}>{job.status === 'success' ? '预览' : '查看'}</Link></div>
        </article>
      ))}
    </div>
  )
}
