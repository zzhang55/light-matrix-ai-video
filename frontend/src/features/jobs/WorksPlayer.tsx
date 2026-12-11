import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { formatDate } from './format'
import type { VideoJob } from './types'

function workTitle(job: VideoJob) {
  return job.template_title || job.title || '门店视频'
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="m7 7 10 10M17 7 7 17" />
    </svg>
  )
}

function DownloadIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M12 4v10m0 0 4-4m-4 4-4-4M5 19h14" />
    </svg>
  )
}

function FullscreenIcon({ active }: { active: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      {active ? (
        <path d="M9 4v5H4m11-5v5h5M9 20v-5H4m11 5v-5h5" />
      ) : (
        <path d="M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5" />
      )}
    </svg>
  )
}

export function WorksPlayer({
  job,
  onClose,
  returnFocusTo,
}: {
  job: VideoJob
  onClose: () => void
  returnFocusTo: HTMLButtonElement | null
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const surfaceRef = useRef<HTMLDivElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const scriptPanelRef = useRef<HTMLElement>(null)
  const scriptToggleRef = useRef<HTMLButtonElement>(null)
  const scriptCloseRef = useRef<HTMLButtonElement>(null)
  const scriptOpenRef = useRef(false)
  const [scriptOpen, setScriptOpen] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const [playbackError, setPlaybackError] = useState('')
  const [playerNotice, setPlayerNotice] = useState('')
  const title = workTitle(job)
  const scriptId = `works-script-${job.id}`

  const closePlayer = useCallback(async () => {
    if (document.fullscreenElement) {
      await document.exitFullscreen().catch(() => undefined)
    }
    onClose()
  }, [onClose])

  const closeScript = useCallback(() => {
    scriptOpenRef.current = false
    setScriptOpen(false)
    window.setTimeout(() => scriptToggleRef.current?.focus(), 0)
  }, [])

  const openScript = useCallback(() => {
    scriptOpenRef.current = true
    setScriptOpen(true)
  }, [])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (!dialog.open) dialog.showModal()
    const cancel = (event: Event) => {
      event.preventDefault()
      if (scriptOpenRef.current) {
        closeScript()
        return
      }
      void closePlayer()
    }
    dialog.addEventListener('cancel', cancel)
    return () => {
      dialog.removeEventListener('cancel', cancel)
      videoRef.current?.pause()
      if (dialog.open) dialog.close()
      window.setTimeout(() => returnFocusTo?.focus(), 0)
    }
  }, [closePlayer, closeScript, returnFocusTo])

  useEffect(() => {
    const fullscreenChanged = () => {
      setFullscreen(document.fullscreenElement === surfaceRef.current)
    }
    document.addEventListener('fullscreenchange', fullscreenChanged)
    return () => document.removeEventListener('fullscreenchange', fullscreenChanged)
  }, [])

  useEffect(() => {
    setScriptOpen(false)
    scriptOpenRef.current = false
    setPlaybackError('')
    setPlayerNotice('')
    const video = videoRef.current
    if (!video) return
    const playback = video.play()
    playback?.catch(() => undefined)
    return () => video.pause()
  }, [job.id])

  useEffect(() => {
    if (!scriptOpen) return
    scriptOpenRef.current = true
    const panel = scriptPanelRef.current
    if (!panel) return
    const outsidePanel = [
      surfaceRef.current?.querySelector<HTMLElement>('.works-player-topbar'),
      surfaceRef.current?.querySelector<HTMLElement>('.works-video-column'),
    ].filter((item): item is HTMLElement => Boolean(item))
    outsidePanel.forEach((item) => { item.inert = true })
    scriptCloseRef.current?.focus()
    const focusTimer = window.setTimeout(() => scriptCloseRef.current?.focus(), 0)
    const trapFocus = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        closeScript()
        return
      }
      if (event.key !== 'Tab') return
      const focusable = Array.from(
        panel.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'),
      ).filter((item) => !item.hidden)
      const first = focusable[0]
      const last = focusable.at(-1)
      if (!first || !last) return
      if (event.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', trapFocus)
    return () => {
      window.clearTimeout(focusTimer)
      document.removeEventListener('keydown', trapFocus)
      outsidePanel.forEach((item) => { item.inert = false })
    }
  }, [closeScript, scriptOpen])

  useEffect(() => {
    const mobileLayout = window.matchMedia('(max-width: 760px)')
    const closeWhenDesktop = (event: MediaQueryListEvent) => {
      if (event.matches || !scriptOpenRef.current) return
      scriptOpenRef.current = false
      setScriptOpen(false)
    }
    mobileLayout.addEventListener('change', closeWhenDesktop)
    return () => mobileLayout.removeEventListener('change', closeWhenDesktop)
  }, [])

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen()
        return
      }
      await surfaceRef.current?.requestFullscreen()
      setPlayerNotice('')
    } catch {
      setPlayerNotice('当前浏览器未允许全屏，可继续在当前窗口播放。')
    }
  }

  return createPortal(
    <dialog
      ref={dialogRef}
      className="works-player-dialog"
      aria-labelledby={`works-player-title-${job.id}`}
    >
      <div ref={surfaceRef} className="works-player-surface">
        {job.cover_url && <img className="works-player-backdrop" src={job.cover_url} alt="" />}
        <div className="works-player-veil" />

        <header className="works-player-topbar">
          <button
            type="button"
            className="works-icon-button"
            aria-label="返回作品"
            onClick={() => void closePlayer()}
          >
            <CloseIcon />
          </button>

          <div className="works-player-heading">
            <strong id={`works-player-title-${job.id}`}>{title}</strong>
            <span>{formatDate(job.created_at)}</span>
          </div>

          <div className="works-player-actions">
            {job.result_video_url && (
              <a className="works-player-action" href={job.result_video_url} download>
                <DownloadIcon />
                <span>下载</span>
              </a>
            )}
            {document.fullscreenEnabled && (
              <button
                type="button"
                className="works-icon-button"
                aria-label={fullscreen ? '退出全屏' : '进入全屏'}
                onClick={() => void toggleFullscreen()}
              >
                <FullscreenIcon active={fullscreen} />
              </button>
            )}
          </div>
        </header>

        {playerNotice && <div className="works-player-notice" role="status">{playerNotice}</div>}

        <div className="works-player-body">
          <section className="works-video-column" aria-label="成片播放器">
            <div className="works-video-frame">
              <video
                ref={videoRef}
                controls
                autoPlay
                playsInline
                preload="metadata"
                poster={job.cover_url || undefined}
                onError={() => setPlaybackError('这条成片暂时无法播放，可以先下载后查看。')}
              >
                {job.result_video_url && <source src={job.result_video_url} type="video/mp4" />}
                当前浏览器无法播放这条视频。
              </video>
              {playbackError && (
                <div className="works-video-error" role="alert">
                  <strong>播放失败</strong>
                  <span>{playbackError}</span>
                  {job.result_video_url && <a href={job.result_video_url} download>下载成片</a>}
                </div>
              )}
            </div>
            <button
              ref={scriptToggleRef}
              type="button"
              className="works-script-toggle"
              aria-controls={scriptId}
              aria-expanded={scriptOpen}
              onClick={openScript}
            >
              查看原始脚本
            </button>
          </section>

          <aside
            ref={scriptPanelRef}
            id={scriptId}
            className={`works-script-panel${scriptOpen ? ' is-open' : ''}`}
            role={scriptOpen ? 'dialog' : undefined}
            aria-modal={scriptOpen || undefined}
            aria-label="最初选中的脚本"
          >
            <header className="works-script-head">
              <div>
                <small>原始脚本</small>
                <strong>{title}</strong>
              </div>
              <button
                ref={scriptCloseRef}
                type="button"
                className="works-script-close"
                aria-label="关闭脚本"
                onClick={closeScript}
              >
                <CloseIcon />
              </button>
            </header>
            <div className="works-script-copy">
              {job.script_text || '这条成片暂时没有保存脚本文字。'}
            </div>
            <footer className="works-script-foot">
              创作时选中的脚本 · 随本条成片固定保存
            </footer>
          </aside>
        </div>
      </div>
    </dialog>,
    document.body,
  )
}
