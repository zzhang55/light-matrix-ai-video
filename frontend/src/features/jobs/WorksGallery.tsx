import { formatDate } from './format'
import type { VideoJob } from './types'
import './works.css'

function workTitle(job: VideoJob) {
  return job.template_title || job.title || '门店视频'
}

function durationLabel(job: VideoJob) {
  const seconds = Math.max(0, Number(job.duration_seconds || 0))
  return seconds ? `${seconds} 秒` : '成片'
}

export function WorksGallery({
  jobs,
  onOpen,
}: {
  jobs: VideoJob[]
  onOpen: (job: VideoJob, trigger: HTMLButtonElement) => void
}) {
  if (!jobs.length) {
    return (
      <div className="works-empty">
        <span className="works-empty-mark" aria-hidden="true">▶</span>
        <b>还没有完成的成片</b>
        <p>视频制作完成后，会自动出现在这里。</p>
      </div>
    )
  }

  return (
    <div className="works-grid" aria-label="成片作品">
      {jobs.map((job) => {
        const title = workTitle(job)
        return (
          <article className="works-card" key={job.id}>
            <button
              type="button"
              className="works-card-button"
              aria-label={`播放《${title}》`}
              aria-haspopup="dialog"
              onClick={(event) => onOpen(job, event.currentTarget)}
            >
              <span className={`works-poster${job.cover_url ? '' : ' works-poster-placeholder'}`}>
                {job.cover_url && <img src={job.cover_url} alt="" loading="lazy" />}
                <span className="works-play-mark" aria-hidden="true">
                  <svg viewBox="0 0 24 24" focusable="false">
                    <path d="M9 7.7v8.6a1 1 0 0 0 1.53.85l6.43-4.3a1 1 0 0 0 0-1.7l-6.43-4.3A1 1 0 0 0 9 7.7Z" />
                  </svg>
                </span>
                <span className="works-cover-glass">
                  <span className="works-cover-copy">
                    <strong>{title}</strong>
                    <small>{durationLabel(job)} · {formatDate(job.created_at)}</small>
                  </span>
                  <span className="works-cover-action" aria-hidden="true">播放</span>
                </span>
              </span>
            </button>
          </article>
        )
      })}
    </div>
  )
}
