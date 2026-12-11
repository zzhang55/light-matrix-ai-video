import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import type {
  CoCreateApplySection,
  CoCreateDialogueSegment,
  CoCreateRevision,
  CoCreateVisualBeat,
} from './types'

type Selection = { kind: 'visual' | 'dialogue'; id: string }
type ComparisonMark = 'changed' | 'added' | 'manual'

interface DualTrackTimelineProps {
  targetDuration: number
  visualBeats: CoCreateVisualBeat[]
  dialogueSegments: CoCreateDialogueSegment[]
  locked?: boolean
  showEditor?: boolean
  compact?: boolean
  ariaLabel?: string
  highlightSections?: CoCreateApplySection[]
  visualReview?: ReactNode
  dialogueReview?: ReactNode
  onVisualChange?: (id: string, patch: Partial<CoCreateVisualBeat>) => void
  onDialogueChange?: (id: string, exactText: string) => void
}

interface TimelineGap {
  start: number
  end: number
}

interface RevisionComparisonTimelineProps {
  currentRevision: CoCreateRevision
  candidateTitle: string
  candidateDuration: number
  candidateVisualBeats: CoCreateVisualBeat[]
  candidateDialogueSegments: CoCreateDialogueSegment[]
  changeCount: number
  locked?: boolean
  titleManuallyEdited?: boolean
  manuallyEditedVisualIds?: ReadonlySet<string>
  manuallyEditedDialogueIds?: ReadonlySet<string>
  saveStatus?: 'idle' | 'saving' | 'saved' | 'error'
  onTitleChange: (value: string) => void
  onVisualChange: (id: string, patch: Partial<CoCreateVisualBeat>) => void
  onDialogueChange: (id: string, exactText: string) => void
}

const FIT_TIMELINE_DURATION_SECONDS = 20
const TIMELINE_PIXELS_PER_SECOND = 24
const TIMELINE_SCROLL_PADDING = 12

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value))
}

function formatSecond(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function timeLabel(start: number, end: number) {
  const duration = Math.max(0, end - start)
  return `${formatSecond(start)}–${formatSecond(end)}秒 · ${formatSecond(duration)}秒`
}

function timelineTrackMinimumWidth(total: number) {
  return total <= FIT_TIMELINE_DURATION_SECONDS
    ? 0
    : Math.ceil(total * TIMELINE_PIXELS_PER_SECOND)
}

function timelineScrollBehavior(): ScrollBehavior {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    ? 'auto'
    : 'smooth'
}

function positionStyle(start: number, end: number, total: number): CSSProperties {
  const safeTotal = Math.max(1, total)
  const safeStart = clamp(start, 0, safeTotal)
  const safeEnd = clamp(end, safeStart, safeTotal)
  return {
    left: `${safeStart / safeTotal * 100}%`,
    width: `${Math.max(1.25, (safeEnd - safeStart) / safeTotal * 100)}%`,
  }
}

function makeTicks(
  total: number,
  visualBeats: CoCreateVisualBeat[],
  dialogueSegments: CoCreateDialogueSegment[],
) {
  const safeTotal = Math.max(1, total)
  const boundaries = [
    0,
    safeTotal,
    ...visualBeats.flatMap(beat => [beat.start, beat.end]),
    ...dialogueSegments.flatMap(segment => [segment.start, segment.end]),
  ]
    .map(value => roundedBoundary(clamp(value, 0, safeTotal)))
    .sort((left, right) => left - right)
    .filter((value, index, items) => index === 0 || value !== items[index - 1])
  const minimumLabelDistance = Math.max(.8, safeTotal / 12)
  let previousLabel = Number.NEGATIVE_INFINITY
  return boundaries.map((value, index) => {
    const isEndpoint = index === 0 || index === boundaries.length - 1
    const showLabel = isEndpoint || value - previousLabel >= minimumLabelDistance
    if (showLabel) previousLabel = value
    return { value, showLabel }
  })
}

function roundedBoundary(value: number) {
  return Math.round(value * 10) / 10
}

function referenceRoleLabel(role: string) {
  const normalized = role.trim().toLowerCase()
  if (!normalized) return ''
  if (/[\u4e00-\u9fff]/.test(role)) return role
  if (normalized.includes('storefront') || normalized.includes('facade')) return '门店外观'
  if (normalized.includes('product') || normalized.includes('equipment') || normalized.includes('device')) return '产品或仪器'
  if (normalized.includes('store')) return '门店场景'
  if (normalized.includes('treatment') || normalized.includes('service_room') || normalized.includes('room')) return '服务空间'
  if (normalized.includes('manager') || normalized.includes('owner') || normalized.includes('staff')) return '店长或员工形象'
  if (normalized.includes('scene')) return '场景参考'
  if (normalized.includes('voice') || normalized.includes('audio')) return '声音素材'
  if (normalized.includes('logo') || normalized.includes('brand')) return '品牌标识'
  return '其他参考素材'
}

function dialogueGaps(segments: CoCreateDialogueSegment[], total: number): TimelineGap[] {
  const gaps: TimelineGap[] = []
  let cursor = 0
  const ordered = [...segments].sort((left, right) => left.start - right.start)
  ordered.forEach((segment) => {
    const start = clamp(segment.start, 0, total)
    const end = clamp(segment.end, start, total)
    if (start - cursor >= .5) gaps.push({ start: cursor, end: start })
    cursor = Math.max(cursor, end)
  })
  if (total - cursor >= .5) gaps.push({ start: cursor, end: total })
  return gaps
}

export function DualTrackTimeline({
  targetDuration,
  visualBeats,
  dialogueSegments,
  locked = false,
  showEditor = true,
  compact = false,
  ariaLabel = '画面与口播双轨时间线',
  highlightSections = [],
  visualReview,
  dialogueReview,
  onVisualChange,
  onDialogueChange,
}: DualTrackTimelineProps) {
  const editorTitleId = useId()
  const scrollInstructionsId = useId()
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const selectedItemRef = useRef<HTMLButtonElement | null>(null)
  const initialSelection = useMemo<Selection | null>(() => (
    visualBeats[0]
      ? { kind: 'visual', id: visualBeats[0].id }
      : dialogueSegments[0]
        ? { kind: 'dialogue', id: dialogueSegments[0].segment_id }
        : null
  ), [dialogueSegments, visualBeats])
  const [selection, setSelection] = useState<Selection | null>(initialSelection)
  const ticks = useMemo(
    () => makeTicks(targetDuration, visualBeats, dialogueSegments),
    [dialogueSegments, targetDuration, visualBeats],
  )
  const gaps = useMemo(
    () => dialogueGaps(dialogueSegments, targetDuration),
    [dialogueSegments, targetDuration],
  )
  const trackMinimumWidth = timelineTrackMinimumWidth(targetDuration)
  const timelineCanvasStyle = {
    '--gcc-timeline-track-min-width': `${trackMinimumWidth}px`,
  } as CSSProperties

  useEffect(() => {
    if (!selection) {
      setSelection(initialSelection)
      return
    }
    const stillExists = selection.kind === 'visual'
      ? visualBeats.some(beat => beat.id === selection.id)
      : dialogueSegments.some(segment => segment.segment_id === selection.id)
    if (!stillExists) setSelection(initialSelection)
  }, [dialogueSegments, initialSelection, selection, visualBeats])

  useEffect(() => {
    const scroller = scrollerRef.current
    const item = selectedItemRef.current
    if (!scroller || !item || !selection) return

    const frame = window.requestAnimationFrame(() => {
      const track = item.offsetParent
      if (!(track instanceof HTMLElement)) return

      const itemStart = track.offsetLeft + item.offsetLeft
      const itemEnd = itemStart + item.offsetWidth
      const stickyLabelEdge = track.offsetLeft
      const visibleStart = scroller.scrollLeft + stickyLabelEdge + TIMELINE_SCROLL_PADDING
      const visibleEnd = scroller.scrollLeft + scroller.clientWidth - TIMELINE_SCROLL_PADDING
      let nextScrollLeft = scroller.scrollLeft

      if (itemStart < visibleStart) {
        nextScrollLeft = itemStart - stickyLabelEdge - TIMELINE_SCROLL_PADDING
      } else if (itemEnd > visibleEnd) {
        nextScrollLeft = itemEnd - scroller.clientWidth + TIMELINE_SCROLL_PADDING
      }

      if (Math.abs(nextScrollLeft - scroller.scrollLeft) > 1) {
        scroller.scrollTo({
          left: Math.max(0, nextScrollLeft),
          behavior: timelineScrollBehavior(),
        })
      }
    })

    return () => window.cancelAnimationFrame(frame)
  }, [selection, targetDuration])

  const selectedVisual = selection?.kind === 'visual'
    ? visualBeats.find(beat => beat.id === selection.id)
    : undefined
  const selectedDialogue = selection?.kind === 'dialogue'
    ? dialogueSegments.find(segment => segment.segment_id === selection.id)
    : undefined

  return (
    <section
      className={`gcc-dual-timeline${compact ? ' gcc-dual-timeline--compact' : ''}`}
      aria-label={ariaLabel}
    >
      <span className="gcc-visually-hidden" id={scrollInstructionsId}>
        长时间线可左右滑动，聚焦时间线后可以使用左右方向键、Home 和 End 键查看。
      </span>
      <div
        className="gcc-dual-timeline__scroller"
        ref={scrollerRef}
        role="region"
        aria-label={`${ariaLabel}${trackMinimumWidth ? '，可左右滑动查看完整内容' : ''}`}
        aria-describedby={trackMinimumWidth ? scrollInstructionsId : undefined}
        tabIndex={trackMinimumWidth ? 0 : undefined}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return
          const scroller = event.currentTarget
          let nextScrollLeft: number | undefined
          if (event.key === 'ArrowLeft') nextScrollLeft = scroller.scrollLeft - 96
          if (event.key === 'ArrowRight') nextScrollLeft = scroller.scrollLeft + 96
          if (event.key === 'Home') nextScrollLeft = 0
          if (event.key === 'End') nextScrollLeft = scroller.scrollWidth - scroller.clientWidth
          if (nextScrollLeft === undefined) return
          event.preventDefault()
          scroller.scrollTo({
            left: Math.max(0, nextScrollLeft),
            behavior: timelineScrollBehavior(),
          })
        }}
      >
        <div
          className={`gcc-dual-timeline__canvas${trackMinimumWidth ? ' is-extended' : ' is-fit'}`}
          style={timelineCanvasStyle}
        >
          <div className="gcc-dual-timeline__scale" aria-hidden="true">
            <span />
            <div>
              {ticks.map(tick => (
                <i
                  className={tick.showLabel ? '' : 'is-minor'}
                  key={tick.value}
                  style={{ left: `${tick.value / Math.max(1, targetDuration) * 100}%` }}
                >
                  {formatSecond(tick.value)}秒
                </i>
              ))}
            </div>
          </div>

          <div className={`gcc-dual-timeline__row${highlightSections.includes('visual') ? ' is-sync-highlight' : ''}`}>
            <div className="gcc-dual-timeline__label">
              <b>画面分镜</b>
              <span>{visualBeats.length} 个画面</span>
            </div>
            <div className="gcc-dual-timeline__track gcc-dual-timeline__track--visual" role="group" aria-label="画面分镜">
              {visualBeats.map((beat, index) => {
                const selected = selection?.kind === 'visual' && selection.id === beat.id
                return (
                  <button
                    type="button"
                    className={showEditor && selected ? 'is-selected' : ''}
                    style={positionStyle(beat.start, beat.end, targetDuration)}
                    aria-label={`${showEditor ? '选择' : '预览'}画面 ${index + 1}，${beat.title}，${timeLabel(beat.start, beat.end)}`}
                    aria-pressed={showEditor ? selected : undefined}
                    disabled={!showEditor}
                    key={beat.id}
                    ref={showEditor && selected ? selectedItemRef : undefined}
                    onClick={() => {
                      if (showEditor) setSelection({ kind: 'visual', id: beat.id })
                    }}
                    onKeyDown={(event) => {
                      if (showEditor && (event.key === 'Enter' || event.key === ' ')) {
                        event.preventDefault()
                        setSelection({ kind: 'visual', id: beat.id })
                      }
                    }}
                  >
                    <small>画面 {index + 1}</small>
                    <b>{beat.title || `画面 ${index + 1}`}</b>
                    <span>{beat.visual || beat.action || '等待补充画面内容'}</span>
                    <em>{timeLabel(beat.start, beat.end)}</em>
                  </button>
                )
              })}
            </div>
          </div>

          <div className={`gcc-dual-timeline__row${highlightSections.includes('dialogue') ? ' is-sync-highlight' : ''}`}>
            <div className="gcc-dual-timeline__label">
              <b>口播</b>
              <span>{dialogueSegments.length} 段口播</span>
            </div>
            <div className="gcc-dual-timeline__track gcc-dual-timeline__track--dialogue" role="group" aria-label="口播安排">
              {gaps.map(gap => (
                <span
                  className="gcc-dual-timeline__gap"
                  style={positionStyle(gap.start, gap.end, targetDuration)}
                  aria-label={`${timeLabel(gap.start, gap.end)}静音空档`}
                  key={`${gap.start}-${gap.end}`}
                >
                  静音 {formatSecond(gap.end - gap.start)}秒
                </span>
              ))}
              {dialogueSegments.map((segment, index) => {
                const selected = selection?.kind === 'dialogue' && selection.id === segment.segment_id
                return (
                  <button
                    type="button"
                    className={showEditor && selected ? 'is-selected' : ''}
                    style={positionStyle(segment.start, segment.end, targetDuration)}
                    aria-label={`${showEditor ? '选择' : '预览'}第 ${index + 1} 段口播，${timeLabel(segment.start, segment.end)}`}
                    aria-pressed={showEditor ? selected : undefined}
                    disabled={!showEditor}
                    key={segment.segment_id}
                    ref={showEditor && selected ? selectedItemRef : undefined}
                    onClick={() => {
                      if (showEditor) setSelection({ kind: 'dialogue', id: segment.segment_id })
                    }}
                    onKeyDown={(event) => {
                      if (showEditor && (event.key === 'Enter' || event.key === ' ')) {
                        event.preventDefault()
                        setSelection({ kind: 'dialogue', id: segment.segment_id })
                      }
                    }}
                  >
                    <small>口播 {index + 1}</small>
                    <b>{segment.exact_text || '等待补充口播'}</b>
                    <em>{timeLabel(segment.start, segment.end)}</em>
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      </div>

      {(visualReview || dialogueReview) && (
        <div className="gcc-dual-timeline__reviews" aria-label="时间线对应修改建议">
          {visualReview && (
            <div className="gcc-dual-timeline__review-slot" aria-label="画面分镜修改建议">
              {visualReview}
            </div>
          )}
          {dialogueReview && (
            <div className="gcc-dual-timeline__review-slot" aria-label="口播修改建议">
              {dialogueReview}
            </div>
          )}
        </div>
      )}

      {showEditor && selectedVisual && (
        <section className="gcc-dual-editor" aria-labelledby={editorTitleId}>
          <header>
            <div>
              <small>正在编辑画面</small>
              <h3 id={editorTitleId}>{selectedVisual.title || '未命名画面'}</h3>
            </div>
            <span>{timeLabel(selectedVisual.start, selectedVisual.end)} · 时间由 AI 安排</span>
          </header>
          <div className="gcc-dual-editor__visual-fields">
            <label>
              <span>分镜名称</span>
              <input
                value={selectedVisual.title}
                maxLength={40}
                disabled={locked}
                onChange={event => onVisualChange?.(selectedVisual.id, { title: event.target.value })}
              />
            </label>
            <label className="gcc-dual-editor__wide">
              <span>画面内容</span>
              <textarea
                value={selectedVisual.visual}
                rows={3}
                maxLength={300}
                disabled={locked}
                onChange={event => onVisualChange?.(selectedVisual.id, { visual: event.target.value })}
              />
            </label>
            <label>
              <span>人物或物品动作</span>
              <input
                value={selectedVisual.action}
                maxLength={120}
                disabled={locked}
                placeholder="例如：店长整理热敷毛巾"
                onChange={event => onVisualChange?.(selectedVisual.id, { action: event.target.value })}
              />
            </label>
            <label>
              <span>镜头方式</span>
              <input
                value={selectedVisual.camera}
                maxLength={120}
                disabled={locked}
                placeholder="例如：中景缓慢推进"
                onChange={event => onVisualChange?.(selectedVisual.id, { camera: event.target.value })}
              />
            </label>
          </div>
          <div className="gcc-dual-editor__references">
            <b>参考素材</b>
            {selectedVisual.reference_roles?.length ? (
              Array.from(new Set(selectedVisual.reference_roles.map(referenceRoleLabel).filter(Boolean)))
                .map(role => <span key={role}>{role}</span>)
            ) : (
              <span>尚未绑定</span>
            )}
            <small>参考素材不是最终画面</small>
          </div>
        </section>
      )}

      {showEditor && selectedDialogue && (
        <section className="gcc-dual-editor" aria-labelledby={editorTitleId}>
          <header>
            <div>
              <small>正在编辑口播</small>
              <h3 id={editorTitleId}>{selectedDialogue.label || '口播内容'}</h3>
            </div>
            <span>{timeLabel(selectedDialogue.start, selectedDialogue.end)} · 时间由 AI 安排</span>
          </header>
          <label className="gcc-dual-editor__dialogue">
            <span>这段说什么</span>
            <textarea
              value={selectedDialogue.exact_text}
              rows={4}
              disabled={locked}
              onChange={event => onDialogueChange?.(selectedDialogue.segment_id, event.target.value)}
            />
          </label>
          <p className="gcc-dual-editor__hint">想改变出现时间，可以直接告诉右侧 AI，例如“第二句从热敷画面开始”。</p>
        </section>
      )}
    </section>
  )
}

function sameVisualBeat(left: CoCreateVisualBeat, right: CoCreateVisualBeat) {
  return left.start === right.start
    && left.end === right.end
    && left.title === right.title
    && left.visual === right.visual
    && left.action === right.action
    && left.camera === right.camera
    && JSON.stringify(left.reference_roles || []) === JSON.stringify(right.reference_roles || [])
}

function sameDialogueSegment(left: CoCreateDialogueSegment, right: CoCreateDialogueSegment) {
  return left.start === right.start
    && left.end === right.end
    && left.label === right.label
    && left.speaker_role === right.speaker_role
    && left.exact_text === right.exact_text
}

function comparisonMarkText(mark: ComparisonMark) {
  if (mark === 'manual') return '我的调整'
  if (mark === 'added') return '新增'
  return '已修改'
}

/**
 * A single native horizontal viewport for two complete revisions. Both drafts
 * deliberately use the same time scale, so an 18 second current draft and a
 * 25 second candidate never appear to have equal lengths.
 */
export function RevisionComparisonTimeline({
  currentRevision,
  candidateTitle,
  candidateDuration,
  candidateVisualBeats,
  candidateDialogueSegments,
  changeCount,
  locked = false,
  titleManuallyEdited = false,
  manuallyEditedVisualIds = new Set<string>(),
  manuallyEditedDialogueIds = new Set<string>(),
  saveStatus = 'idle',
  onTitleChange,
  onVisualChange,
  onDialogueChange,
}: RevisionComparisonTimelineProps) {
  const editorTitleId = useId()
  const scrollInstructionsId = useId()
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const selectedItemRef = useRef<HTMLButtonElement | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  const currentVisualBeats = currentRevision.visual_beats || []
  const currentDialogueSegments = currentRevision.dialogue_segments || []
  const currentDuration = Number(
    currentRevision.target_duration || currentRevision.total_duration || 15,
  )
  const sharedDuration = Math.max(1, currentDuration, candidateDuration)
  const ticks = useMemo(
    () => makeTicks(
      sharedDuration,
      [...currentVisualBeats, ...candidateVisualBeats],
      [...currentDialogueSegments, ...candidateDialogueSegments],
    ),
    [
      candidateDialogueSegments,
      candidateVisualBeats,
      currentDialogueSegments,
      currentVisualBeats,
      sharedDuration,
    ],
  )
  const currentDialogueGaps = useMemo(
    () => dialogueGaps(currentDialogueSegments, currentDuration),
    [currentDialogueSegments, currentDuration],
  )
  const candidateDialogueGaps = useMemo(
    () => dialogueGaps(candidateDialogueSegments, candidateDuration),
    [candidateDialogueSegments, candidateDuration],
  )
  const trackMinimumWidth = Math.max(720, Math.ceil(sharedDuration * 32))
  const timelineCanvasStyle = {
    '--gcc-timeline-track-min-width': `${trackMinimumWidth}px`,
  } as CSSProperties
  const selectedVisual = selection?.kind === 'visual'
    ? candidateVisualBeats.find(beat => beat.id === selection.id)
    : undefined
  const selectedDialogue = selection?.kind === 'dialogue'
    ? candidateDialogueSegments.find(segment => segment.segment_id === selection.id)
    : undefined
  const currentEndsEarly = currentDuration < sharedDuration
  const candidateEndsEarly = candidateDuration < sharedDuration

  useEffect(() => {
    if (!selection) return
    const stillExists = selection.kind === 'visual'
      ? candidateVisualBeats.some(beat => beat.id === selection.id)
      : candidateDialogueSegments.some(segment => segment.segment_id === selection.id)
    if (!stillExists) setSelection(null)
  }, [candidateDialogueSegments, candidateVisualBeats, selection])

  useEffect(() => {
    const scroller = scrollerRef.current
    const item = selectedItemRef.current
    if (!scroller || !item || !selection) return
    const frame = window.requestAnimationFrame(() => {
      const track = item.offsetParent
      if (!(track instanceof HTMLElement)) return
      const itemStart = track.offsetLeft + item.offsetLeft
      const itemEnd = itemStart + item.offsetWidth
      const stickyLabelEdge = track.offsetLeft
      const visibleStart = scroller.scrollLeft + stickyLabelEdge + TIMELINE_SCROLL_PADDING
      const visibleEnd = scroller.scrollLeft + scroller.clientWidth - TIMELINE_SCROLL_PADDING
      let nextScrollLeft = scroller.scrollLeft
      if (itemStart < visibleStart) {
        nextScrollLeft = itemStart - stickyLabelEdge - TIMELINE_SCROLL_PADDING
      } else if (itemEnd > visibleEnd) {
        nextScrollLeft = itemEnd - scroller.clientWidth + TIMELINE_SCROLL_PADDING
      }
      if (Math.abs(nextScrollLeft - scroller.scrollLeft) > 1) {
        scroller.scrollTo({
          left: Math.max(0, nextScrollLeft),
          behavior: timelineScrollBehavior(),
        })
      }
    })
    return () => window.cancelAnimationFrame(frame)
  }, [selection, sharedDuration])

  function visualMark(beat: CoCreateVisualBeat, index: number): ComparisonMark | null {
    if (manuallyEditedVisualIds.has(beat.id)) return 'manual'
    const previous = currentVisualBeats.find(item => item.id === beat.id)
      || currentVisualBeats[index]
    if (!previous) return 'added'
    return sameVisualBeat(previous, beat) ? null : 'changed'
  }

  function dialogueMark(segment: CoCreateDialogueSegment, index: number): ComparisonMark | null {
    if (manuallyEditedDialogueIds.has(segment.segment_id)) return 'manual'
    const previous = currentDialogueSegments.find(item => item.segment_id === segment.segment_id)
      || currentDialogueSegments[index]
    if (!previous) return 'added'
    return sameDialogueSegment(previous, segment) ? null : 'changed'
  }

  function endMarker(duration: number, label: string) {
    if (duration >= sharedDuration) return null
    return (
      <span
        className="gcc-comparison-timeline__end-marker"
        style={positionStyle(duration, sharedDuration, sharedDuration)}
        aria-label={`${formatSecond(duration)}秒后${label}`}
      >
        {label}
      </span>
    )
  }

  function renderCurrentRows() {
    return (
      <>
        <div className="gcc-dual-timeline__row gcc-comparison-timeline__row is-current">
          <div className="gcc-dual-timeline__label">
            <b>画面分镜</b>
            <span>{currentVisualBeats.length} 个画面</span>
          </div>
          <div className="gcc-dual-timeline__track gcc-dual-timeline__track--visual" role="group" aria-label="当前稿画面分镜">
            {currentVisualBeats.map((beat, index) => (
              <button
                type="button"
                className="is-readonly"
                style={positionStyle(beat.start, beat.end, sharedDuration)}
                aria-label={`当前稿画面 ${index + 1}，${beat.title}，${timeLabel(beat.start, beat.end)}`}
                disabled
                key={beat.id}
              >
                <small>画面 {index + 1}</small>
                <b>{beat.title || `画面 ${index + 1}`}</b>
                <span>{beat.visual || beat.action || '等待补充画面内容'}</span>
                <em>{timeLabel(beat.start, beat.end)}</em>
              </button>
            ))}
            {currentEndsEarly && endMarker(currentDuration, '当前稿到这里结束')}
          </div>
        </div>
        <div className="gcc-dual-timeline__row gcc-comparison-timeline__row is-current">
          <div className="gcc-dual-timeline__label">
            <b>口播</b>
            <span>{currentDialogueSegments.length} 段口播</span>
          </div>
          <div className="gcc-dual-timeline__track gcc-dual-timeline__track--dialogue" role="group" aria-label="当前稿口播安排">
            {currentDialogueGaps.map(gap => (
              <span
                className="gcc-dual-timeline__gap"
                style={positionStyle(gap.start, gap.end, sharedDuration)}
                key={`${gap.start}-${gap.end}`}
              >
                静音 {formatSecond(gap.end - gap.start)}秒
              </span>
            ))}
            {currentDialogueSegments.map((segment, index) => (
              <button
                type="button"
                className="is-readonly"
                style={positionStyle(segment.start, segment.end, sharedDuration)}
                aria-label={`当前稿第 ${index + 1} 段口播，${timeLabel(segment.start, segment.end)}`}
                disabled
                key={segment.segment_id}
              >
                <small>口播 {index + 1}</small>
                <b>{segment.exact_text || '等待补充口播'}</b>
                <em>{timeLabel(segment.start, segment.end)}</em>
              </button>
            ))}
            {currentEndsEarly && endMarker(currentDuration, '当前稿无内容')}
          </div>
        </div>
      </>
    )
  }

  function renderCandidateRows() {
    return (
      <>
        <div className="gcc-dual-timeline__row gcc-comparison-timeline__row is-candidate" id="gcc-comparison-visual">
          <div className="gcc-dual-timeline__label">
            <b>画面分镜</b>
            <span>{candidateVisualBeats.length} 个画面</span>
          </div>
          <div className="gcc-dual-timeline__track gcc-dual-timeline__track--visual" role="group" aria-label="AI 新稿画面分镜">
            {candidateVisualBeats.map((beat, index) => {
              const selected = selection?.kind === 'visual' && selection.id === beat.id
              const mark = visualMark(beat, index)
              return (
                <button
                  type="button"
                  className={selected ? 'is-selected' : ''}
                  style={positionStyle(beat.start, beat.end, sharedDuration)}
                  aria-label={`编辑 AI 新稿画面 ${index + 1}，${beat.title}，${timeLabel(beat.start, beat.end)}${mark ? `，${comparisonMarkText(mark)}` : ''}`}
                  aria-pressed={selected}
                  disabled={locked}
                  key={beat.id}
                  ref={selected ? selectedItemRef : undefined}
                  onClick={() => setSelection({ kind: 'visual', id: beat.id })}
                >
                  <small>画面 {index + 1}</small>
                  {mark && <strong className={`is-${mark}`}>{comparisonMarkText(mark)}</strong>}
                  <b>{beat.title || `画面 ${index + 1}`}</b>
                  <span>{beat.visual || beat.action || '等待补充画面内容'}</span>
                  <em>{timeLabel(beat.start, beat.end)}</em>
                </button>
              )
            })}
            {candidateEndsEarly && endMarker(candidateDuration, '新稿到这里结束')}
          </div>
        </div>
        <div className="gcc-dual-timeline__row gcc-comparison-timeline__row is-candidate" id="gcc-comparison-dialogue">
          <div className="gcc-dual-timeline__label">
            <b>口播</b>
            <span>{candidateDialogueSegments.length} 段口播</span>
          </div>
          <div className="gcc-dual-timeline__track gcc-dual-timeline__track--dialogue" role="group" aria-label="AI 新稿口播安排">
            {candidateDialogueGaps.map(gap => (
              <span
                className="gcc-dual-timeline__gap"
                style={positionStyle(gap.start, gap.end, sharedDuration)}
                key={`${gap.start}-${gap.end}`}
              >
                静音 {formatSecond(gap.end - gap.start)}秒
              </span>
            ))}
            {candidateDialogueSegments.map((segment, index) => {
              const selected = selection?.kind === 'dialogue' && selection.id === segment.segment_id
              const mark = dialogueMark(segment, index)
              return (
                <button
                  type="button"
                  className={selected ? 'is-selected' : ''}
                  style={positionStyle(segment.start, segment.end, sharedDuration)}
                  aria-label={`编辑 AI 新稿第 ${index + 1} 段口播，${timeLabel(segment.start, segment.end)}${mark ? `，${comparisonMarkText(mark)}` : ''}`}
                  aria-pressed={selected}
                  disabled={locked}
                  key={segment.segment_id}
                  ref={selected ? selectedItemRef : undefined}
                  onClick={() => setSelection({ kind: 'dialogue', id: segment.segment_id })}
                >
                  <small>口播 {index + 1}</small>
                  {mark && <strong className={`is-${mark}`}>{comparisonMarkText(mark)}</strong>}
                  <b>{segment.exact_text || '等待补充口播'}</b>
                  <em>{timeLabel(segment.start, segment.end)}</em>
                </button>
              )
            })}
            {candidateEndsEarly && endMarker(candidateDuration, '新稿无内容')}
          </div>
        </div>
      </>
    )
  }

  return (
    <section className="gcc-comparison-timeline" aria-labelledby="gcc-comparison-title">
      <header className="gcc-comparison-timeline__intro" id="gcc-comparison-start" tabIndex={-1}>
        <div>
          <small>AI 修改对比</small>
          <h3 id="gcc-comparison-title">旧稿和新稿都保留，确认后才会替换</h3>
          <p>上面是只读的当前稿，下面的 AI 新稿可以点击画面或口播继续修改。</p>
        </div>
        <span>{changeCount} 处变化</span>
      </header>

      <div className="gcc-comparison-timeline__summary" aria-label="版本差异摘要">
        <span>总时长 <s>{formatSecond(currentDuration)}秒</s> <i aria-hidden="true">→</i> <b>{formatSecond(candidateDuration)}秒</b></span>
        <span>共用 0–{formatSecond(sharedDuration)} 秒刻度</span>
        <span>左右滑动会同时查看两版</span>
      </div>

      <span className="gcc-visually-hidden" id={scrollInstructionsId}>
        当前稿和 AI 新稿共用一条时间尺。可以左右滑动，或使用左右方向键、Home 和 End 键查看。
      </span>
      <div
        className="gcc-comparison-timeline__scroller"
        ref={scrollerRef}
        role="region"
        aria-label="当前稿与 AI 新稿共享时间轴"
        aria-describedby={scrollInstructionsId}
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return
          const scroller = event.currentTarget
          let nextScrollLeft: number | undefined
          if (event.key === 'ArrowLeft') nextScrollLeft = scroller.scrollLeft - 96
          if (event.key === 'ArrowRight') nextScrollLeft = scroller.scrollLeft + 96
          if (event.key === 'Home') nextScrollLeft = 0
          if (event.key === 'End') nextScrollLeft = scroller.scrollWidth - scroller.clientWidth
          if (nextScrollLeft === undefined) return
          event.preventDefault()
          scroller.scrollTo({ left: Math.max(0, nextScrollLeft), behavior: timelineScrollBehavior() })
        }}
      >
        <div className="gcc-dual-timeline__canvas gcc-comparison-timeline__canvas is-extended" style={timelineCanvasStyle}>
          <div className="gcc-dual-timeline__scale" aria-hidden="true">
            <span />
            <div>
              {ticks.map(tick => (
                <i
                  className={tick.showLabel ? '' : 'is-minor'}
                  key={tick.value}
                  style={{ left: `${tick.value / sharedDuration * 100}%` }}
                >
                  {formatSecond(tick.value)}秒
                </i>
              ))}
            </div>
          </div>

          <article className="gcc-comparison-version gcc-comparison-version--current">
            <header>
              <div>
                <span>当前稿 · 第 {currentRevision.revision} 版</span>
                <h4>{currentRevision.title || '团购引流脚本'}</h4>
              </div>
              <em>只读 · {formatSecond(currentDuration)}秒</em>
            </header>
            {renderCurrentRows()}
          </article>

          <div className="gcc-comparison-timeline__bridge" aria-hidden="true">
            <span>对照下面的新稿</span>
          </div>

          <article className="gcc-comparison-version gcc-comparison-version--candidate">
            <header id="gcc-comparison-meta">
              <label>
                <span>AI 新稿 · 待确认</span>
                <input
                  value={candidateTitle}
                  maxLength={80}
                  disabled={locked}
                  aria-label="编辑 AI 新稿标题"
                  onChange={event => onTitleChange(event.target.value)}
                />
              </label>
              <div>
                {titleManuallyEdited && <strong>我的调整</strong>}
                <em>
                  {saveStatus === 'saving'
                    ? '正在保存…'
                    : saveStatus === 'saved'
                      ? '已保存'
                      : saveStatus === 'error'
                        ? '保存失败'
                        : `${formatSecond(candidateDuration)}秒 · 可编辑`}
                </em>
              </div>
            </header>
            {renderCandidateRows()}
          </article>
        </div>
      </div>

      <p className="gcc-comparison-timeline__scroll-hint">提示：下方滚动条同时控制两版，时间位置始终对齐。</p>

      {selectedVisual && (
        <section className="gcc-dual-editor gcc-comparison-timeline__editor" aria-labelledby={editorTitleId}>
          <header>
            <div>
              <small>正在编辑 AI 新稿画面</small>
              <h3 id={editorTitleId}>{selectedVisual.title || '未命名画面'}</h3>
            </div>
            <span>{timeLabel(selectedVisual.start, selectedVisual.end)} · 时间由 AI 安排</span>
          </header>
          <div className="gcc-dual-editor__visual-fields">
            <label>
              <span>分镜名称</span>
              <input
                value={selectedVisual.title}
                maxLength={40}
                disabled={locked}
                onChange={event => onVisualChange(selectedVisual.id, { title: event.target.value })}
              />
            </label>
            <label className="gcc-dual-editor__wide">
              <span>画面内容</span>
              <textarea
                value={selectedVisual.visual}
                rows={3}
                maxLength={300}
                disabled={locked}
                onChange={event => onVisualChange(selectedVisual.id, { visual: event.target.value })}
              />
            </label>
            <label>
              <span>人物或物品动作</span>
              <input
                value={selectedVisual.action}
                maxLength={120}
                disabled={locked}
                onChange={event => onVisualChange(selectedVisual.id, { action: event.target.value })}
              />
            </label>
            <label>
              <span>镜头方式</span>
              <input
                value={selectedVisual.camera}
                maxLength={120}
                disabled={locked}
                onChange={event => onVisualChange(selectedVisual.id, { camera: event.target.value })}
              />
            </label>
          </div>
        </section>
      )}

      {selectedDialogue && (
        <section className="gcc-dual-editor gcc-comparison-timeline__editor" aria-labelledby={editorTitleId}>
          <header>
            <div>
              <small>正在编辑 AI 新稿口播</small>
              <h3 id={editorTitleId}>{selectedDialogue.label || '口播内容'}</h3>
            </div>
            <span>{timeLabel(selectedDialogue.start, selectedDialogue.end)} · 时间由 AI 安排</span>
          </header>
          <label className="gcc-dual-editor__dialogue">
            <span>这段说什么</span>
            <textarea
              value={selectedDialogue.exact_text}
              rows={4}
              disabled={locked}
              onChange={event => onDialogueChange(selectedDialogue.segment_id, event.target.value)}
            />
          </label>
          <p className="gcc-dual-editor__hint">想改变出现时间，可以继续告诉右侧 AI，例如“第二句从热敷画面开始”。</p>
        </section>
      )}
    </section>
  )
}
